# Copyright 2025-2026 Eric Allen
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""The engine's core: construction, caches, analysis entry points, block enumeration, pairing.

``UnificationRefactorEngine`` is assembled from the mixins under
``unification/`` (block analysis, the pair decision, placement, reuse,
insertion, annotation wiring, materialization, clustering, parallel
evaluation, the fixed-point drivers) over ``EngineState``. This module
keeps what every mixin builds on: the constructor and its caches, the
entry points that analyze a file, a set of files or a directory, the
enumeration of candidate blocks in every function and method (nested ones
included), and the pairing of blocks that share a signature bucket -- within
one module unless ``cross_module_helpers`` is set -- leaving the largest
buckets out when the projected pair count exceeds ``max_candidate_pairs``.
"""

import ast
from bisect import bisect_right
from collections import Counter
import dataclasses
from dataclasses import dataclass
from functools import lru_cache
import os
import re
from typing import (
    Set,
    Any,
    Callable,
    Hashable,
    List,
    Tuple,
    Dict,
    Optional,
    FrozenSet,
    Final,
    Iterable,
    Mapping,
    MutableMapping,
    Sequence,
)
from weakref import WeakKeyDictionary
from pathlib import Path
from .unifier import Unifier
from .extractor import (
    HygienicExtractor,
)
from .structural_memo import (
    StoredSubstitution,
    structural_id,
)
from .progress import DEFAULT_PROGRESS, ProgressMode, ProgressRenderer, progress_run

from .parallel import ParallelEvaluation
from .pair_evaluation import deferring_pair_if_proofs
from .bounded_cache import BoundedCache, memoizing
from .argument_ownership import ArgumentHandoffMemo
from .engine_state import (
    BlockSite,
    ClusteredSite,
    ClusterScanKey,
    GuardKey,
    HelperNameClaims,
    PerBlockKey,
    UnifyKey,
)
from .pair_locations import LocationDetail, PairLocations, ReasonPlaces
from .defaults import (
    DEFAULT_MAX_CANDIDATE_PAIRS,
    DEFAULT_MAX_PARAMETERS,
    DEFAULT_MIN_LINES,
    DEFAULT_STRICT,
)
from .extraction_policy import protected_definitions
from .function_index import FunctionIndex
from ..diagnostics import LOG, REJECTIONS, Settings, debugging
from .import_graph import ImportGraphCache
from .namespace_writes import ProjectWrites
from .builtin_mapping_writes import project_may_replace_builtin_mapping
from .block_signature import (
    BlockBucketKey,
    BlockSignature,
    quick_filter,
    signature_bucket_key,
)
from .expression_sites import (
    MINIMUM_SYNTAX_UNITS,
    expression_site,
    is_expression_block,
    syntax_units,
    truth_decides,
)
from .typing_forms import ModuleText
from ..coverage_config import CoverageExclusion
from ..consumers import MAXIMUM_FILES
from .if_binding_transfer import sharing_if_transfer_sources
from .resource_guard import sharing_resource_answers
from .protocol_bases import sharing_base_answers
from .compiler_literals import sharing_compiler_literal_facts
from .return_source_uses import sharing_return_source_uses
from .models import (
    AnalysisCensus,
    LeftAlone,
    LimitedFunction,
    LimitedSearchPairs,
    SkippedFile,
    CodeBlockPair,
    FunctionArtifact,
    ClassInfo,
    PairTally,
    PairVerdict,
    RefactoringProposal,
    RejectReason,
    AppliedChange,
    FunctionNode,
    expression_count,
    identity_digest,
)
from ..type_baseline import KnownErrors
from ..type_inference import TypeOracle
from ..source_files import (
    current_source_policy,
    ignored_by_git,
    python_sources,
    with_source_policy,
    warn_skipped,
)
from ..source_text import read_source
from ..analysis_sources import (
    ParserConfiguration,
    parser_configuration,
    parsing_is_pure,
    sharing_analysis_sources,
)
from .pipeline import run_pipeline, AnalysisSession

# Input maxima for windows with a disjoint same-bucket partner: tabulate 208,
# toolz 495, boltons 51, croniter 897. NetworkX's les_miserables_graph alone
# has 21,041 and would otherwise produce 1,309,875 same-function judgments.
MAX_SAME_FUNCTION_WINDOWS: Final = 1024

_InputFunctionName = Tuple[str, Tuple[str, ...], Optional[str], str]
_SignedBlock = Tuple[Tuple[int, int], List[ast.stmt], BlockSignature]


@dataclass(frozen=True)
class _FunctionBuckets:
    """One function's blocks grouped by bucket key, in their original order."""

    blocks: Sequence[_SignedBlock]
    block_keys: List[BlockBucketKey]
    by_key: Dict[BlockBucketKey, List[_SignedBlock]]

    @property
    def keys(self) -> FrozenSet[BlockBucketKey]:
        return frozenset(self.by_key)

    def without(self, keys: FrozenSet[BlockBucketKey]) -> "_FunctionBuckets":
        """These buckets less the given keys; the per-block key list keeps its positions."""
        return _FunctionBuckets(
            self.blocks,
            self.block_keys,
            {key: members for key, members in self.by_key.items() if key not in keys},
        )


def _bucketed(blocks: Sequence[_SignedBlock]) -> _FunctionBuckets:
    """Group a function's signed blocks by bucket key; each bucket keeps block order."""
    block_keys = [signature_bucket_key(signature) for _, _, signature in blocks]
    by_key: Dict[BlockBucketKey, List[_SignedBlock]] = {}
    for key, block in zip(block_keys, blocks):
        by_key.setdefault(key, []).append(block)
    return _FunctionBuckets(blocks, block_keys, by_key)


@dataclass(frozen=True)
class _Partners:
    """Which functions each function of an analysis is paired with: itself and those after it.

    A function long enough to hold two blocks pairs with itself, so that a
    block repeated inside one function is found (two blocks of it that share
    no line; ``find_block_pairs``). It pairs with every later function when
    helpers may be shared across modules, and otherwise only with the later
    functions of its own module, found through a list per module so that
    pairs never formed cost nothing to skip.
    """

    count: int
    by_module: Optional[Mapping[int, Tuple[Sequence[int], int]]]
    """Per function, its module's function indices and its own place among them; None: no limit."""
    repeats: FrozenSet[int]
    """The functions whose body spans enough lines for two disjoint blocks."""

    @classmethod
    def of(
        cls, functions: Sequence[FunctionArtifact], across_modules: bool, min_lines: int
    ) -> "_Partners":
        repeats = frozenset(
            index
            for index, entry in enumerate(functions)
            if _body_lines(entry.node) >= 2 * max(min_lines, 1)
        )
        if across_modules:
            return cls(len(functions), None, repeats)
        members: Dict[str, List[int]] = {}
        for index, entry in enumerate(functions):
            members.setdefault(entry.file_path, []).append(index)
        return cls(
            len(functions),
            {
                index: (indices, place)
                for indices in members.values()
                for place, index in enumerate(indices)
            },
            repeats,
        )

    def _others(self, index: int) -> Sequence[int]:
        if self.by_module is None:
            return range(index + 1, self.count)
        indices, place = self.by_module[index]
        return indices[place + 1 :]

    def participates(self, index: int) -> bool:
        """Whether this function can pair at all, itself or another, before incremental filtering."""
        if index in self.repeats:
            return True
        return self.count > 1 if self.by_module is None else len(self.by_module[index][0]) > 1

    def after(self, index: int) -> Sequence[int]:
        """The functions ``index`` is paired with, in order: itself if it may repeat, then later ones."""
        others = self._others(index)
        return [index, *others] if index in self.repeats else others

    @property
    def function_pairs(self) -> int:
        """How many pairs of functions pairing visits, a function with itself included."""
        if self.by_module is None:
            across = self.count * (self.count - 1) // 2
        else:
            across = sum(len(indices) - place - 1 for indices, place in self.by_module.values())
        return across + len(self.repeats)

    def group(self, index: int) -> int:
        """Functions that may pair share a group: every one, or the first of its module."""
        return 0 if self.by_module is None else self.by_module[index][0][0]


def _body_lines(function: FunctionNode) -> int:
    """How many lines a function's body spans, from its first statement to the end of its last."""
    first, last = function.body[0], function.body[-1]
    return (last.end_lineno or last.lineno) - first.lineno + 1


