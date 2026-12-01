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

"""The state and cross-cutting operations the engine's mixins rely on.

``UnificationRefactorEngine`` is assembled from mixins, one per
responsibility (block analysis, pair evaluation, placement, reuse,
insertion, annotation wiring, materialization, clustering, parallel
evaluation, the fixed-point drivers). Each mixin is a class in its own
module and reaches the rest of the engine only through the attributes and
methods declared here, so a reader of one module sees exactly what it
depends on, and mypy checks that the engine provides it. The engine's
constructor assigns every attribute; each method stub names the class that
implements it.
"""

from __future__ import annotations

import ast
import os
from dataclasses import dataclass
from pathlib import Path
from typing import (
    NamedTuple,
    Any,
    Callable,
    Hashable,
    Dict,
    FrozenSet,
    Iterable,
    List,
    Mapping,
    MutableMapping,
    Optional,
    Sequence,
    Set,
    Tuple,
)
from weakref import WeakKeyDictionary

from ..analysis_sources import ParserConfiguration
from ..coverage_config import CoverageExclusion, coverage_exclusion
from ..diagnostics import LOG, Settings
from ..type_baseline import CheckedChange, KnownErrors
from ..type_inference import CheckResult, TypeDiagnostic, TypeOracle
from .block_signature import BlockSignature
from .bounded_cache import BoundedCache, memoizing
from .argument_ownership import ArgumentHandoffMemo
from .extractor import HygienicExtractor
from .function_index import FunctionIndex
from .pair_locations import PairLocations
from .models import (
    AnalysisCensus,
    AppliedChange,
    ClassInfo,
    ClusterContext,
    CodeBlockPair,
    FunctionArtifact,
    FunctionNode,
    PairTally,
    PairVerdict,
    RefactoringProposal,
    RejectReason,
    Replacement,
)
from .static_positions import TypingForms
from .structural_memo import StoredSubstitution
from .unifier import Unifier
from .progress import DEFAULT_PROGRESS, ProgressMode
from .import_graph import ImportGraphCache
from .namespace_writes import ProjectWrites


class BlockSite(NamedTuple):
    """One block of one function of one module, told apart from every other block.

    The guards and per-block analyses read more than the block's own code:
    the function's other statements, where in them the block stands (what
    is bound before and after it, whether it is nested in a loop), the
    scopes enclosing the function, and the module's hazards (``global`` and
    ``nonlocal`` rebinding) and aliases. The module's source
    fixes its tree, and so all of these; the positions pick out the function
    and the block's statements in that tree. Two blocks of the same code in
    other places are other sites, however alike their structure.
    """

    # SHA-256 of the module's source.
    module_digest: str
    # The function's line and column.
    function_position: Tuple[int, int]
    # The first statement's line and column, and the number of statements.
    block_position: Tuple[int, int, int]
    # For an expression candidate (``expression_sites``), where the expression
    # ends and whether its block is the exact truth form; None for statements.
    # An expression can begin where a statement or another expression does.
    expression: Optional[Tuple[int, int, bool]] = None


class GuardKey(NamedTuple):
    """What a block guard's verdict depends on: the guard, block site and chosen mode."""

    guard: Callable[..., bool]
    site: BlockSite
    strict: Optional[bool] = None


class PerBlockKey(NamedTuple):
    """What a per-block analysis depends on: which analysis, and where the block stands."""

    analysis: str
    site: BlockSite


class UnifyKey(NamedTuple):
    """What unifying two blocks depends on: their structure, and what their callees denote.

    Two blocks of one structure are unified alike unless a callee of one is a
    typing form where the other's is not, as ``cast`` from typing is and
    sqlglot's ``exp.cast`` is not.
    """

    block1_id: str
    block2_id: str
    forms1: TypingForms
    forms2: TypingForms
    thread_literal_pools: bool = False


class TemplateKey(NamedTuple):
    """Everything a helper template carries that a clustered call site depends on."""

    block_id: str
    deferred_free_vars: FrozenSet[str]
    free_vars: FrozenSet[str]
    enclosing_names: FrozenSet[str]
    is_value_producing: bool
    globals_to_declare: Tuple[str, ...]
    nonlocals_to_declare: Tuple[str, ...]
    helper_name: str
    helper_dump: str
    param_order: Tuple[Tuple[str, int], ...]
    preamble_length: int
    available_names: FrozenSet[str]
    return_variables: Tuple[str, ...]
    module_names: FrozenSet[str]
    bound_in_block: FrozenSet[str]
    declared: Tuple[FrozenSet[str], FrozenSet[str]]


class ClusterScanKey(NamedTuple):
    """What the scan of a file for clustered sites depends on.

    The file's content, where the helper will be visible from (the position
    and structure of the function it is inserted into, or None for the
    module), the template, and the size gate.
    """

    template: TemplateKey
    file_path: str
    module_digest: str
    # The helper's enclosing function (line, column, structural id), or None at module level.
    helper_home: Optional[Tuple[int, int, str]]
    min_lines: int


@dataclass(frozen=True)
class HelperNameClaims:
    """The helper-shaped names a project's sources already define, by what they could displace.

    Each is the name as Python stores it, so ``def __extracted_func_0`` in
    ``class A`` is ``_A__extracted_func_0``. ``namespace`` holds what an
    explicit attribute store writes, which could replace a module-level
    helper; ``members`` holds those and every class member, which could
    override or shadow a method helper stored under the same name.
    """

    namespace: FrozenSet[str] = frozenset()
    members: FrozenSet[str] = frozenset()


@dataclass(frozen=True)
class ClusteredSite:
    """A block that can call a template's helper, with the method context of its function.

    The scan's sites are shared by every pair that produces the template;
    the replacement and its call node are never mutated.
    """

    replacement: Replacement
    context: ClusterContext


class EngineState:
    """Attributes and operations shared across the engine's mixins (declarations only)."""

    _source_lines_cache: Dict[str, Tuple[Tuple[int, int, int], Tuple[str, ...]]]
    """Lines of files the apply path read, keyed by path, with the stat they were read at."""

    import_graph: ImportGraphCache
    """What this run has learned about the project's import graph."""

    _helper_name_counters: Dict[str, int]
    """Next helper number per file, so generated names are unique across a run."""
    _project_helper_names: Dict[str, HelperNameClaims]
    """The helper-shaped names each project root's sources already define, by root."""
    _coverage_exclusions: Dict[str, CoverageExclusion]
    """What each project root's coverage.py excludes lines by, read once per engine."""
    _origins_in_run: Dict[Tuple[str, Optional[Tuple[Path, Path]]], Path]
    """Where each file of the run stands in the project, by the file and the
    run's ``_output_origin``: kept for one run, in which it does not change,
    since every call site of every pair asks (``_origin_in_run``)."""
    _project_builtin_mapping_replacements: Mapping[str, bool]
    """Whether each analyzed file's project may replace module builtin mappings.

    A fresh project snapshot is installed before each analysis and worker fork.
    """
    # Identities of the proposals this analysis has finished; a pair whose
    # proposal repeats one is declined before reuse, filtering and annotation.
    _seen_proposals: Set[Hashable]
    _pair_rejection: Optional[RejectReason]
    """The reason the pair being decided was last declined for, or None."""
    _pair_rejection_subject: Optional[str]
    """What that reason names, counted with it (``builtin_may_differ_by_module[len]``)."""
    _pair_rejections: Dict[str, int]
    """How many candidate pairs the latest analysis declined, by reason."""
    _pair_left_alone: PairLocations
    """Where each candidate pair the latest analysis declined stands, in pair order."""
    _census: AnalysisCensus
    """What the latest analysis read: its files, their functions, and the files it skipped."""
    _skips_reported: Set[str]
    """The files this run has said it skipped, so each is said once a run."""
    _duplicate_pairs: int
    """How many of the latest analysis's pairs only repeated an earlier pair's proposal."""
    _proposing_pairs: int
    """How many of the latest analysis's pairs settled with a proposal, repeats included."""
    _pair_tally: PairTally
    """How the latest analysis's candidate pairs ended, apart from the declined ones."""
    _pair_identity: Optional[Hashable]
    """What the pair being decided proposed, once it reached the duplicate check; else None."""
    _trace_at_identity: int
    """How many of its trace lines the pair being decided had written when it got there."""
    _captured_trace: Optional[List[str]]
    """Rejection-trace lines held back for a verdict settled later, or None to write them."""
    _checker_refusals: int
    """Rendered variants the checker refused since the driver last started a proposal."""

    incremental_global_passes: bool
    """Whether later global passes re-pair only the files rewritten since the last one."""

    _settings: Settings
    """What Towel read from the environment at construction."""

    min_lines: int
    """Minimum source lines a duplicated block must span."""

    parameterize_builtins: bool
    """Whether a builtin that may differ between sites is passed as a parameter instead of declined."""

    def _require_early_reused_helper(self, proposal: RefactoringProposal) -> None:
        """Materialization proves a reused function available before imports."""
        raise NotImplementedError

    complete_scope: bool
    _declared_complete_scope: bool
    _rebinding_sources: Dict[str, Optional[str]]
    _reported_rebindings: set[str]
    _pair_rebindings: set[str]
    excluded_directories: Tuple[str, ...]

    strict: bool
    include_ignored: bool
    """Whether 1.949's guarantees are kept in full: exact object lifetimes, and typed verification that
    gates even unannotated proposals on resolved imports. Relaxed mode, the default, assumes neither is needed."""

    max_candidate_pairs: int
    """Candidate pairs an analysis evaluates before it leaves the largest buckets out."""

    expression_candidates: bool
    """Whether an expression repeated inside differing statements is a candidate too."""

    extractor: HygienicExtractor
    """Renders helpers and call sites."""

    """Memo of the per-candidate clustering pipeline; a hit is the same node, never mutated."""

    _cluster_scan_cache: BoundedCache["ClusterScanKey", Tuple[ClusteredSite, ...]]
    """Memo of the whole scan of a file for a template's clustered sites, before overlap filtering."""

    skip_trivial_helpers: bool
    """Whether a helper that only forwards, renames, or unpacks is declined."""

    cross_module_helpers: bool
    """Whether a helper may be shared across modules, and so an import of one written."""

    annotate_helpers: bool
    """Whether helpers carry the annotations their call sites declare."""

    _unannotated_imports_noted: bool
    """Whether this run has explained its relaxed import-resolution policy."""

    _change_log: List[AppliedChange]
    """Every call site rewritten so far in the current run."""

    snippet_formatter: Optional[Callable[[str], str]]
    """Formats each inserted snippet, or None to insert the rendering as is."""

    snippet_formatter_for_file: Optional[Callable[[str], Optional[Callable[[str], str]]]]
    """Selects a formatter using the original source path of each modified file."""

    file_finisher: Optional[Callable[[str, str], str]]
    """Finishes each modified file (imports sorted), or None."""

    @staticmethod
    def _block_line_span(block: Sequence[ast.stmt]) -> Optional[Tuple[int, int]]:
        """The (start_line, end_line) of a contiguous block; provided by InsertionPoints."""
        raise NotImplementedError

    # The project's type checker, when one is installed and wanted.
    type_oracle: Optional[TypeOracle]
    _type_run_oracle: Optional[TypeOracle]
    """Per-run view of the caller's oracle, relocated when the driver copies its input."""
    _type_check_ran: bool
    """Whether this run actually submitted source to its checker."""

    _type_run_baseline: Optional[CheckResult]
    """Original complete-project result; None means the run has not checked its baseline."""
    _type_known: KnownErrors
    """What the project's check reports as it now stands, the original's errors to begin with."""
    _type_checked: Optional[CheckedChange]
    """The change the checker last accepted, until the driver writes it or checks another."""
    _type_names_any: Mapping[str, Tuple[TypeDiagnostic, ...]]
    """The files the original check names what it cannot type in, which no change may touch."""
    _type_unlooked: Mapping[str, Tuple[str, Tuple[Tuple[int, int], ...]]]
    """Per file, the digest of its original text and the regions the checker did not look at."""
    _type_unreadable: FrozenSet[str]
    """The files of the run that could not be read when it began, as ``_where_checked`` names them."""
    _analysis_paths: Tuple[str, ...]
    _project_writes: Dict[Path, ProjectWrites]
    _attribute_stores: Dict[Path, Optional[FrozenSet[str]]]
    """Per project root, the builtin names its files store as an attribute of anything."""
    """Per project root, the writes into module namespaces its files make (relaxed builtins)."""
    """Paths from the latest analysis, used to seed a direct application's initial check."""
    _output_origin: Optional[Tuple[Path, Path]]
    """(input, output) when the driver copied its input. A checker answers in
    the input project's module names, since that is what it checks the copy
    under, so such a name resolves against the input's layout, not the copy's."""
    # The unifier every pair is matched with; its options are fixed at
    # construction.
    unifier: Unifier
    # Every function of the current analysis, keyed by its node, to the file
    # it was parsed from.
    _function_paths: WeakKeyDictionary[FunctionNode, str]
    _extraction_exclusions: WeakKeyDictionary[FunctionNode, Tuple[Tuple[int, int], ...]]
    """Explicit marked definition spans in each function's original module."""
    # Memoization caches keyed by the identity of AST nodes parsed for this
    # engine run; the weak ones vanish with their trees.
    _assignment_cache: WeakKeyDictionary[ast.AST, Dict[int, bool]]
    _used_names_cache: WeakKeyDictionary[ast.AST, FrozenSet[str]]
    _value_producing_cache: WeakKeyDictionary[ast.AST, Dict[int, bool]]
    _signed_block_cache: WeakKeyDictionary[
        FunctionNode, List[Tuple[Tuple[int, int], List[ast.stmt], BlockSignature]]
    ]
    # Each function's expression candidates, as blocks signed like the above,
    # and each such block's exact-truth form once strict mode has asked for it.
    _signed_expression_cache: WeakKeyDictionary[
        FunctionNode, List[Tuple[Tuple[int, int], List[ast.stmt], BlockSignature]]
    ]
    _exact_truth_blocks: WeakKeyDictionary[ast.AST, List[ast.stmt]]
    # The index of the current analysis's functions, keyed by the list it
    # was built from; see ``_function_index``.
    _function_index_cache: Optional[Tuple[Sequence[FunctionArtifact], FunctionIndex]]
    # Bounded caches: guards per (guard, block site), unification results per
    # block-structure pair, and the per-block analyses per block site.
    _block_guard_cache: BoundedCache["GuardKey", bool]
    _unify_cache: BoundedCache[UnifyKey, Optional[StoredSubstitution]]
    # Per-block analyses of several result types; ``_per_block`` narrows each.
    _per_block_cache: BoundedCache[PerBlockKey, object]
    _argument_handoff_memo: ArgumentHandoffMemo
    """Exact immutable ownership certificates and compiler facts, scoped to this engine."""
    # The last few parsed sources of the apply path, which parses each modified
    # file several times per proposal.
    _parse_cache: BoundedCache[Tuple[str, ParserConfiguration], ast.Module]

    def _get_indent(self, line: str) -> str:
        """The indentation of a line; provided by InsertionPoints."""
        raise NotImplementedError

    @classmethod
    def placeable_after(cls, source: str) -> Set[str]:
        """Module-level definitions a helper may follow; provided by InsertionPoints."""
        raise NotImplementedError

    def _allocate_helper_name(
        self,
        file_path: str,
        *,
        prefix: str,
        related_paths: Sequence[str] = (),
    ) -> str:
        """Provided by UnificationRefactorEngine."""
        raise NotImplementedError

    def _find_python_files(self, directory: str, recursive: bool = True) -> List[str]:
        """Provided by UnificationRefactorEngine."""
        raise NotImplementedError

    def analyze_directory(
        self,
        directory: str,
        recursive: bool = True,
        *,
        progress: ProgressMode = DEFAULT_PROGRESS,
        changed_files: Optional[FrozenSet[str]] = None,
    ) -> List[RefactoringProposal]:
        """Provided by UnificationRefactorEngine."""
        raise NotImplementedError

    def analyze_files(
        self,
        file_paths: List[str],
        *,
        progress: ProgressMode = DEFAULT_PROGRESS,
        invalidate_paths: Optional[List[str]] = None,
        changed_files: Optional[FrozenSet[str]] = None,
        program_root: Optional[Path] = None,
    ) -> List[RefactoringProposal]:
        """Provided by UnificationRefactorEngine."""
        raise NotImplementedError

    def invalidate_paths(self, paths: List[str]) -> None:
        """Provided by UnificationRefactorEngine."""
        raise NotImplementedError

    def _origin_of(self, path: str) -> str:
        """Provided by HelperAnnotationWiring."""
        raise NotImplementedError

    def _coverage_exclusion(self, file_path: str) -> CoverageExclusion:
        """What the coverage.py of the project around ``file_path`` excludes lines by.

        Read from the project's own location, since an output directory is
        only a copy of part of it, once per engine and root. A configuration
        coverage.py could not read gives its defaults, and the run says so.

        Every call site of every pair asks, so the project is found once per
        file and run (``_project_root_in_run``).
        """
        root = self._project_root_in_run(file_path)
        key = str(root)
        found = self._coverage_exclusions.get(key)
        if found is None:
            found = self._coverage_exclusions[key] = coverage_exclusion(root)
            if found.problem is not None:
                LOG.warning(
                    "warning: coverage.py could not read its configuration in %s (%s); moved"
                    " code is judged against coverage.py's default exclusions",
                    root,
                    found.problem,
                )
        return found

    def _origin_in_run(self, path: str) -> Path:
        """``_origin_of(path)``, resolved, found once per path for the run.

        Every call site of every pair asks about its file, thousands of times
        for one file where many blocks are alike. The answer depends only on
        the path and the run's stage (``_output_origin``), which make the key,
        and on symbolic links a run does not change; ``_forget_run_lookups``
        ends the memo with the run, and under ``memoization_disabled`` it keeps
        nothing.
        """
        if not memoizing():
            return Path(self._origin_of(path)).resolve()
        key = (path, self._output_origin)
        known = self._origins_in_run.get(key)
        if known is None:
            known = self._origins_in_run[key] = Path(self._origin_of(path)).resolve()
        return known

    def _project_root_in_run(self, path: str) -> Path:
        """The root of the project holding ``path`` where it stands, found once per path for the run.

        The import graph remembers it (``ImportGraphCache.project_root``), which
        cross-module questions ask too.
        """
        return self.import_graph.project_root(self._origin_in_run(path))

    def _project_may_replace_builtin_mapping(self, path: str) -> bool:
        """The precomputed project fact for an analyzed file, without filesystem work."""
        return self._project_builtin_mapping_replacements.get(os.path.abspath(path), False)

    def _forget_run_lookups(self) -> None:
        """Begin or end a run: forget where the files of the last one stood."""
        self._origins_in_run = {}
        self._similar_shapes: BoundedCache[tuple[str, str, float], bool] = BoundedCache(32_768)
        self._over_limit_pairs: set[tuple[str, str, int]] = set()

    def _module_digest(self, func: Optional[FunctionNode]) -> Optional[str]:
        """Provided by UnificationRefactorEngine."""
        raise NotImplementedError

    def _sid(self, nodes: Sequence[ast.AST]) -> str:
        """Provided by UnificationRefactorEngine."""
        raise NotImplementedError

    def _block_site(self, func: FunctionNode, nodes: Sequence[ast.stmt]) -> Optional[BlockSite]:
        """Provided by UnificationRefactorEngine."""
        raise NotImplementedError

    def _debug_reject(
        self,
        reason: RejectReason,
        pair: "CodeBlockPair",
        detail: Optional[str] = None,
        *,
        subject: Optional[str] = None,
    ) -> None:
        """Provided by UnificationRefactorEngine."""
        raise NotImplementedError

    def _debug_decline_site(
        self,
        reason: RejectReason,
        pair: "CodeBlockPair",
        function: FunctionNode,
        nodes: Sequence[ast.stmt],
        detail: object,
    ) -> None:
        """Provided by UnificationRefactorEngine."""
        raise NotImplementedError

    def _judge_pair(
        self,
        pair: "CodeBlockPair",
        all_functions: Sequence[FunctionArtifact],
        class_infos: List[ClassInfo],
    ) -> Optional[RefactoringProposal]:
        """Provided by UnificationRefactorEngine."""
        raise NotImplementedError

    def _pair_verdict(
        self,
        pair: "CodeBlockPair",
        all_functions: Sequence[FunctionArtifact],
        class_infos: List[ClassInfo],
    ) -> PairVerdict:
        """Provided by UnificationRefactorEngine."""
        raise NotImplementedError

    def _settle(self, pair: "CodeBlockPair", verdict: PairVerdict) -> Optional[RefactoringProposal]:
        """Provided by UnificationRefactorEngine."""
        raise NotImplementedError

    def _parse_source(self, source: str) -> ast.Module:
        """Provided by UnificationRefactorEngine."""
        raise NotImplementedError

    def _remember(
        self, paths: Iterable[Optional[str]], cache: MutableMapping[Any, Any], key: Any
    ) -> None:
        """Provided by UnificationRefactorEngine."""
        raise NotImplementedError

    def _function_index(self, all_functions: Sequence[FunctionArtifact]) -> FunctionIndex:
        """Provided by UnificationRefactorEngine."""
        raise NotImplementedError