def _pairable_windows(bucket: _FunctionBuckets) -> List[int]:
    """Indices with a disjoint statement window in the same bucket.

    The earliest end and latest start settle this for every window without
    forming a single pair.
    """
    bounds = {
        key: (min(block[0][1] for block in members), max(block[0][0] for block in members))
        for key, members in bucket.by_key.items()
        if len(members) > 1 and not is_expression_block(members[0][1])
    }
    eligible: List[int] = []
    for index, ((span, _, _), key) in enumerate(zip(bucket.blocks, bucket.block_keys)):
        if key in bounds:
            first_end, last_start = bounds[key]
            if first_end < span[0] or span[1] < last_start:
                eligible.append(index)
    return eligible


def _limit_same_function(
    bucket: _FunctionBuckets,
) -> Optional[Tuple[_FunctionBuckets, Counter[BlockBucketKey]]]:
    """Bound windows per function while preserving every pair in the initial source prefix."""
    if len(bucket.blocks) <= MAX_SAME_FUNCTION_WINDOWS:
        return None
    eligible = _pairable_windows(bucket)
    if len(eligible) <= MAX_SAME_FUNCTION_WINDOWS:
        return None
    # Break equal line-span ties by deterministic syntax-tree traversal. Keep
    # the original enumeration order among the selected windows so surviving
    # proposals have the same priority as in the unrestricted search.
    by_source = sorted(eligible, key=lambda index: bucket.blocks[index][0])
    prefix = by_source[:MAX_SAME_FUNCTION_WINDOWS]
    within_prefix = _pairable_windows(_bucketed([bucket.blocks[i] for i in prefix]))
    kept = {prefix[i] for i in within_prefix}
    if len(kept) < len(prefix):
        # A long window can occupy a slot even though its only possible partner
        # starts past the cutoff. Spend those slots on the windows that finish
        # earliest, so short repetitions farther along the function can pair.
        by_end = sorted(
            (i for i in by_source if i not in kept), key=lambda i: bucket.blocks[i][0][1]
        )
        kept.update(by_end[: len(prefix) - len(kept)])
    return _bucketed([bucket.blocks[index] for index in sorted(kept)]), Counter(
        bucket.block_keys[index] for index in eligible
    )


def _disjoint_pairs(members: Sequence[_SignedBlock]) -> int:
    """Pairs with the earlier window ending before the later one starts."""
    if len(members) < 2:
        return 0
    starts = sorted(span[0] for span, _, _ in members)
    return sum(len(starts) - bisect_right(starts, span[1]) for span, _, _ in members)


def _buckets_over_budget(
    buckets: Sequence[_FunctionBuckets],
    limited: Mapping[int, _FunctionBuckets],
    budget: int,
    partners: _Partners,
) -> FrozenSet[BlockBucketKey]:
    """The bucket keys to leave out so the projected pair count fits the budget.

    A bucket key groups blocks with one statement-type sequence, and only
    blocks in one bucket pair, so the pairs the loop will form are, per
    key, the pairs among the blocks of functions that may pair (``partners``:
    all of them, or those of one module) less the pairs within one function
    that never form: those whose blocks share a line, and every pair of a
    function too short to repeat a block or outside its same-function limit.
    Keys are dropped largest first until the rest fit; each dropped key is
    named in a warning, since its blocks will not be proposed.
    """
    if budget <= 0:
        return frozenset()
    across: Dict[BlockBucketKey, int] = {}
    grouped: Dict[Tuple[int, BlockBucketKey], int] = {}
    within: Dict[BlockBucketKey, int] = {}
    for index, bucket in enumerate(buckets):
        group = partners.group(index)
        for key, members in bucket.by_key.items():
            count = len(members)
            across[key] = across.get(key, 0) + count
            grouped[(group, key)] = grouped.get((group, key), 0) + count
            same_function = limited.get(index, bucket).by_key.get(key, ())
            allowed = _disjoint_pairs(same_function) if index in partners.repeats else 0
            never = count * (count - 1) // 2 - allowed
            within[key] = within.get(key, 0) + never
    projected = {key: -within[key] for key in across}
    for (_, key), total in grouped.items():
        projected[key] += total * (total - 1) // 2
    remaining = sum(projected.values())
    if remaining <= budget:
        return frozenset()
    dropped: Set[BlockBucketKey] = set()
    for key, pairs in sorted(projected.items(), key=lambda item: item[1], reverse=True):
        if remaining <= budget:
            break
        dropped.add(key)
        remaining -= pairs
    LOG.warning(
        "%d candidate pairs exceed the budget of %d; leaving out %d bucket(s) holding %d "
        "similar blocks (raise --max-pairs or --min-lines to change this)",
        sum(projected.values()),
        budget,
        len(dropped),
        sum(across[key] for key in dropped),
    )
    return frozenset(dropped)


class _PairingProgress:
    """Translate pairing events into the shared transient display."""

    def __init__(self, progress: ProgressMode, total_function_pairs: int) -> None:
        self._bar = ProgressRenderer(
            progress, total=total_function_pairs, desc="Pairing blocks", unit="fp"
        )

    def function_pair_done(self, pairs_so_far: int) -> None:
        self._bar.set_postfix({"pairs": pairs_so_far}, refresh=False)
        self._bar.update()

    def finish(self) -> None:
        self._bar.close()


def _traced_block(file_path: str, function: str, block_range: Optional[Tuple[int, int]]) -> str:
    """A block as the rejection trace names it: ``path::function@(start, end)``."""
    return f"{file_path}::{function}" + (f"@{block_range}" if block_range else "")


def _size_or_zero(path: str) -> int:
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


IMPORTS_A_MISSING_MODULE = (
    "it imports a module the project lacks, so no extraction may change it (--cross-module)"
)
"""Why a cross-module run leaves out a file, in the words of the run's census."""


class UnificationRefactorEngine(ParallelEvaluation):
    """The engine: find duplicated blocks, verify an extraction for each, apply to a fixed point.

    Assembled from the mixins above, one per responsibility, over an
    ``EngineState`` that declares what they share; docs/design/ARCHITECTURE.md maps
    each stage to its module. ``strict=False`` lets bare callers with bare helpers
    bypass the unresolved-import gate; ``strict=True`` gates every proposal.
    Both modes check prospective changes with the supplied oracle.
    """

    def __init__(
        self,
        max_parameters: int = DEFAULT_MAX_PARAMETERS,
        min_lines: int = DEFAULT_MIN_LINES,
        parameterize_constants: bool = True,
        *,
        prefer_absolute_imports: Optional[bool] = None,
        pep420_namespace_packages: Optional[bool] = None,
        promote_equal_hof_literals: bool = False,
        parameterize_builtins: bool = False,
        strict: bool = DEFAULT_STRICT,
        include_ignored: bool = False,
        complete_scope: bool = False,
        excluded_directories: Sequence[str] = (),
        cross_module_helpers: bool = False,
        skip_trivial_helpers: bool = True,
        reuse_existing_functions: bool = True,
        annotate_helpers: bool = True,
        type_oracle: Optional[TypeOracle] = None,
        snippet_formatter: Optional[Callable[[str], str]] = None,
        snippet_formatter_for_file: Optional[
            Callable[[str], Optional[Callable[[str], str]]]
        ] = None,
        file_finisher: Optional[Callable[[str, str], str]] = None,
        incremental_global_passes: bool = True,
        max_candidate_pairs: int = DEFAULT_MAX_CANDIDATE_PAIRS,
        expression_candidates: bool = True,
        location_detail: LocationDetail = "all",
        settings: Optional[Settings] = None,
    ):
        """
        Initialize the refactoring engine.

        Args:
            max_parameters: Maximum newly parameterized differing expressions
                (default: 5); ordinary free inputs may add arguments. In strict
                mode a certified whole-body ownership transfer must fit its
                complete positional signature, including the final lifetime
                holder, within this limit.
            min_lines: Minimum number of source lines a duplicated block must span
                to be considered (default: 3).
            max_candidate_pairs: Most block pairs one analysis evaluates. Blocks
                are quadratic in a function's length and pairs quadratic in
                blocks, so a file of many long, similar functions can propose
                tens of millions of pairs and exhaust memory; past the budget the
                largest buckets of similar blocks are left out, with a warning
                (default: 20,000,000).
            parameterize_constants: Whether differing constants across the matched
                blocks become helper parameters (default: True).
            prefer_absolute_imports: Deprecated, and has no effect. It chose an
                absolute or a relative import for a cross-file helper, a name
                read from packaging metadata; since 1.772 every import Towel
                writes is spelled as the program's own imports show it works
                (docs/design/DECISIONS.md, "Import names come from the program"), so
                there is nothing left to choose. Still accepted so existing
                callers keep working; it will be removed in a later release.
            pep420_namespace_packages: Deprecated, and has no effect, for the
                same reason: whether a directory without ``__init__.py`` is a
                package is read from the imports that use it.
            promote_equal_hof_literals: Expose literal arguments of higher-order
                factory calls as parameters even when they are equal across blocks
                (Option B policy); default False. This explicit API opt-in does not
                merge independent bindings or change deferred lookup timing.
            parameterize_builtins: Permit caller-side builtin lookup suppliers
                across modules, or where sites otherwise resolve the builtin
                differently, instead of declining the pair (default: False).
                Each original use reads that caller's current binding. The same
                spelling across modules does not prove equal bindings; same-module
                builtin reads stay bare. Other binding checks still apply.
            strict: Preserve exactly when objects are released, as releases
                through 1.949 did (default: False). Relaxed mode, the default,
                assumes the program does not depend on when or in what order
                objects are finalized once it has stopped using them, so its
                callers call helpers directly; strict mode transfers argument
                ownership, returns names held only for their lifetime, and
                refuses blocks whose release order it cannot keep
                (docs/design/DECISIONS.md, "Relaxed mode is the default; strict mode
                keeps exact lifetimes").
            excluded_directories: Names of directories, or of files, to leave
                unchanged, matched at any depth, such as a package's own test
                suite. The checks that read the whole program still read them,
                and one that does not parse is taken for no part of the program
                (``towel.program_files``). The program's import model reads
                nothing in an excluded directory, which is how a stray copy of a
                package that makes its name ambiguous is set aside; what an
                import that enters one runs is then unknown, and no host whose
                import would enter one is taken.
            cross_module_helpers: Share a helper between duplicates in different
                modules, importing it from the one that hosts it into the others
                (default: False). Off, only duplicates within one module are
                paired, and no import of a project module that runs is ever
                written: an extraction then changes nothing about how the
                project's modules depend on each other at run time. A helper
                whose annotations need a type another module defines still
                gets a type-only import under ``if 0 > 1:``, which never
                runs (docs/design/DECISIONS.md, *Cross-module extraction is opt-in*).
            skip_trivial_helpers: Apply optional forwarding and complete-syntax
                usefulness filters (default: True). The latter compares the
                complete helper and rendered callers with the work shared across
                their sites. False bypasses
                those output-quality filters, not semantic checks or unconditional
                no-logic refusals (docs/design/DECISIONS.md, "Complete extractions must
                repay their generated syntax").
            reuse_existing_functions: Deprecated compatibility option; ignored.
                Since 2.0, redirection follows the clean-program rebinding scan
                and mode-specific completeness and ownership conditions.
            complete_scope: Declare that the analyzed target contains every
                ordinary consumer (default: False). Otherwise strict redirection
                requires a scope established by project or package metadata.
            annotate_helpers: Give a helper the parameter and return annotations
                its call sites agree on -- an annotated, never-rebound parameter
                of the enclosing function, a literal's builtin type, the sites'
                declared return type -- in code that already uses annotations
                (default: True). Nothing is inferred unless ``type_oracle``
                is given.
            type_oracle: Checks the complete original project before the run's
                first application, then infers where sites declare types and
                verifies every prospective change. Errors the original check
                reports are left as they are, and a change is rejected only for
                an error they do not account for (``towel.type_baseline``); a
                checker that cannot run refuses application with a distinct
                diagnostic. Direct applications share an implicit run until
                ``begin_refactoring_run(paths)`` starts another; each fixed-point
                call starts its own run. None (default) infers and checks nothing.
                The caller retains ownership of the oracle and must close it.
            snippet_formatter: Renders each generated helper definition and
                call statement from ``ast.unparse`` output to the text that is
                inserted, for example Black (see ``towel.formatting``). None
                (default) inserts the ``ast.unparse`` text as is.
            snippet_formatter_for_file: Selects a formatter from each modified
                file's original project path. This preserves per-file settings
                in directory and cross-module runs. Mutually exclusive with
                snippet_formatter; None uses the existing single formatter.
            file_finisher: Maps ``(path, source)`` of each modified file to its
                final text, for example with imports sorted the way the project
                sorts them (see ``towel.formatting.import_sorter_for_project``).
                None (default) leaves files as assembled.
            incremental_global_passes: In directory mode, after the first
                analysis, re-pair only functions in files that changed since
                the previous global pass (default: True). This is exact: an
                unchanged pair's verdict depends on its two files, the class
                hierarchy (which refactoring never alters) and the import
                graph (to which refactoring only adds edges, so a pair
                declined for a cycle stays declined), and any proposal it
                produced was applied, which changed its files. False re-pairs
                everything on every global pass.
            expression_candidates: Also take as a candidate one expression
                repeated inside statements that otherwise differ, such as a
                condition written in an ``if`` and in a comprehension's
                ``if`` clause (default: True). Its helper returns the
                expression and each site calls it where the expression stood
                (``towel.unification.expression_sites``). False considers
                runs of whole statements only, as releases through 1.949 did.
            settings: What Towel reads from the environment (worker cap,
                debug switches). Read once from ``os.environ`` when omitted.
        """
        self._settings = settings if settings is not None else Settings.from_environ()
        self.analysis_session = AnalysisSession(
            check_ast_immutable=self._settings.check_ast_immutable
        )
        # Names come from the program's imports, less the directories the
        # run leaves out.
        self.import_graph = ImportGraphCache(excluded_names=excluded_directories)
        self._source_lines_cache: Dict[str, Tuple[Tuple[int, int, int], Tuple[str, ...]]] = {}
        self.max_parameters = max_parameters
        self.min_lines = min_lines
        self.max_candidate_pairs = max_candidate_pairs
        self.expression_candidates = expression_candidates
        self.skip_trivial_helpers = skip_trivial_helpers
        # reuse_existing_functions is accepted and ignored; see the docstring.
        self.annotate_helpers = annotate_helpers
        self._unannotated_imports_noted = False
        self.type_oracle = type_oracle
        self._type_run_oracle = type_oracle
        self._type_run_baseline = None
        self._type_check_ran = False
        self._type_known = KnownErrors()
        self._type_checked = None
        self._type_names_any = {}
        self._type_unlooked = {}
        self._type_unreadable = frozenset()
        if snippet_formatter is not None and snippet_formatter_for_file is not None:
            raise ValueError("Supply either snippet_formatter or snippet_formatter_for_file")
        self.snippet_formatter = snippet_formatter
        self.snippet_formatter_for_file = snippet_formatter_for_file
        self.file_finisher = file_finisher
        self.incremental_global_passes = incremental_global_passes
        # Directory names left out of directory mode, such as ``tests`` when a
        # package carries its test suite inside itself (networkx: 77k of its
        # 198k lines).
        self.excluded_directories = tuple(excluded_directories)
        self.cross_module_helpers = cross_module_helpers
        self.parameterize_constants = parameterize_constants
        self.parameterize_builtins = parameterize_builtins
        self.include_ignored = include_ignored
        self.strict = strict
        self.complete_scope = complete_scope
        self._declared_complete_scope = complete_scope
        self._rebinding_sources: Dict[str, Optional[str]] = {}
        self._reported_rebindings: set[str] = set()
        self._pair_rebindings: set[str] = set()
        self.unifier = Unifier(
            max_parameters=max_parameters,
            parameterize_constants=parameterize_constants,
            promote_equal_hof_literals=promote_equal_hof_literals,
        )
        self.extractor = HygienicExtractor()
        # prefer_absolute_imports and pep420_namespace_packages are accepted
        # and ignored; see the docstring.
        # Default behavior: allow safe handling of globals/nonlocals by not parameterizing
        # them and promoting necessary declarations into the extracted function when needed.

        # Memoization caches keyed by the identity of AST nodes parsed for this engine run.
        self._assignment_cache: WeakKeyDictionary[ast.AST, Dict[int, bool]] = WeakKeyDictionary()
        self._used_names_cache: WeakKeyDictionary[ast.AST, FrozenSet[str]] = WeakKeyDictionary()
        self._value_producing_cache: WeakKeyDictionary[ast.AST, Dict[int, bool]] = (
            WeakKeyDictionary()
        )
        # A block guard is pure in the guard and the block's site (``BlockSite``:
        # its module's source and its function's and statements' positions); a
        # block takes part in every pair it forms, so its verdicts are computed
        # once. Keyed by value, so bounded and self-validating: a rewritten
        # module has another digest, and never evicted by path.
        self._block_guard_cache: BoundedCache[GuardKey, bool] = BoundedCache(
            self.STRUCTURAL_CACHE_LIMIT
        )
        # Unification is a function of the two blocks' nodes. The clustering
        # pass unifies one template against the same candidates for every pair
        # that shares it, so results are memoized per (block, block) within an
        # analysis; callers mutate substitutions, so a hit returns a copy.
        # Keyed by the two blocks' structure and what their callees denote
        # among the typing forms, valued by positions: a hit serves any later
        # block with the same structure and forms, including the same code
        # after a re-parse. Bounded and self-validating, so never evicted by
        # path.
        self._unify_cache: BoundedCache[UnifyKey, Optional[StoredSubstitution]] = BoundedCache(
            self.STRUCTURAL_CACHE_LIMIT
        )
        # Every pair that yields one template scans the whole file for sites
        # that can share its helper; with N similar blocks that is N^2 pairs
        # each scanning N sites. The scan is a function of the file's content
        # and the template alone, so it is computed once per template and its
        # sites are shared (the pair's own blocks are filtered out on the way
        # out). Keyed by content digest, so never evicted by path.
        self._cluster_scan_cache: BoundedCache[ClusterScanKey, Tuple[ClusteredSite, ...]] = (
            BoundedCache(
                self.CLUSTER_SCAN_CACHE_LIMIT,
                weight=len,
                weight_limit=self.CLUSTER_SCAN_SITE_LIMIT,
            )
        )
        # Structural ids per block, keyed weakly by the block's first node and
        # then by its length, so an entry vanishes with its tree instead of
        # pinning it (block entries were never evicted before).
        self._structural_ids: WeakKeyDictionary[ast.AST, Dict[int, str]] = WeakKeyDictionary()
        # Which file each analyzed function came from, and a digest of that
        # file's source: weak, so a function whose tree the analysis session
        # has dropped is forgotten with it instead of pinning the tree.
        self._function_sources: WeakKeyDictionary[FunctionNode, str] = WeakKeyDictionary()
        # Per-block analyses (binding snapshot, reassignment and unbinding
        # checks, the external names another function may rebind) depend on
        # the block's site, like the guards above, and are keyed the same way.
        self._per_block_cache: BoundedCache[PerBlockKey, object] = BoundedCache(
            self.STRUCTURAL_CACHE_LIMIT
        )
        self._argument_handoff_memo = ArgumentHandoffMemo()
        self._parse_cache: BoundedCache[Tuple[str, ParserConfiguration], ast.Module] = BoundedCache(
            64
        )
        # Every cache entry is registered under the absolute path(s) of the
        # file(s) it describes, so a file that changes between fixed-point
        # iterations evicts exactly its own entries and unchanged files keep
        # theirs across iterations.
        self._cache_entries_by_path: Dict[str, List[Tuple[MutableMapping[Any, Any], Any]]] = {}
        self._function_paths: WeakKeyDictionary[FunctionNode, str] = WeakKeyDictionary()
        self._extraction_exclusions: WeakKeyDictionary[
            FunctionNode, Tuple[Tuple[int, int], ...]
        ] = WeakKeyDictionary()
        self._function_index_cache: Optional[Tuple[Sequence[FunctionArtifact], FunctionIndex]] = (
            None
        )
        # Track helper name allocation per canonical file so helpers remain unique.
        self._helper_name_counters: Dict[str, int] = {}
        # Helper-shaped names anywhere in each project, scanned once per engine.
        self._project_helper_names: Dict[str, HelperNameClaims] = {}
        # What each project's coverage.py excludes, read once per engine.
        self._coverage_exclusions: Dict[str, CoverageExclusion] = {}
        self._forget_run_lookups()
        self._project_builtin_mapping_replacements: Mapping[str, bool] = {}
        # Local refreshes visit only the rewritten files. Keep prior root/fact
        # observations for other files so changing that subset is not mistaken
        # for a changed project dependency. An evicted observation fails closed.
        self._builtin_mapping_snapshots: BoundedCache[str, Tuple[Path, bool]] = BoundedCache(
            MAXIMUM_FILES
        )
        self._seen_proposals: Set[Hashable] = set()
        self._pair_rejection: Optional[RejectReason] = None
        self._pair_rejection_subject: Optional[str] = None
        self._pair_rejections: Dict[str, int] = {}
        self._location_detail = location_detail
        self._pair_left_alone = PairLocations(location_detail)
        self._census = AnalysisCensus()
        self._skips_reported: Set[str] = set()
        self._duplicate_pairs = 0
        self._proposing_pairs = 0
        self._pair_tally = PairTally()
        self._pair_identity: Optional[Hashable] = None
        self._trace_at_identity = 0
        self._captured_trace: Optional[List[str]] = None
        # The identities settled by this analysis's pairs so far, in pair order.
        self._settled_identities: Set[str] = set()
        self._checker_refusals = 0
        # Per-run record of what each applied extraction replaced: the original
        # block and the generated call, for the naming step's before/after view.
        self._change_log: List[AppliedChange] = []
        # Every file of the current analysis: helper names must be unique
        # across all of them, because any module may import from any other.
        self._analysis_paths: Tuple[str, ...] = ()
        self._project_writes: Dict[Path, ProjectWrites] = {}
        self._attribute_stores: Dict[Path, Optional[FrozenSet[str]]] = {}
        self._output_origin: Optional[Tuple[Path, Path]] = None
        self._signed_block_cache: WeakKeyDictionary[
            FunctionNode, List[Tuple[Tuple[int, int], List[ast.stmt], BlockSignature]]
        ] = WeakKeyDictionary()
        self._signed_expression_cache: WeakKeyDictionary[
            FunctionNode, List[Tuple[Tuple[int, int], List[ast.stmt], BlockSignature]]
        ] = WeakKeyDictionary()
        self._exact_truth_blocks: WeakKeyDictionary[ast.AST, List[ast.stmt]] = WeakKeyDictionary()

    def _forget_run_lookups(self) -> None:
        super()._forget_run_lookups()
        self._input_function_lines: Dict[_InputFunctionName, List[int]] = {}
        self._repeated_definitions: Dict[str, Dict[int, Tuple[_InputFunctionName, int]]] = {}
        self._pass_to_input_lines: Dict[Tuple[str, int], int] = {}
        self._signature_filter = lru_cache(maxsize=16_384)(quick_filter)

    # --- Debug helpers ---
    def _debug_reject(
        self,
        reason: RejectReason,
        pair: "CodeBlockPair",
        detail: Optional[str] = None,
        *,
        subject: Optional[str] = None,
    ) -> None:
        """Note why the pair is declined, and trace it when DEBUG_PROPOSAL_REJECTIONS is set.

        The reason is kept for ``_judge_pair``, which counts it, together with
        ``subject``, what the reason names, when it names something. The trace
        names each block by its file, function and line range
        (``path::function@(start, end)``), so a trace over many files locates
        every pair it declines.
        """
        self._pair_rejection = reason
        self._pair_rejection_subject = subject
        if not debugging(REJECTIONS):
            return
        first = _traced_block(pair.file_path, pair.function1_name, pair.block1_range)
        second = _traced_block(pair.file_path2, pair.function2_name, pair.block2_range)
        msg = f"REJECT[{reason}]: {first} <-> {second}"
        if detail:
            msg += f" :: {detail}"
        self._trace_rejection(msg)

    def _trace_rejection(self, line: str) -> None:
        """Write ``line`` to the rejection trace, or hold it for a verdict settled later."""
        if self._captured_trace is None:
            REJECTIONS.debug(line)
        else:
            self._captured_trace.append(line)

    def _debug_decline_site(
        self,
        reason: RejectReason,
        pair: "CodeBlockPair",
        function: FunctionNode,
        nodes: Sequence[ast.stmt],
        detail: object,
    ) -> None:
        """Trace a further occurrence that cannot join ``pair``'s helper, which the pair keeps.

        Not the pair's reason, since the pair is not declined: its helper is
        still proposed, for the sites that can share it.
        """
        if not debugging(REJECTIONS):
            return
        lines = (nodes[0].lineno, nodes[-1].end_lineno or nodes[-1].lineno) if nodes else None
        site = _traced_block(pair.file_path, function.name, lines)
        first = _traced_block(pair.file_path, pair.function1_name, pair.block1_range)
        second = _traced_block(pair.file_path2, pair.function2_name, pair.block2_range)
        self._trace_rejection(
            f"DECLINE-SITE[{reason}]: {site} joins no helper of {first} <-> {second} :: {detail}"
        )

    def analyze_file(self, file_path: str) -> List[RefactoringProposal]:
        """
        Analyze a Python file and find refactoring opportunities.

        Args:
            file_path: Path to Python file

        Returns:
            List of refactoring proposals
        """
        return self.analyze_files([file_path])

    @with_source_policy
    def analyze_directory(
        self,
        directory: str,
        recursive: bool = True,
        *,
        progress: ProgressMode = DEFAULT_PROGRESS,
        changed_files: Optional[FrozenSet[str]] = None,
    ) -> List[RefactoringProposal]:
        """
        Analyze all Python files in a directory and find refactoring opportunities.

        Args:
            directory: Path to directory
            recursive: Whether to search subdirectories (default: True)
            progress: How progress is shown (see ``ProgressMode``).
            changed_files: When given, only pairs with a function in one of
                these files are considered (see ``incremental_global_passes``).

        Returns:
            List of refactoring proposals
        """
        python_files = self._find_python_files(directory, recursive)

        if not python_files:
            self._census = AnalysisCensus(skipped=self._input_skips())
            self._reset_pair_report()
            self._pair_tally = PairTally()
            return []

        LOG.debug("Found %d Python files in %s", len(python_files), directory)

        # Analyze all files together
        return self.analyze_files(python_files, progress=progress, changed_files=changed_files)

    @with_source_policy
    def _find_python_files(self, directory: str, recursive: bool = True) -> List[str]:
        """
        Find all Python files in a directory.

        Args:
            directory: Directory to search
            recursive: Whether to search subdirectories

        Returns:
            List of Python file paths
        """
        omitted: dict[Path, str] = {}
        files = python_sources(
            Path(directory),
            recursive=recursive,
            excluded=self.excluded_directories,
            include_ignored=self.include_ignored,
            skipped=omitted.__setitem__,
        )
        if self._output_origin is not None and not self.include_ignored:
            origin, stage = self._output_origin
            originals = {path: origin / path.relative_to(stage) for path in files}
            ignored = ignored_by_git(origin, originals.values())
            omitted.update(
                (path, "Git ignores it (use --include-ignored to analyse it)")
                for path, original in originals.items()
                if original in ignored
            )
            files = [path for path in files if originals[path] not in ignored]
        policy = current_source_policy()
        assert policy is not None  # Set by with_source_policy.
        policy.omitted = omitted
        return [str(path) for path in files]

    def _input_skips(self) -> Tuple[SkippedFile, ...]:
        """Include preflight omissions even when they never entered the stage."""
        policy = current_source_policy()
        if policy is None:
            return ()
        reasons = {str(path): reason for path, reason in policy.omitted.items()}
        for path, reason in policy.skipped.items():
            if self._output_origin is not None:
                origin, stage = self._output_origin
                if path.is_relative_to(origin):
                    path = stage / path.relative_to(origin)
            reasons[str(path)] = reason
        return tuple(SkippedFile(path, reason) for path, reason in sorted(reasons.items()))

    @with_source_policy
    @progress_run(inherit=True)
    def analyze_files(
        self,
        file_paths: List[str],
        *,
        progress: ProgressMode = DEFAULT_PROGRESS,
        invalidate_paths: Optional[List[str]] = None,
        changed_files: Optional[FrozenSet[str]] = None,
        program_root: Optional[Path] = None,
    ) -> List[RefactoringProposal]:
        """Analyze multiple files using the compiler-style pipeline and return proposals.

        Args:
            file_paths: The files to analyze together.
            progress: How progress is shown (see ``ProgressMode``).
            program_root: Read-only consumer scope supplied by the entry point.
            invalidate_paths: Re-parse and re-analyze these paths even if cached.
            changed_files: When given, only pairs with a function in one of
                these files are considered (see ``incremental_global_passes``).
        """
        stage = self._output_origin[1] if self._output_origin is not None else None
        with (
            sharing_analysis_sources(check_ast_immutable=self._settings.check_ast_immutable),
            sharing_if_transfer_sources(),
            sharing_resource_answers(self.import_graph, stage),
            sharing_base_answers(self.import_graph, stage),
            sharing_compiler_literal_facts(),
            sharing_return_source_uses(self),
            deferring_pair_if_proofs(self),
        ):
            return self._analyze_files(
                file_paths,
                progress=progress,
                invalidate_paths=invalidate_paths,
                changed_files=changed_files,
                program_root=program_root,
            )

    def _analyze_files(
        self,
        file_paths: List[str],
        *,
        progress: ProgressMode,
        invalidate_paths: Optional[List[str]],
        changed_files: Optional[FrozenSet[str]],
        program_root: Optional[Path],
    ) -> List[RefactoringProposal]:
        """Analyze with the caller's shared, bounded source context active."""
        # The index and last unification's inputs belong to one analysis.
        # Release them even when the next analysis has no candidate pairs.
        self._function_index_cache = None
        self.unifier.release_blocks()
        # Every file of the analysis must fit, or each pass re-parses them all.
        self.analysis_session.hold_at_least(
            len(file_paths), sum(_size_or_zero(path) for path in file_paths)
        )
        if self._output_origin is None:
            # Outside a fixed-point run the analysis is the run.
            self._forget_run_lookups()
            self.import_graph.begin_run()
            self._skips_reported = set()
        stale = {os.path.abspath(path) for path in (invalidate_paths or ())}
        stale.update(
            os.path.abspath(path) for path in file_paths if not self.analysis_session.reusable(path)
        )
        if stale:
            # Re-reading an uncached or warning-producing source can itself
            # be observable. Keep the ordinary reporting pass in that case.
            self._report_if_covered = None
        for path in stale:
            self._evict_cached_analysis(path)
        self._analysis_paths = tuple(file_paths)
        from .rebinding import rebinding_scope

        roots = {path: self._project_root_in_run(path) for path in file_paths}
        self.complete_scope, self._rebinding_sources = rebinding_scope(
            file_paths,
            declared_complete=self._declared_complete_scope,
            program_root=(
                self._output_origin[1] if self._output_origin is not None else program_root
            ),
            project_roots=roots,
            excluded=self.excluded_directories,
        )
        mapping_writes = {
            root: project_may_replace_builtin_mapping(root, frozenset(self.excluded_directories))
            for root in sorted(set(roots.values()))
        }
        replacements = {os.path.abspath(path): mapping_writes[root] for path, root in roots.items()}
        mapping_changed = False
        for path, root in roots.items():
            absolute = os.path.abspath(path)
            snapshot = (root, mapping_writes[root])
            if self._builtin_mapping_snapshots.get(absolute) != snapshot:
                mapping_changed = True
            self._builtin_mapping_snapshots.put(absolute, snapshot)
        if mapping_changed:
            # A third, unchanged/excluded module can change every candidate's
            # mapping dependency. Neither file digests nor changed-file pairing
            # alone capture that input to clustered-call admission.
            self._cluster_scan_cache.clear()
            changed_files = None
        self._project_builtin_mapping_replacements = replacements
        if self.cross_module_helpers and file_paths:
            # Read the program's imports before any pair is judged or a
            # worker forked, once for the project; a run's stage has them.
            program = self.import_graph.program_for(Path(file_paths[0]))
            # A file importing a module the tree lacks takes part in no pair.
            left_out = [path for path in file_paths if program.leaves_unchanged(Path(path))]
            file_paths = [path for path in file_paths if path not in set(left_out)]
        else:
            left_out = []

        def take_census(census: AnalysisCensus) -> None:
            # Each pass of a run reads the files again; a file it cannot read
            # is reported once a run, not once a pass.
            policy = current_source_policy()

            def input_identity(path: str) -> str:
                return str(policy.original(Path(path))) if policy is not None else path

            for skipped in census.skipped:
                path = Path(skipped.path)
                identity = input_identity(skipped.path)
                if identity not in self._skips_reported:
                    self._skips_reported.add(identity)
                    warn_skipped(path, skipped.reason)
            self._census = dataclasses.replace(
                census,
                skipped=tuple(
                    {
                        input_identity(item.path): item
                        for item in (*self._input_skips(), *census.skipped)
                    }.values()
                )
                + tuple(SkippedFile(path, IMPORTS_A_MISSING_MODULE) for path in left_out),
            )
            # Reading has finished even if the deadline interrupts pair evaluation.
            if self._run_census is None:
                self._run_census = self._census
            elif self._output_origin is not None:
                limits = {
                    entry.path: [
                        dataclasses.replace(f, line=line)
                        for f in entry.limited_functions
                        if (line := self._pass_to_input_lines.get((entry.path, f.line))) is not None
                    ]
                    for entry in census.not_examined
                    if entry.limited_functions
                }
                if limits:
                    self._run_census = self._run_census.with_function_limits(limits)

        return run_pipeline(
            file_paths,
            engine=self,
            progress=progress,
            invalidate_paths=invalidate_paths,
            session=self.analysis_session,
            changed_files=changed_files,
            census=take_census,
        )

    #: Entries kept per structural cache; oldest are dropped beyond this.
    STRUCTURAL_CACHE_LIMIT = 250_000
    #: Whole-file clustering scans kept; each holds every site of one template.
    CLUSTER_SCAN_CACHE_LIMIT = 4096
    #: Sites held across those scans: a thousand near-identical functions give
    #: every scan a thousand sites, and 4096 such scans held 8 GB.
    CLUSTER_SCAN_SITE_LIMIT = 200_000
    #: When a file's eviction-index list grows past this, drop entries the caches no longer hold.
    _EVICTION_INDEX_PRUNE_AT = 4096

    def _parse_source(self, source: str) -> ast.Module:
        """``ast.parse(source)``, remembered for the last few sources; callers never mutate the tree."""
        if not parsing_is_pure(source):
            return ast.parse(source)
        key = source, parser_configuration()
        tree = self._parse_cache.get(key)
        if tree is None:
            tree = self._parse_cache.put(key, ast.parse(source))
        return tree

    def _sid(self, nodes: Sequence[ast.AST]) -> str:
        """The structural id of a contiguous block, or of a function, computed once.

        Memoized per (first node, length): the engine only asks about
        contiguous statement blocks and single functions, and two such
        sequences that start at one node and have one length are the same
        sequence. The memo is weak on the first node, so it needs no
        registration by path: a re-parsed file's old nodes take their
        entries with them.
        """
        if not nodes:
            return structural_id(nodes)
        by_length = self._structural_ids.get(nodes[0])
        if by_length is None:
            by_length = {}
            self._structural_ids[nodes[0]] = by_length
        cached = by_length.get(len(nodes))
        if cached is None:
            cached = structural_id(nodes)
            by_length[len(nodes)] = cached
        return cached

    def _module_digest(self, func: Optional[FunctionNode]) -> Optional[str]:
        """A digest of the module source a function came from, for module-wide analyses."""
        return self._function_sources.get(func) if func is not None else None

    def _block_site(self, func: FunctionNode, nodes: Sequence[ast.stmt]) -> Optional[BlockSite]:
        """Where ``nodes`` stand: their module, their function and their statements.

        None for a function this analysis did not record, or an empty block,
        which is then judged afresh on every call: without its module's
        digest nothing identifies what a verdict about it would depend on.
        """
        digest = self._module_digest(func)
        if digest is None or not nodes:
            return None
        first = nodes[0]
        expression = expression_site(nodes)
        return BlockSite(
            digest,
            (func.lineno, func.col_offset),
            (first.lineno, first.col_offset, len(nodes)),
            (
                None
                if expression is None
                else (
                    first.end_lineno or first.lineno,
                    first.end_col_offset or first.col_offset,
                    expression.exact_truth,
                )
            ),
        )

    def _remember(
        self, paths: Iterable[Optional[str]], cache: MutableMapping[Any, Any], key: Any
    ) -> None:
        """Register a cache entry under the files it depends on."""
        for path in paths:
            if path is not None:
                entries = self._cache_entries_by_path.setdefault(os.path.abspath(path), [])
                entries.append((cache, key))
                if len(entries) > self._EVICTION_INDEX_PRUNE_AT:
                    # Entries whose keys the bounded caches already dropped are
                    # dead weight; without this the index grew without bound.
                    entries[:] = [(c, k) for c, k in entries if k in c]

    def _evict_cached_analysis(self, path: str) -> None:
        """Drop every cache entry that depends on ``path``."""
        absolute = os.path.abspath(path)
        for cache, key in self._cache_entries_by_path.pop(absolute, ()):
            cache.pop(key, None)
        for function, function_path in tuple(self._function_paths.items()):
            if os.path.abspath(function_path) == absolute:
                del self._function_paths[function]
                self._function_sources.pop(function, None)
                self._extraction_exclusions.pop(function, None)

    def _function_index(self, all_functions: Sequence[FunctionArtifact]) -> FunctionIndex:
        """The index of ``all_functions``, built once and shared by every pair of the analysis.

        Keyed by the list's identity; the list is held alongside the index, so
        its identity cannot be recycled while the entry is live.
        """
        cached = self._function_index_cache
        if cached is None or cached[0] is not all_functions:
            cached = (all_functions, FunctionIndex.build(all_functions))
            self._function_index_cache = cached
        return cached[1]

    def _record_function_paths(self, all_functions: Sequence[FunctionArtifact]) -> None:
        exclusions: Dict[str, Tuple[Tuple[int, int], ...]] = {}
        for entry in all_functions:
            if entry.file_path not in exclusions:
                exclusions[entry.file_path] = (
                    tuple(
                        definition.line_range
                        for definition in protected_definitions(
                            entry.source,
                            entry.scope_analyzer.analyzed_tree or self._parse_source(entry.source),
                        )
                    )
                    if "# towel: no-extract" in entry.source
                    else ()
                )
            self._function_paths[entry.node] = entry.file_path
            self._function_sources[entry.node] = entry.module_digest
            if exclusions[entry.file_path]:
                self._extraction_exclusions[entry.node] = exclusions[entry.file_path]
            else:
                self._extraction_exclusions.pop(entry.node, None)

    def _reset_pair_report(self) -> None:
        if self._output_origin is None:
            # A standalone analysis replaces last_left_alone, but callers can
            # still ask run_report for the preceding completed fixed-point run.
            self._release_report_locations(preserve=True)
        self._pair_rejections = {}
        self._pair_left_alone = PairLocations(
            self._location_detail if self._collect_locations else "counts",
            # Only a fixed-point run reports why each pair of modules shared nothing.
            self.cross_module_helpers and self._output_origin is not None,
            self._stage_report_path,
        )

    def process_block_pairs(
        self,
        block_pairs: List[CodeBlockPair],
        all_functions: Sequence[FunctionArtifact],
        class_infos: List[ClassInfo],
        *,
        progress: ProgressMode,
    ) -> List[RefactoringProposal]:
        self._reset_pair_report()
        self._duplicate_pairs = self._proposing_pairs = 0
        self._pair_tally = PairTally()
        if not block_pairs:
            return []

        self._seen_proposals.clear()
        self._settled_identities = set()
        self._record_function_paths(all_functions)
        if self._should_use_parallel(len(block_pairs)):
            self._prepare_python_floors_for_workers({entry.file_path for entry in all_functions})
            proposals = self._evaluate_pairs_parallel(
                block_pairs, all_functions, class_infos, progress=progress
            )
        else:
            proposals = self._evaluate_pairs_serial(
                block_pairs,
                all_functions,
                class_infos,
                progress=progress,
            )
        # A settled proposal that repeats an earlier one is dropped when the
        # proposals are made distinct, so its pair is a duplicate too.
        repeats = self._proposing_pairs - len(proposals)
        self._pair_tally = PairTally(
            len(block_pairs), self._duplicate_pairs + repeats, len(proposals)
        )
        return proposals

    def _judge_pair(
        self,
        pair: CodeBlockPair,
        all_functions: Sequence[FunctionArtifact],
        class_infos: List[ClassInfo],
    ) -> Optional[RefactoringProposal]:
        """The pair's proposal, counting the reason when it is declined.

        A pair declined only because another pair already proposed the same
        refactoring loses nothing, so it is not counted. A pair declined
        without a traced reason is counted as ``other``, and a reason naming
        something is counted with it: ``builtin_may_differ_by_module[len]``.
        Pairs are judged here in their own order; forked evaluation judges
        them out of it (``_pair_verdict``) and settles them in it.
        """
        return self._settle(pair, self._pair_verdict(pair, all_functions, class_infos))

    def _pair_verdict(
        self,
        pair: CodeBlockPair,
        all_functions: Sequence[FunctionArtifact],
        class_infos: List[ClassInfo],
    ) -> PairVerdict:
        """``pair`` judged, with its trace held back and nothing counted; see ``PairVerdict``."""
        self._pair_rebindings = set()
        self._pair_rejection = None
        self._pair_rejection_subject = None
        self._pair_identity = None
        self._trace_at_identity = 0
        captured: Optional[List[str]] = [] if debugging(REJECTIONS) else None
        self._captured_trace = captured
        try:
            proposal = self._try_refactor_pair_multi_file(pair, all_functions, class_infos)
        finally:
            self._captured_trace = None
        lines = tuple(captured or ())
        mark = len(lines) if self._pair_identity is None else self._trace_at_identity
        duplicate = proposal is None and self._pair_rejection is RejectReason.DUPLICATE_PROPOSAL
        return PairVerdict(
            proposal,
            None if self._pair_identity is None else identity_digest(self._pair_identity),
            None if proposal is not None or duplicate else self._rejection_key(pair),
            lines[:mark],
            lines[mark:],
            tuple(sorted(self._pair_rebindings)),
        )

    def _settle(self, pair: CodeBlockPair, verdict: PairVerdict) -> Optional[RefactoringProposal]:
        """Trace and count ``verdict``, the next pair in this analysis's order; its proposal, if any.

        A pair whose proposal an earlier pair already settled is a duplicate,
        whatever its own judgement found beyond the duplicate check.
        """
        for reason in verdict.rebindings:
            if reason not in self._reported_rebindings:
                self._reported_rebindings.add(reason)
                LOG.warning(reason)
        duplicate = verdict.identity is not None and verdict.identity in self._settled_identities
        if verdict.identity is not None:
            self._settled_identities.add(verdict.identity)
        for line in verdict.before_identity:
            self._trace_rejection(line)
        if duplicate:
            self._debug_reject(RejectReason.DUPLICATE_PROPOSAL, pair)
            self._duplicate_pairs += 1
            return None
        for line in verdict.after_identity:
            self._trace_rejection(line)
        if verdict.counted is not None:
            self._pair_rejections[verdict.counted] = (
                self._pair_rejections.get(verdict.counted, 0) + 1
            )
            self._pair_left_alone.add(pair, verdict.counted)
        elif verdict.proposal is None:
            # Its own judgement found the duplicate (``_finish_proposal``).
            self._duplicate_pairs += 1
        else:
            self._proposing_pairs += 1
        return verdict.proposal

    def _rejection_key(self, pair: CodeBlockPair) -> str:
        """What the pair just declined counts under: its reason, with what the reason names.

        A pair of expression candidates is counted apart from pairs of
        statement blocks (``expression_count``): its sentence speaks of an
        expression, and some reasons mean something else for one.
        """
        reason, subject = self._pair_rejection, self._pair_rejection_subject
        counted = (
            "other"
            if reason is None
            else str(reason) if subject is None else f"{reason}[{subject}]"
        )
        return expression_count(counted) if is_expression_block(pair.block1_nodes) else counted

    @property
    def declined_pairs(self) -> Mapping[str, int]:
        """How many candidate pairs the latest analysis declined, by ``RejectReason``.

        A pair of expression candidates is counted under ``expression_count``
        of its reason, apart from the pairs of statement blocks.
        """
        return dict(self._pair_rejections)

    @property
    def last_census(self) -> AnalysisCensus:
        """What the latest analysis read: its files, their functions, the files it skipped."""
        return self._census

    @property
    def last_pair_tally(self) -> PairTally:
        """How the latest analysis's candidate pairs ended, apart from the declined ones."""
        return self._pair_tally

    @property
    def last_explained_places(self) -> Mapping[str, ReasonPlaces]:
        """The largest places for each reason when the CLI requests an explanation."""
        return self._pair_left_alone.explained

    @property
    def last_left_alone(self) -> Tuple[LeftAlone, ...]:
        """Where each candidate pair the latest analysis declined stands, with its reason."""
        return tuple(self._pair_left_alone.locations())

    def _allocate_helper_name(
        self,
        file_path: str,
        *,
        prefix: str,
        related_paths: Sequence[str] = (),
    ) -> str:
        """The next ``{prefix}_N`` for ``file_path``, past every number these files spell.

        The number is shared by every prefix and counts past any helper-shaped
        name in the file, the files the proposal touches, and every analysed
        file, so a name is unique across a run whatever its prefix.
        """

        counter = max(
            self._helper_name_counters.get(file_path, 0),
            *(
                self._discover_helper_counter_seed(path)
                for path in {file_path, *related_paths, *self._analysis_paths}
            ),
        )
        helper_name = f"{prefix}_{counter}"
        self._helper_name_counters[file_path] = counter + 1
        return helper_name

    def _discover_helper_counter_seed(self, file_path: str) -> int:
        """Prime the helper counter based on existing helper names in a file."""

        try:
            content = read_source(file_path)
        except (OSError, UnicodeError, SyntaxError):
            return 0

        pattern = re.compile(r"(?<!\w)_{1,2}extracted_func(?:_(\d+))?(?!\w)")
        max_seen = -1
        for match in pattern.finditer(content):
            suffix = match.group(1)
            idx = int(suffix) if suffix is not None else 0
            if idx > max_seen:
                max_seen = idx
        return max_seen + 1

    def _locate_run_limits(
        self, functions: Sequence[FunctionArtifact], limits: Dict[str, List[LimitedFunction]]
    ) -> None:
        """Locate surviving input definitions in the current tree, including same-name siblings."""
        first = self._run_census is None
        if self._output_origin is None or (
            not first and not limits and not self._repeated_definitions
        ):
            return
        self._pass_to_input_lines = {}
        grouped: Dict[_InputFunctionName, List[int]] = {}
        for f in functions:
            if first or f.file_path in limits or f.file_path in self._repeated_definitions:
                name = (f.file_path, tuple(f.ancestry), f.class_name, f.node.name)
                grouped.setdefault(name, []).append(f.node.lineno)

        for path in {key[0] for key in grouped}:
            self._repeated_definitions.pop(path, None)
        for name, current_lines in grouped.items():
            path = name[0]
            if first:
                self._input_function_lines[name] = current_lines
            input_lines = self._input_function_lines.get(name, [])
            for current, original in zip(current_lines, input_lines):
                if path in limits:
                    self._pass_to_input_lines[path, current] = original
                if len(input_lines) > 1:
                    self._repeated_definitions.setdefault(path, {})[current] = (name, original)

    def _applied(self, proposal: RefactoringProposal, written: FrozenSet[str]) -> None:
        """Remove nested definitions from their old scope when the enclosing block moves."""
        super()._applied(proposal, written)
        for replacement in proposal.replacements:
            path = replacement.file_path or proposal.file_path
            repeated = self._repeated_definitions.get(path)
            if not repeated or replacement.expression is not None:
                continue
            first, last = replacement.line_range
            # A nested def starts strictly after the compound statement that
            # contains it. Replacing a one-line function's body keeps its def.
            for line in [line for line in repeated if first < line <= last]:
                name, original = repeated.pop(line)
                self._input_function_lines[name].remove(original)

    def find_block_pairs(
        self,
        all_functions: Sequence[FunctionArtifact],
        *,
        progress: ProgressMode = DEFAULT_PROGRESS,
        changed_files: Optional[FrozenSet[str]] = None,
    ) -> List[CodeBlockPair]:
        """
        Find candidate pairs of similar code blocks, in two functions or twice in one.

        The two functions share a file unless ``cross_module_helpers`` is
        set, when they may be anywhere in the analysis. Two blocks of one
        function pair when they share no line, the earlier one first. Above
        MAX_SAME_FUNCTION_WINDOWS, a bounded selection of eligible windows
        participates in this search. Each can still pair with any
        eligible window of another function.

        Args:
            all_functions: The analyzed functions with their context
            progress: How progress is shown (see ``ProgressMode``).
            changed_files: When given, only pairs with a function in one of
                these files are considered (see ``incremental_global_passes``).

        Returns:
            List of code block pairs
        """

        self._record_function_paths(all_functions)
        # Read each project's coverage configuration here, before evaluation
        # forks, so a configuration that cannot be read is reported once.
        for path in sorted({entry.file_path for entry in all_functions}):
            self._coverage_exclusion(path)
        # Eligibility precedes block materialization: a function has no
        # partner if it is a module singleton, cross-module helpers are off,
        # and its body is too short to hold two blocks. Earlier partners
        # count too, including generated helpers from previous passes. Keep
        # incremental filtering below the budget calculation, as before.
        partners = _Partners.of(all_functions, self.cross_module_helpers, self.min_lines)
        # A function's statement blocks, then its expression candidates: the
        # two never share a bucket (``expression_signature``).
        blocks = [
            (
                self._signed_blocks(entry.node) + self._signed_expressions(entry.node)
                if partners.participates(index)
                else []
            )
            for index, entry in enumerate(all_functions)
        ]
        buckets = [_bucketed(function_blocks) for function_blocks in blocks]
        limited: Dict[int, _FunctionBuckets] = {}
        eligible: Dict[int, Counter[BlockBucketKey]] = {}
        for index, bucket in enumerate(buckets):
            if index in partners.repeats and (result := _limit_same_function(bucket)) is not None:
                limited[index], eligible[index] = result
        excluded = _buckets_over_budget(buckets, limited, self.max_candidate_pairs, partners)
        if excluded:
            buckets = [bucket.without(excluded) for bucket in buckets]
            limited = {index: bucket.without(excluded) for index, bucket in limited.items()}
        accepts_signatures = (
            self._signature_filter
            if self._output_origin is not None and memoizing()
            else quick_filter
        )
        reporter = _PairingProgress(progress, partners.function_pairs)
        # The changed set holds absolute paths; the analysis spells paths as
        # the caller gave them (a relative output directory stays relative).
        changed = (
            None if changed_files is None else {os.path.abspath(path) for path in changed_files}
        )
        limits_by_file: Dict[str, List[LimitedFunction]] = {}
        for index, retained in limited.items():
            entry = all_functions[index]
            if changed is not None and os.path.abspath(entry.file_path) not in changed:
                continue
            total = sum(n for key, n in eligible[index].items() if key not in excluded)
            kept = sum(len(members) for members in retained.by_key.values())
            # Every counted window had a disjoint partner in its own surviving
            # bucket. Omitting even the whole bucket therefore loses a comparison.
            if kept < total:
                limits_by_file.setdefault(entry.file_path, []).append(
                    LimitedFunction(entry.node.name, entry.node.lineno, total, kept)
                )
        pairs: List[CodeBlockPair] = LimitedSearchPairs(limits_by_file) if limits_by_file else []
        requested = self._report_if_covered
        # An omitted pair may spend the relaxed resource allowance. A pair
        # that can redirect to an existing function may also emit a rebinding
        # warning. In those cases even a terse CLI report can observe it.
        if requested is not None and (not self.strict or self.complete_scope):
            requested = "all"
        covers_report = requested is not None and not excluded
        try:
            for i, first in enumerate(all_functions):
                file1_changed = changed is None or os.path.abspath(first.file_path) in changed
                for j in partners.after(i):
                    second = all_functions[j]
                    if (
                        changed is not None
                        and not file1_changed
                        and os.path.abspath(second.file_path) not in changed
                    ):
                        if (
                            covers_report
                            and (
                                requested == "all"
                                or (
                                    requested == "module_conditions"
                                    and first.file_path != second.file_path
                                )
                            )
                            and not buckets[i].keys.isdisjoint(buckets[j].keys)
                        ):
                            covers_report = False
                        continue  # both files unchanged since the last global pass: verdict stands
                    # Only blocks in a bucket the other function also has can pair;
                    # the tolerance check is still the unchanged quick_filter.
                    left, right = buckets[i], buckets[j]
                    if i == j and i in limited:
                        left = right = limited[i]
                    if not left.keys.isdisjoint(right.keys):
                        for (block1_range, block1_nodes, sig1), key1 in zip(
                            left.blocks, left.block_keys
                        ):
                            for block2_range, block2_nodes, sig2 in right.by_key.get(key1, []):
                                if i == j and not block1_range[1] < block2_range[0]:
                                    continue  # one function: the earlier block first, apart
                                if not accepts_signatures(sig1, sig2):
                                    continue
                                if is_expression_block(block1_nodes):
                                    if i == j:
                                        # Expressions pair across functions only
                                        # (DECISIONS, "Expressions are candidates").
                                        continue
                                    forms = self._expression_pair(
                                        first, second, block1_nodes, block2_nodes
                                    )
                                    if forms is None:
                                        continue
                                    block1_nodes, block2_nodes = forms
                                pairs.append(
                                    CodeBlockPair(
                                        file_path=first.file_path,
                                        function1_name=first.node.name,
                                        function2_name=second.node.name,
                                        block1_range=block1_range,
                                        block2_range=block2_range,
                                        block1_nodes=block1_nodes,
                                        block2_nodes=block2_nodes,
                                        file_path2=second.file_path,
                                        class1_name=first.class_name,
                                        class2_name=second.class_name,
                                        enclosing_function1_name=first.enclosing_function,
                                        enclosing_function2_name=second.enclosing_function,
                                        function1_ancestry=first.ancestry,
                                        function2_ancestry=second.ancestry,
                                        scope_analyzer1=first.scope_analyzer,
                                        scope_analyzer2=second.scope_analyzer,
                                        root_scope1=first.root_scope,
                                        root_scope2=second.root_scope,
                                        source1=first.source,
                                        source2=second.source,
                                        function1_node=first.node,
                                        function2_node=second.node,
                                    )
                                )
                    reporter.function_pair_done(len(pairs))
        finally:
            reporter.finish()
        if covers_report:
            self._release_report_locations(preserve=False)
            self._collect_locations = True
        self._locate_run_limits(all_functions, limits_by_file)
        return pairs

    def _expression_pair(
        self,
        first: FunctionArtifact,
        second: FunctionArtifact,
        block1: List[ast.stmt],
        block2: List[ast.stmt],
    ) -> Optional[Tuple[List[ast.stmt], List[ast.stmt]]]:
        """The blocks two expression candidates pair as, or None when they share nothing.

        Two expressions with one root are a pair only if they unify with
        enough left in common for a helper to hold (``MINIMUM_SYNTAX_UNITS``,
        counting each differing part as the parameter that stands for it):
        unlike two runs of statements of the same kinds, most such
        expressions are unrelated (497 of 655 in rich), and an unrelated pair
        is not similar code a run should count or report.
        The unification is the one the pair's evaluation asks for again, and
        finds remembered.

        Strict mode pairs each site in the form that tests truth exactly as
        the site did (``ExpressionSite.exact_truth``); a pair whose sites
        disagree unifies in neither form and is declined when it is judged
        (``truth_test_repeated``).
        """
        site1, site2 = expression_site(block1), expression_site(block2)
        if site1 is None or site2 is None:
            return None
        plain = (block1, block2)
        if self.strict and truth_decides(site1.expression):
            block1, block2 = (
                self._in_exact_truth_form(block) if site.tests_truth else block
                for block, site in ((block1, site1), (block2, site2))
            )
        compared = (block1, block2) if site1.tests_truth == site2.tests_truth else plain
        substitution = self._unify_memoized(
            compared,
            [{}, {}],
            (
                ModuleText(first.file_path, first.source),
                ModuleText(second.file_path, second.source),
            ),
            thread_literal_pools=os.path.abspath(first.file_path)
            != os.path.abspath(second.file_path),
        )
        if substitution is None:
            return None
        whole = {id(site1.expression), id(site2.expression)} | {
            id(getattr(block[0], "value", None)) for block in compared
        }
        differing = [
            expression
            for arguments in substitution.param_expressions.values()
            for index, expression in arguments
            if index == 0
        ]
        if any(id(expression) in whole for expression in differing):
            return None  # the whole expression would be the argument: nothing is shared
        # What is left in common must be able to repay a helper at two sites.
        shared = (
            syntax_units(site1.expression)
            - sum(syntax_units(expression) for expression in differing)
            + len(substitution.param_expressions)
        )
        if shared < MINIMUM_SYNTAX_UNITS:
            return None
        return block1, block2

    # ------------------------------------------------------------------
    # ------------------------------------------------------------------

    @property
    def change_log(self) -> Sequence[AppliedChange]:
        """Every helper call site the last fixed-point run rewrote, in application order.

        Both drivers reset it when they start. Every site is a call of a helper
        the run inserted, since no site is redirected to an existing function.
        """
        return tuple(self._change_log)

    def invalidate_paths(self, paths: List[str]) -> None:
        """Forget every analysis and cached source line of ``paths``; they were rewritten."""
        self.analysis_session.invalidate(paths)
        for path in paths:
            self._source_lines_cache.pop(path, None)
