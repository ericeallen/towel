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

"""Deciding one candidate pair: from two blocks to a verified proposal, or a reason.

The decision runs as a sequence of stages, each returning a typed result or
None for a rejection that was already traced through ``_debug_reject``:

1. guards on the blocks themselves (frame reads, escaping nested bindings,
   closures crossing the block boundary, moved ``global``/``nonlocal``
   declarations);
2. binding analysis of each block within its function, and the variables
   later code reads that the helper must return;
3. the shape check: both blocks value-producing or neither, complete return
   coverage, structurally similar;
4. unification, and alignment of the returned variables across the blocks;
5. where the helper will be visible from, for hygienic naming;
6. the helper's free variables: the shared names a same-file helper reads
   bare because both sites resolve them at module scope, the module-data
   and rebound-external guards on the rest, lifetimes, declarations, thunks;
7. rendering the helper, inlining leading thunks, and declining impure eager
   parameters and helpers too trivial to share (``_trivial_helper_reason``);
8. the orphan check on what the blocks leave behind;
9. the call sites, each verified by instantiation, plus clustered sites;
10. placement: function, class, or module, and a host that closes no cycle;
11. the proposal: the filter that declines reducing an earlier pass's
    helper to a forwarder, and annotations.
"""

from __future__ import annotations

import ast
import copy
import dataclasses
import os
import sys
import symtable
from dataclasses import dataclass
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import AbstractSet, Dict, List, Optional, Sequence, Set, Tuple, FrozenSet, Iterator

from .resource_guard import ResourceImports, resource_guard

from ..canonical_ast import canonical_dump
from ..analysis_sources import parsing_is_pure
from ..diagnostics import VALIDATION, debugging
from .bounded_cache import BoundedCache, memoizing
from .definite_assignment import definitely_bound_after
from .function_scope import code_names, function_names
from .statement_facts import bindings_of, loaded_names
from .assignment_analyzer import (
    has_reassignments_without_bindings,
    own_scope_bindings,
    scope_declarations,
)
from .block_analysis import (
    owned_binding_crosses_exception_boundary,
    expression_arguments_outlive_a_handler,
    align_return_variables,
    first_assignment_order,
    guarded_resource_crosses_exception_boundary,
    lifetime_bound_names,
    lifetime_order_preserved,
    local_cleanup_order,
)
from .block_comments import (
    CommentConflict,
    call_argument_lines,
    directive_conflict,
    merge_comments,
)
from .builtins import BUILTIN_NAMES, CALL_ARGUMENT_BUILTINS
from .warning_frames import moves_unadjustable_stacklevel
from .semantic_safety import (
    captured_comprehension_changes_enclosing_cell,
    call_site_names,
    builtins_passed,
    builtin_mapping_reads,
    function_scope_names,
    module_resolved_names,
    defer_impure_parameters,
    has_impure_eager_parameters,
    thunk_meets_an_inlined_comprehension,
    thunk_reads_possibly_unbound_local,
)
from .clustering import Clustering
from .reuse import ExistingFunctionReuse
from .annotation_wiring import HelperAnnotationWiring
from .annotations import complete_with_any
from .placement import HelperPlacement, _helper_reads_class_private_names
from .profitability import helper_rejection
from .unsupported_syntax import unsupported_syntax
from .block_analysis import BlockAnalysis
from .engine_state import BlockSite
from .extractor import UnsupportedExtraction, has_complete_return_coverage
from .function_index import FunctionIndex
from .instantiation import instantiation_mismatch
from .retained_bindings import spell_retained_bindings
from . import argument_ownership
from .argument_ownership import argument_handoff_fits
from .narrowing import (
    caller_narrowing_leaves_with_block,
    narrowing_lost_at_call_site,
    parameterized_narrowing_lost,
)
from .models import (
    HelperHome,
    proposal_identity,
    BlockBindingSnapshot,
    ClassInfo,
    ClusterContext,
    CodeBlockPair,
    FunctionArtifact,
    FunctionNode,
    HelperTemplate,
    MethodInfo,
    RefactoringProposal,
    RejectReason,
    Replacement,
)
from .orphan_detector import orphaned_variables
from .parameters import fresh_parameter_name, is_generated_parameter, parameter_names
from .async_helpers import exception_changes_at_coroutine_boundary
from .scope_analyzer import Scope, ScopeAnalyzer
from .semantic_safety import (
    created_object_escapes,
    moves_scope_declaration,
    nested_bindings_escape,
    nested_scopes_cross_block_boundary,
    block_requires_original_frame,
    holds_yield,
    module_binds,
    modules_imported_alike,
    module_names_bound_before_definition,
    frame_read_outside_block,
    needs_class_body,
    unbinds_external_name,
)
from .attribute_writes import attribute_stores
from .namespace_writes import ANY_NAME, scan_project_writes
from ..project_layout import find_project_root
from .import_graph import (
    ImportChange,
    host_has_stub,
    import_change,
    relative_import_levels,
    relative_imports_resolve_alike,
    would_create_import_cycle,
)
from .splicing import BlockColumns
from .expression_sites import (
    as_expression_call,
    comments_at,
    comprehension_locals,
    expression_site,
    is_expression_block,
    replacement_span,
)
from .thunk_inlining import inline_leading_thunks, reorder_eligible_thunk_parameters
from .typing_forms import ModuleText
from .compiler_literals import (
    retained_literal_pool,
    unsafe_byte_literal_moves,
    unstable_literal_pool,
)
from .substitution import LiteralPool, Substitution
from .visitors import FreeNameCollector, body_without_docstring

_IF_PROOF_OWNER: ContextVar[Optional[object]] = ContextVar("pair_if_proof_owner", default=None)


@dataclass(frozen=True)
class _ParsePurity:
    pure: bool
    source_bytes: int


class _SchedulingSources:
    def __init__(self, owner: object, entries: int, source_bytes: int) -> None:
        self.owner = owner
        self.enabled = entries > 0 and source_bytes > 0
        self.source_bytes = source_bytes
        self.answers: BoundedCache[str, _ParsePurity] = BoundedCache(
            entries, weight=lambda answer: answer.source_bytes, weight_limit=source_bytes
        )


_IF_SCHEDULING_SOURCES: ContextVar[Optional[_SchedulingSources]] = ContextVar(
    "pair_if_scheduling_sources", default=None
)


@contextmanager
def deferring_pair_if_proofs(
    owner: object, *, entries: int = 64, source_bytes: int = 8 * 1024 * 1024
) -> Iterator[None]:
    """Schedule proofs later only inside the engine's read-only original-source analysis."""
    if entries < 0 or source_bytes < 0:
        raise ValueError("Scheduling source cache limits must be nonnegative")
    sources = _SchedulingSources(owner, entries, source_bytes)
    token = _IF_PROOF_OWNER.set(owner)
    source_token = _IF_SCHEDULING_SOURCES.set(sources)
    try:
        yield
    finally:
        _IF_SCHEDULING_SOURCES.reset(source_token)
        _IF_PROOF_OWNER.reset(token)
        sources.answers.clear()


def _scheduling_parse_is_pure(owner: object, source: str) -> bool:
    """Share only immutable lexical classification, never source ownership or AST proof."""
    sources = _IF_SCHEDULING_SOURCES.get()
    if (
        sources is None
        or sources.owner is not owner
        or not sources.enabled
        or not memoizing()
        or type(source) is not str
    ):
        return parsing_is_pure(source)
    known = sources.answers.get(source)
    if known is not None:
        return known.pure
    # Match the lexical cache's conservative string/possible UTF-8 storage accounting.
    weight = sys.getsizeof(source) + (0 if source.isascii() else 4 * len(source) + 1)
    answer = parsing_is_pure(source)
    if weight <= sources.source_bytes:
        sources.answers[source] = _ParsePurity(answer, weight)
    return answer


@dataclass(frozen=True)
class _PairSetup:
    """Stage 1: the pair's functions, analyzers, and method contexts, once the block guards pass."""

    ctx: "_PairContext"
    method_info1: MethodInfo
    method_info2: MethodInfo
    # A block uses zero-argument ``super()`` (``needs_class_body``): the helper
    # must be a method of the class holding both blocks, or nothing.
    needs_class_body: bool = False
    defer_nested_binding_proof: bool = False


@dataclass(frozen=True)
class _BindingAnalysis:
    """Stage 2: what each block binds and reads, and the variables it must return."""

    snapshot1: BlockBindingSnapshot
    snapshot2: BlockBindingSnapshot
    return_variables1: Set[str]
    return_variables2: Set[str]


@dataclass(frozen=True)
class _Unified:
    """Stage 4: the substitution and the returned variables in one shared order."""

    substitution: Substitution
    hygienic_renames: List[Dict[str, str]]
    ordered_return_variables: Tuple[List[str], List[str]]


@dataclass(frozen=True)
class _HelperScope:
    """Stage 5: the deepest common enclosing function, if unique, and the names visible there."""

    dce_insert_func: Optional[str]
    dce_node: Optional[FunctionNode]
    enclosing_names: Set[str]


@dataclass(frozen=True)
class _FreeVariables:
    """Stage 6: the helper's parameters-to-be and the declarations it must carry."""

    free_vars: Set[str]
    free_vars1: Set[str]
    free_vars2: Set[str]
    globals_to_declare: Set[str]
    nonlocals_to_declare: Set[str]
    # Per block, the names its call site can resolve; an argument that is a
    # bare name is hoisted only when it is one of these.
    available_names: Tuple[FrozenSet[str], FrozenSet[str]]
    # Shared free names the helper reads as bare references instead of taking
    # as parameters: every read at both sites resolves at module scope (or
    # nowhere), and the helper lives in that module, so the lookup is the same.
    module_names: FrozenSet[str]


@dataclass(frozen=True)
class _RenderedHelper:
    """Stage 7: the helper definition and how its parameters are ordered."""

    func_def: ast.FunctionDef
    param_order: Dict[str, int]
    preamble_length: int


@dataclass(frozen=True)
class _CallSites:
    """Stage 9: the generated calls, and the method context of each clustered one."""

    replacements: List[Replacement]
    cluster_contexts: Dict[int, ClusterContext]


@dataclass(frozen=True)
class _Placement:
    """Stage 10: where the helper goes and which call sites survive."""

    home: HelperHome
    replacements: List[Replacement]


@dataclass(frozen=True)
class _BuiltinSpellings:
    """Stage 6, across modules: builtin spellings the helper reads bare, and those each site passes."""

    read_bare: FrozenSet[str] = frozenset()
    passed: FrozenSet[str] = frozenset()


@dataclass(frozen=True)
class _Placed:
    """Stages 4 to 10: the unified pair, its rendered helper, and where it goes."""

    unified: _Unified
    rendered: _RenderedHelper
    placement: _Placement
    # Names the helper reads bare from its host's namespace that a site in
    # another module resolves in its own (``_host_namespace_reads``): module
    # names, and with ``parameterize_builtins`` every builtin spelling.
    differing_reads: FrozenSet[str] = frozenset()


class _RuntimeAnnotations(ast.NodeTransformer):
    """Hide non-evaluated local annotations from CPython's symbolic read set.

    The symbol table lists their names even though function bodies never
    evaluate them. Keep the annotated assignment itself: a bare annotation
    still establishes a local binding. Class annotations and nested function
    signatures can evaluate, and remain intact.
    """

    def __init__(self) -> None:
        self.in_function = False

    def _scope(self, node: ast.AST, *, function: bool) -> ast.AST:
        outer, self.in_function = self.in_function, function
        try:
            return self.generic_visit(node)
        finally:
            self.in_function = outer

    def visit_FunctionDef(self, node: ast.FunctionDef) -> ast.AST:
        return self._scope(node, function=True)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> ast.AST:
        return self._scope(node, function=True)

    def visit_ClassDef(self, node: ast.ClassDef) -> ast.AST:
        return self._scope(node, function=False)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> ast.AST:
        if self.in_function:
            node.annotation = ast.copy_location(ast.Constant(value=None), node.annotation)
        return self.generic_visit(node)


def _module_namespace_names(
    helper: ast.FunctionDef,
) -> Optional[Tuple[FrozenSet[str], FrozenSet[str]]]:
    """The names the helper looks up in its module's namespace, and those it declares ``global``.

    CPython's own symbol table answers, so a name read inside a lambda or a
    comprehension of the helper that nothing in the helper binds is among
    them, and a parameter or a local is not. None when the helper does not
    compile to a table. Local-variable annotations do not run, although the
    symbol table lists their names; hide those annotations before asking it.
    """
    try:
        runtime = _RuntimeAnnotations().visit(copy.deepcopy(helper))
        table = symtable.symtable(ast.unparse(runtime), "<helper>", "exec")
    except SyntaxError:
        return None
    names: Set[str] = set()
    declared: Set[str] = set()
    pending = list(table.get_children())
    while pending:
        scope = pending.pop()
        for symbol in scope.get_symbols():
            if symbol.is_global():
                names.add(symbol.get_name())
                if symbol.is_declared_global():
                    declared.add(symbol.get_name())
        pending.extend(scope.get_children())
    return frozenset(names), frozenset(declared)


# How a refused host is reported, by what its import would change.
def _dotted_name(path: Path) -> str:
    """The module name a file's package directories give it: ``pkg/contacts.py`` is ``pkg.contacts``."""
    parts = [path.stem] if path.stem != "__init__" else []
    directory = path.parent
    while (directory / "__init__.py").is_file():
        parts.insert(0, directory.name)
        directory = directory.parent
    return ".".join(parts) or path.name


def _import_change_subject(borrower: str, host: str, change: ImportChange) -> str:
    """Which module would import which, and what that import would change, in words."""
    if change is ImportChange.PACKAGE_BINDING and "." in host:
        package, attribute = host.rsplit(".", 1)
        return (
            f"{borrower} does not import {host} at its top, and loading {host} there"
            f" would replace the attribute {attribute} of package {package}"
        )
    return f"{borrower} would import {host}, and {change.value}"


_IMPORT_CHANGE_REASONS = {
    ImportChange.UNKNOWN: RejectReason.IMPORT_TIME_EFFECTS,
    ImportChange.RUNS_CODE: RejectReason.IMPORT_TIME_EFFECTS,
    ImportChange.IMPORT_ORDER: RejectReason.IMPORT_TIME_EFFECTS,
    ImportChange.PACKAGE_BINDING: RejectReason.IMPORT_TIME_EFFECTS,
    ImportChange.NEW_REQUIREMENT: RejectReason.NEW_IMPORT_REQUIREMENT,
    ImportChange.CONDITIONAL_HOST: RejectReason.CONDITIONALLY_IMPORTED_HOST,
    ImportChange.OTHER_DISTRIBUTION: RejectReason.OTHER_DISTRIBUTION,
    ImportChange.NEW_TOP_LEVEL_PACKAGE: RejectReason.NEW_TOP_LEVEL_PACKAGE,
    ImportChange.RUN_BY_PATH: RejectReason.RUN_BY_PATH_IMPORT,
}


def _analyzed_module(analyzer: Optional[ScopeAnalyzer]) -> Optional[ast.Module]:
    """The module ``analyzer`` analyzed, when it analyzed a whole module."""
    tree = analyzer.analyzed_tree if analyzer is not None else None
    return tree if isinstance(tree, ast.Module) else None


def _touches_nonlocal(function: FunctionNode, block: Sequence[ast.stmt]) -> bool:
    """Whether this block, rather than unrelated caller code, uses a nonlocal cell."""
    declared = function_names(function).declared_nonlocal
    if not declared:
        return False
    names = code_names(block)
    return bool(declared & (names.references.keys() | names.bound.keys() | names.declared_nonlocal))


@dataclass(frozen=True)
class _PairContext:
    """Each block's function, scope analyzer and root scope, and where each block stands."""

    func1: FunctionNode
    func2: FunctionNode
    scope_analyzer: ScopeAnalyzer
    scope_analyzer2: ScopeAnalyzer
    root_scope: Scope
    # Each block's site, computed once: every guard and per-block analysis of
    # the pair is memoized under it. None when the function was not recorded.
    site1: Optional[BlockSite]
    site2: Optional[BlockSite]


def _is_forwarding_lambda(node: ast.AST) -> bool:
    """Whether ``node`` is the extractor's ``lambda *args, **kwargs: callee(*args, **kwargs)``."""
    return (
        isinstance(node, ast.Lambda)
        and node.args.vararg is not None
        and node.args.kwarg is not None
        and isinstance(node.body, ast.Call)
    )


def _call_site_reads(call: ast.stmt) -> Set[str]:
    """The names the call statement reads at the site; a forwarding lambda's own parameters are not among them."""
    collector = FreeNameCollector()
    collector.visit(call)
    return collector.used


def _read_before_own_binding(
    function: FunctionNode,
    block: Sequence[ast.stmt],
    free_variables: AbstractSet[str],
    available: AbstractSet[str],
) -> Set[str]:
    """The locals the block reads before it binds them, where the call site may not have them.

    A name the block binds is a local of its function throughout, so a read
    of it before the block's own binding (``scale = scale(n)``) finds the
    function's binding, or raises ``UnboundLocalError`` where there is none.
    Such a read enters the helper as a free variable, and the call site's
    argument reads the name where the block stood. Unless the name is bound
    there on every path (``available``), that read is not the block's: with
    the block gone the name may no longer be local to the caller at all, so
    the argument finds a module name or a builtin and succeeds, or raises
    ``NameError``, where the block raised ``UnboundLocalError``. A name the
    function declares ``global`` or ``nonlocal`` is not its local and reads
    the same from anywhere.
    """
    bound_in_block = {binding.name for binding in own_scope_bindings(block)}
    return (set(free_variables) & bound_in_block) - scope_declarations(function) - set(available)


def _thunk_uncertain_free_variables(
    substitution: Substitution,
    free_variables: Set[str],
    blocks: Sequence[Tuple[FunctionNode, Sequence[ast.stmt]]],
    renames: Sequence[Dict[str, str]],
    available: Sequence[AbstractSet[str]],
    deferred_names: Sequence[AbstractSet[str]],
) -> Set[str]:
    """Pass free variables that the call site may not resolve as thunks.

    A free variable read only on some path inside the block must be read
    where the block read it unless the call site resolves it on every path
    (``available``, see ``available_argument_names``): a local bound only on
    some path before the block, a module name the module binds later or
    nowhere, or a cell of an enclosing function not yet filled would raise
    at the eager call where the block raised only on the path that read it.
    The thunk keeps the timing. Module lookups are also deferred even when
    currently bound: ordinary callees can rebind or delete them between reads.
    """
    template_renames = renames[0] if renames else {}
    canonical_to_block = [
        {
            canonical: name
            for name, canonical in (renames[index] if index < len(renames) else {}).items()
        }
        for index in range(len(blocks))
    ]

    def spelling(index: int, template_name: str) -> str:
        canonical = template_renames.get(template_name, template_name)
        return canonical_to_block[index].get(canonical, canonical)

    def uncertain(index: int, spelled: str) -> bool:
        return spelled in deferred_names[index] or spelled not in available[index]

    # A parameter whose argument is a bare local name is read eagerly too.
    deferred = set(substitution.function_params) | set(substitution.params_used_as_callee)
    for parameter, expressions in substitution.param_expressions.items():
        if parameter in deferred:
            continue
        if any(
            isinstance(expression, ast.Name) and uncertain(index, expression.id)
            for index, expression in expressions
            if index < len(blocks)
        ):
            substitution.function_params[parameter] = []

    remaining = set(free_variables)
    for name in sorted(free_variables):
        if not any(uncertain(index, spelling(index, name)) for index in range(len(blocks))):
            continue
        parameter = _fresh_parameter_name(substitution, blocks)
        for index in range(len(blocks)):
            substitution.add_mapping(
                index, ast.Name(id=spelling(index, name), ctx=ast.Load()), parameter
            )
        substitution.function_params[parameter] = []
        remaining.discard(name)
    return remaining


def _fresh_parameter_name(
    substitution: Substitution, blocks: Sequence[Tuple[FunctionNode, Sequence[ast.stmt]]]
) -> str:
    taken = set(substitution.param_expressions) | {
        node.id
        for _, block in blocks
        for statement in block
        for node in ast.walk(statement)
        if isinstance(node, ast.Name)
    }
    name, _ = fresh_parameter_name(taken)
    return name


def _exception_changes_in_an_async_helper(
    analyzer: ScopeAnalyzer, function: FunctionNode, nodes: Sequence[ast.stmt]
) -> bool:
    """``exception_changes_at_coroutine_boundary`` for a block of ``analyzer``'s module."""
    return exception_changes_at_coroutine_boundary(analyzer.analyzed_tree, function, nodes)


class PairEvaluation(
    Clustering, HelperPlacement, BlockAnalysis, ExistingFunctionReuse, HelperAnnotationWiring
):
    """From a candidate pair to a verified proposal; see the module docstring."""

    def _reject_comments(self, pair: CodeBlockPair, conflict: CommentConflict) -> None:
        """Decline ``pair`` because its sites' comments cannot all move into one helper."""
        self._debug_reject(RejectReason(conflict.kind.value), pair, detail=conflict.detail)

    def _reject(
        self,
        pair: CodeBlockPair,
        reason: RejectReason,
        detail: Optional[str] = None,
        trace: Optional[str] = None,
    ) -> None:
        """Decline ``pair``: note ``trace`` in the validation log and ``reason`` in the rejection log."""
        if trace is not None and debugging(VALIDATION):
            VALIDATION.debug(trace)
        self._debug_reject(reason, pair, detail)
        return None

    def _try_refactor_pair_multi_file(
        self,
        pair: CodeBlockPair,
        all_functions: Sequence[FunctionArtifact],
        class_infos: List[ClassInfo],
    ) -> Optional[RefactoringProposal]:
        """The proposal for ``pair``, or None with the reason traced (cross-file aware)."""
        functions = self._function_index(all_functions)
        setup = self._guard_pair(pair, functions)
        if setup is None:
            return None
        ctx = setup.ctx
        debug_enabled = debugging(VALIDATION)
        if debug_enabled:
            VALIDATION.debug("\n=== Finding Functions ===")
            VALIDATION.debug(f"Looking for: {pair.function1_name} and {pair.function2_name}")

        analysis = self._analyze_bindings(pair, ctx)
        if analysis is None:
            return None
        value_producing = self._check_shape(pair, analysis)
        if value_producing is None:
            return None
        placed = self._unify_and_place(
            pair, setup, analysis, value_producing, functions, class_infos
        )
        if placed is not None and placed.differing_reads:
            # The helper would read a name bare in its host's namespace that a
            # site in another module read in its own: a module name, or a
            # builtin spelling, which ``parameterize_builtins`` passes lazily.
            # Decide the pair again with those names parameters. Unification
            # runs again because the later stages rewrite the substitution in
            # place.
            placed = self._unify_and_place(
                pair,
                setup,
                analysis,
                value_producing,
                functions,
                class_infos,
                forced_parameters=placed.differing_reads,
            )
            if placed is not None and placed.differing_reads:
                self._debug_reject(
                    RejectReason.BARE_NAME_DIFFERS_BY_MODULE,
                    pair,
                    detail=str(sorted(placed.differing_reads)),
                )
                return None
        if placed is None:
            return None
        return self._finish_proposal(
            pair, placed.unified, placed.rendered, placed.placement, functions
        )

    def _unify_and_place(
        self,
        pair: CodeBlockPair,
        setup: _PairSetup,
        analysis: _BindingAnalysis,
        value_producing: bool,
        functions: FunctionIndex,
        class_infos: List[ClassInfo],
        *,
        forced_parameters: FrozenSet[str] = frozenset(),
    ) -> Optional[_Placed]:
        """Stages 4 to 10; every name in ``forced_parameters`` the template reads is a parameter."""
        ctx = setup.ctx
        unified = (
            self._unify_pair(pair, analysis, ctx, defer_nested_binding_proof=True)
            if setup.defer_nested_binding_proof
            else self._unify_pair(pair, analysis, ctx)
        )
        if unified is None:
            return None
        scope = self._helper_scope(pair, ctx, functions)
        free = self._free_variables(
            pair,
            ctx,
            analysis,
            unified,
            forced_parameters=forced_parameters,
            in_class_body=setup.needs_class_body,
        )
        if free is None:
            return None
        rendered = self._render_helper(pair, ctx, unified, scope, free, value_producing)
        if rendered is None:
            return None
        if self._leaves_orphans(pair, unified):
            return None
        sites = self._call_sites(
            pair, setup, analysis, unified, scope, free, rendered, value_producing, functions
        )
        if sites is None:
            return None
        placement = self._place_helper(
            pair,
            setup,
            scope,
            sites,
            rendered.func_def,
            functions,
            class_infos,
            literal_pool=unified.substitution.literal_pool,
        )
        if placement is None:
            return None
        reads = self._host_namespace_reads(placement, rendered.func_def)
        if reads is None:
            self._debug_reject(RejectReason.BARE_NAME_DIFFERS_BY_MODULE, pair)
            return None
        differing, builtin_reads = reads
        if differing and not self.strict:
            # Relaxed mode: a module every participating module imports alike
            # is the same object in each, and the host holds the import.
            # Each site's module has run that import before defining the
            # site's function (``_bound_before_both_sites``).
            differing = differing - (
                self._modules_imported_alike(placement, functions)
                & self._bound_before_both_sites(ctx)
            )
        if builtin_reads and not self.strict and not self.parameterize_builtins:
            # Relaxed mode: a builtin means the same in every module unless a
            # participating module binds the name (docs/design/DECISIONS.md,
            # "Relaxed mode reads a builtin bare across modules"). Asked to
            # pass builtins, it passes every one, as strict mode does.
            builtin_reads = self._bound_by_a_participant(placement, functions, builtin_reads)
        if builtin_reads and not self.parameterize_builtins:
            self._debug_reject(
                RejectReason.BUILTIN_MAY_DIFFER_BY_MODULE,
                pair,
                detail=f"caller module lookup required for {sorted(builtin_reads)}",
            )
            return None
        # Any ordinary callee, including external code, can bind a module's
        # builtin spelling. Preserve each lookup at its caller; absence of a
        # write in the project's source cannot establish equal namespaces.
        return _Placed(unified, rendered, placement, differing | builtin_reads)

    @staticmethod
    def _participating_modules(
        placement: _Placement, functions: FunctionIndex
    ) -> Optional[List[ast.Module]]:
        """The module of the helper's host and of every site, or None when one is not at hand."""
        host = placement.home.file_path
        paths = sorted(
            {host} | {replacement.file_path or host for replacement in placement.replacements}
        )
        modules = []
        for path in paths:
            artifacts = functions.in_file(path)
            tree = artifacts[0].scope_analyzer.analyzed_tree if artifacts else None
            if not isinstance(tree, ast.Module):
                return None
            modules.append(tree)
        return modules

    def _bound_by_a_participant(
        self, placement: _Placement, functions: FunctionIndex, names: FrozenSet[str]
    ) -> FrozenSet[str]:
        """Those of ``names`` some participating module binds; all of them when one is unknown."""
        modules = self._participating_modules(placement, functions)
        if modules is None:
            return names
        bound = frozenset().union(*(module_binds(module, names) for module in modules))
        return bound | self._written_into_a_participant(placement, names)

    def _written_into_a_participant(
        self, placement: _Placement, names: FrozenSet[str]
    ) -> FrozenSet[str]:
        """Those of ``names`` the project's own files visibly write into a participating module.

        ``pkg.exports.len = fake`` in a test, or ``mock.patch("pkg.exports.len")``
        (``scan_project_writes``), and a store to an attribute of that name on
        any receiver (``attribute_stores``), over the files of the host's
        project (``find_project_root``). When the participating modules do not all
        stand in that project, or it is a whole filesystem or home directory,
        what writes them is not known, and every name counts as written.
        """
        host = placement.home.file_path
        paths = {
            os.path.abspath(path)
            for path in {host} | {r.file_path or host for r in placement.replacements}
        }
        root = find_project_root(Path(host))
        # Without a packaging marker that is the host's directory: climb out
        # of its packages to the directory they are imported from, where
        # the project's tests stand beside them.
        while (root / "__init__.py").is_file() and root.parent != root:
            root = root.parent
        if (
            root == Path(root.anchor)
            or root == Path.home()
            or not all(Path(path).resolve().is_relative_to(root) for path in paths)
        ):
            return names
        writes = self._project_writes.get(root)
        if writes is None:
            writes = self._project_writes.setdefault(root, scan_project_writes(root))
        # Any receiver may be the module: ``install(exports)`` setting
        # ``module.len`` is a write into it no module resolution can see.
        if root not in self._attribute_stores:
            self._attribute_stores[root] = attribute_stores(root, BUILTIN_NAMES)
        stored = self._attribute_stores[root]
        if stored is None:
            return names
        found: Set[str] = set(stored & names)
        for path in paths:
            for write in writes.into(Path(path).resolve()):
                if write.name == ANY_NAME:
                    return names
                if write.name in names:
                    found.add(write.name)
        return frozenset(found)

    @classmethod
    def _modules_imported_alike(
        cls, placement: _Placement, functions: FunctionIndex
    ) -> FrozenSet[str]:
        """The names every participating module binds by one and the same ``import``."""
        modules = cls._participating_modules(placement, functions)
        return frozenset() if modules is None else modules_imported_alike(modules)

    @staticmethod
    def _host_namespace_reads(
        placement: _Placement, helper: ast.FunctionDef
    ) -> Optional[Tuple[FrozenSet[str], FrozenSet[str]]]:
        """What the helper reads bare from its host's namespace that a site in another module did not.

        A bare read in the helper looks in its host module's namespace, then
        the builtins; the block it replaced looked in its own module's. From
        a site in another module a module name, or a dunder every module
        defines for itself, is another lookup, and these come first: the pair
        is decided again with them as parameters. The builtins come second.
        By default a helper takes no builtin parameter, so these pairs decline.
        With the opt-in every builtin lookup stays at its caller via a thunk.
        ``__debug__``, which the compiler
        replaces by a constant, is neither. Both are empty when every site is
        in the host: pair and cluster admission already guard definition-time
        ``__builtins__`` replacement. None when the helper's names cannot be listed, or when
        one it reads is declared ``global`` and so cannot be a parameter.
        """
        host = placement.home.file_path
        paths = {host} | {replacement.file_path or host for replacement in placement.replacements}
        if len({os.path.abspath(path) for path in paths}) == 1:
            return frozenset(), frozenset()
        found = _module_namespace_names(helper)
        if found is None:
            return None
        names, declared = found
        if names & declared:
            return None
        builtin_reads = (names & BUILTIN_NAMES) - {"__debug__"}
        return names - BUILTIN_NAMES, builtin_reads

    # -- 1 ---------------------------------------------------------------------

    def _guard_pair(self, pair: CodeBlockPair, functions: FunctionIndex) -> Optional[_PairSetup]:
        """Reject a pair whose blocks cannot move at all; otherwise resolve their context."""
        for nodes in (pair.block1_nodes, pair.block2_nodes):
            unsupported = unsupported_syntax(nodes)
            if unsupported is not None:
                self._debug_reject(RejectReason.UNSUPPORTED_SYNTAX, pair, detail=unsupported)
                return None
        expressions = (expression_site(pair.block1_nodes), expression_site(pair.block2_nodes))
        if (
            expressions[0] is not None
            and expressions[1] is not None
            and expressions[0].exact_truth != expressions[1].exact_truth
        ):
            # Strict mode: one place only tests the value, where the compiler
            # tests each operand once, and the other uses it. A helper that
            # returns the value has the first place test an operand twice;
            # one that returns True or False changes what the second gets.
            self._debug_reject(RejectReason.TRUTH_TEST_REPEATED, pair)
            return None
        ctx = self._resolve_pair_context(pair, functions)
        blocks = (
            (
                pair.block1_nodes,
                ctx.func1,
                ctx.scope_analyzer,
                ctx.site1,
                pair.source1,
                pair.file_path,
            ),
            (
                pair.block2_nodes,
                ctx.func2,
                ctx.scope_analyzer2,
                ctx.site2,
                pair.source2,
                pair.file_path2 or pair.file_path,
            ),
        )
        for nodes, function, analyzer, site, source, file_path in blocks:
            if not self.strict:
                resources = resource_guard(
                    nodes, analyzer.analyzed_tree, ResourceImports(file_path, self.import_graph)
                )
                if resources.refusal is not None:
                    self._debug_reject(
                        RejectReason.RESOURCE_LIFETIME_UNPROVEN, pair, detail=resources.refusal
                    )
                    return None
            mapping_reads = builtin_mapping_reads(
                function,
                nodes,
                analyzer,
                source,
                project_may_replace=self._project_may_replace_builtin_mapping(file_path),
            )
            if mapping_reads:
                self._debug_reject(
                    RejectReason.BUILTIN_MAPPING_REPLACED,
                    pair,
                    detail=f"__builtins__ replacement changes captured lookups: {sorted(mapping_reads)}",
                )
                return None
            if self._block_rejected(
                captured_comprehension_changes_enclosing_cell, nodes, function, analyzer, site=site
            ):
                self._debug_reject(RejectReason.CLOSURE_CROSSES_BLOCK_BOUNDARY, pair)
                return None
            if unstable_literal_pool(nodes) or unsafe_byte_literal_moves(
                nodes, _analyzed_module(analyzer)
            ):
                self._debug_reject(RejectReason.LITERAL_POOL_BOUNDARY, pair)
                return None
            if (
                self._block_rejected(
                    owned_binding_crosses_exception_boundary, nodes, function, site=site
                )
                or self._block_rejected(
                    expression_arguments_outlive_a_handler, nodes, function, analyzer, site=site
                )
                if self.strict
                else guarded_resource_crosses_exception_boundary(
                    analyzer, function, nodes, resources.names
                )
            ):
                self._debug_reject(RejectReason.OWNED_BINDING_EXCEPTION_BOUNDARY, pair)
                return None
            if self._block_rejected(
                block_requires_original_frame,
                nodes,
                function,
                analyzer,
                site=site,
            ):
                self._debug_reject(
                    (
                        RejectReason.GENERATOR_BLOCK
                        if holds_yield(nodes)
                        else RejectReason.FRAME_SENSITIVE_BLOCK
                    ),
                    pair,
                )
                return None
            if self._block_rejected(
                _exception_changes_in_an_async_helper, nodes, function, analyzer, site=site
            ):
                self._debug_reject(RejectReason.COROUTINE_EXCEPTION_BOUNDARY, pair)
                return None
            if self._block_rejected(
                frame_read_outside_block,
                nodes,
                function,
                analyzer,
                site=site,
            ):
                self._debug_reject(RejectReason.FRAME_READ_IN_FUNCTION, pair)
                return None
            if self._block_rejected(
                moves_unadjustable_stacklevel, nodes, function, analyzer, site=site
            ):
                self._debug_reject(RejectReason.UNADJUSTABLE_STACKLEVEL, pair)
                return None
            if self._block_rejected(
                created_object_escapes,
                nodes,
                function,
                analyzer,
                site=site,
                strict=self.strict,
            ):
                self._debug_reject(RejectReason.CREATED_OBJECT_ESCAPES, pair)
                return None

        if debugging(VALIDATION):
            VALIDATION.debug("\n=== _try_refactor_pair_multi_file called ===")
            VALIDATION.debug(f"Functions: {pair.function1_name} and {pair.function2_name}")
            VALIDATION.debug(f"Block1 range: {pair.block1_range}")
            VALIDATION.debug(f"Block2 range: {pair.block2_range}")

        func1, func2 = ctx.func1, ctx.func2
        scope_analyzer, scope_analyzer2 = ctx.scope_analyzer, ctx.scope_analyzer2

        # A function nested inside a method shares the class for name mangling
        # but has no receiver; only a function defined directly in the class
        # body dispatches as a method.
        method_info1 = self._get_method_context(
            func1,
            self._method_class(func1, pair.class1_name, scope_analyzer),
            _analyzed_module(scope_analyzer),
        )
        method_info2 = self._get_method_context(
            func2,
            self._method_class(func2, pair.class2_name, scope_analyzer2),
            _analyzed_module(scope_analyzer2),
        )

        for guard, reason in (
            (caller_narrowing_leaves_with_block, RejectReason.NARROWING_LOST_AT_CALL_SITE),
            (nested_scopes_cross_block_boundary, RejectReason.CLOSURE_CROSSES_BLOCK_BOUNDARY),
            (moves_scope_declaration, RejectReason.MOVES_SCOPE_DECLARATION),
        ):
            if (self._block_rejected(guard, pair.block1_nodes, func1, site=ctx.site1)) or (
                self._block_rejected(guard, pair.block2_nodes, func2, site=ctx.site2)
            ):
                self._debug_reject(reason, pair)
                return None
        defer_binding_proof = self._can_defer_nested_binding_proof(pair, ctx, functions)
        if not defer_binding_proof and self._nested_pair_binding_rejected(pair, ctx):
            return None
        return _PairSetup(
            ctx=ctx,
            method_info1=method_info1,
            method_info2=method_info2,
            needs_class_body=needs_class_body(pair.block1_nodes)
            or needs_class_body(pair.block2_nodes),
            defer_nested_binding_proof=defer_binding_proof,
        )

    def _can_defer_nested_binding_proof(
        self, pair: CodeBlockPair, ctx: "_PairContext", functions: FunctionIndex
    ) -> bool:
        """Scheduling only: source ownership never replaces a fresh admission certificate."""
        if _IF_PROOF_OWNER.get() is not self:
            return False
        for function, source, analyzer, site, path in (
            (ctx.func1, pair.source1, ctx.scope_analyzer, ctx.site1, pair.file_path),
            (ctx.func2, pair.source2, ctx.scope_analyzer2, ctx.site2, pair.file_path2),
        ):
            if site is None or not _scheduling_parse_is_pure(self, source):
                return False
            name = getattr(function, "name", None)
            if not isinstance(name, str) or not any(
                artifact.node is function
                and artifact.scope_analyzer is analyzer
                and artifact.source is source
                and bool(artifact.source_digest)
                and artifact.source_digest == site.module_digest
                for artifact in functions.named(path, name)
            ):
                return False
        return True

    def _nested_pair_binding_rejected(self, pair: CodeBlockPair, ctx: "_PairContext") -> bool:
        for function, nodes, source, analyzer, site in (
            (ctx.func1, pair.block1_nodes, pair.source1, ctx.scope_analyzer, ctx.site1),
            (ctx.func2, pair.block2_nodes, pair.source2, ctx.scope_analyzer2, ctx.site2),
        ):
            if self._nested_bindings_rejected(
                function, nodes, source, analyzer, site=site, allow_if_transfer=True
            ):
                self._debug_reject(RejectReason.NESTED_BINDING_ESCAPES, pair)
                return True
        return False

    # -- 2 ---------------------------------------------------------------------

    def _analyze_bindings(
        self, pair: CodeBlockPair, ctx: "_PairContext"
    ) -> Optional[_BindingAnalysis]:
        """Each block's bindings within its function, and the variables it must return.

        A block that reassigns a name it did not bind (``result = result + 10``
        with ``result`` bound outside) cannot move; nor can one that unbinds a
        name bound before it.
        """
        first = self._block_bindings(pair, ctx, 0)
        if first is None:
            return None
        second = self._block_bindings(pair, ctx, 1)
        if second is None:
            return None
        if self._per_block(
            "unbinds",
            lambda: unbinds_external_name(
                ctx.func1, pair.block1_nodes, first[0].bound_before_block
            ),
            site=ctx.site1,
        ) or self._per_block(
            "unbinds",
            lambda: unbinds_external_name(
                ctx.func2, pair.block2_nodes, second[0].bound_before_block
            ),
            site=ctx.site2,
        ):
            self._debug_reject(RejectReason.UNBINDS_EXTERNAL_NAME, pair)
            return None
        return _BindingAnalysis(first[0], second[0], first[1], second[1])

    def _block_bindings(
        self, pair: CodeBlockPair, ctx: "_PairContext", block_idx: int
    ) -> Optional[Tuple[BlockBindingSnapshot, Set[str]]]:
        """Block ``block_idx``'s binding snapshot and the variables it must return; None if it reassigns unsafely."""
        if block_idx == 0:
            func, nodes, block_range = ctx.func1, pair.block1_nodes, pair.block1_range
            site, analyzer = ctx.site1, ctx.scope_analyzer
            name, reason = pair.function1_name, RejectReason.UNSAFE_REASSIGNMENT_BLOCK1
        else:
            func, nodes, block_range = ctx.func2, pair.block2_nodes, pair.block2_range
            site, analyzer = ctx.site2, ctx.scope_analyzer2
            name, reason = pair.function2_name, RejectReason.UNSAFE_REASSIGNMENT_BLOCK2
        reassignments = self._get_assignment_reuse(func)
        # An expression candidate assigns nothing in its function.
        has_unsafe, problematic_vars = (
            (False, set())
            if is_expression_block(nodes)
            else self._per_block(
                "reassignments",
                lambda: has_reassignments_without_bindings(func, nodes, reassignments),
                site=site,
            )
        )
        if has_unsafe:
            self._debug_reject(reason, pair, str(problematic_vars))
            return None
        snapshot = self._build_block_binding_snapshot(
            func, nodes, block_range, reassignments, site=site
        )
        debug_label = f"Block{block_idx + 1} Validation Debug"
        debug_enabled = debugging(VALIDATION)
        if debug_enabled:
            VALIDATION.debug(f"\n=== {debug_label} ===")
            VALIDATION.debug(f"Function: {name}")
            VALIDATION.debug(f"Block lines: {block_range}")
            VALIDATION.debug(f"Bound in block: {snapshot.bound_in_block}")
            VALIDATION.debug(f"Bound before block: {snapshot.bound_before_block}")
            VALIDATION.debug(f"Newly bound in block: {snapshot.initially_bound}")
        return_variables = self._find_return_variables(
            func,
            block_range,
            snapshot.initially_bound,
            nodes,
            module=analyzer.analyzed_tree,
            resource_imports=ResourceImports(
                pair.file_path if block_idx == 0 else pair.file_path2 or pair.file_path,
                self.import_graph,
            ),
            debug_label=debug_label if debug_enabled else None,
        )
        return snapshot, return_variables

    # -- 3 ---------------------------------------------------------------------

    def _return_order(
        self, pair: CodeBlockPair, ctx: "_PairContext", analysis: _BindingAnalysis
    ) -> Sequence[str]:
        """The template block's preferred order for the names its helper returns.

        Strict mode follows the original frame's release order where two
        returned names may own objects, and otherwise leaves the alphabet to
        decide. Relaxed mode returns names in the order the block first
        assigns them.
        """
        if not self.strict:
            return first_assignment_order(pair.block1_nodes)
        if len(lifetime_bound_names(pair.block1_nodes, analysis.return_variables1)) > 1:
            return local_cleanup_order(ctx.func1, ctx.scope_analyzer)
        return ()

    def _check_shape(self, pair: CodeBlockPair, analysis: _BindingAnalysis) -> Optional[bool]:
        """Whether the blocks produce a value, or None when their shapes disagree.

        Blocks with returned variables count as value-producing, since the
        helper will return them. A naturally value-producing block must
        return on every path, so no partial control flow is extracted. When
        the first block's value is its ``return`` and the second's the
        variables its caller reads after it, one call cannot be both
        ``return helper()`` and ``x = helper()``: ``return_versus_variables``.
        """
        debug_enabled = debugging(VALIDATION)
        value_prod1 = self._is_value_producing(pair.block1_nodes) or bool(
            analysis.return_variables1
        )
        value_prod2 = self._is_value_producing(pair.block2_nodes) or bool(
            analysis.return_variables2
        )
        if debug_enabled:
            VALIDATION.debug(f"  Value-producing check: block1={value_prod1}, block2={value_prod2}")
            if analysis.return_variables1:
                VALIDATION.debug(f"  Block1 has return_variables: {analysis.return_variables1}")
            if analysis.return_variables2:
                VALIDATION.debug(f"  Block2 has return_variables: {analysis.return_variables2}")
        if value_prod1 != value_prod2:
            self._reject(
                pair,
                RejectReason.VALUE_PRODUCING_MISMATCH,
                trace="  REJECTED: Value-producing mismatch",
            )
            return None
        if value_prod1 and not analysis.return_variables1:
            if not has_complete_return_coverage(pair.block1_nodes):
                self._reject(
                    pair,
                    RejectReason.INCOMPLETE_RETURN_COVERAGE_BLOCK1,
                    trace="  REJECTED: Block1 missing complete return coverage",
                )
                return None
            if not has_complete_return_coverage(pair.block2_nodes):
                if analysis.return_variables2:
                    self._reject(
                        pair,
                        RejectReason.RETURN_VERSUS_VARIABLES,
                        detail=f"block2 binds {sorted(analysis.return_variables2)}",
                        trace="  REJECTED: Block1 returns, block2 binds variables read after it",
                    )
                    return None
                self._reject(
                    pair,
                    RejectReason.INCOMPLETE_RETURN_COVERAGE_BLOCK2,
                    trace="  REJECTED: Block2 missing complete return coverage",
                )
                return None
        if not self._are_structurally_similar(pair.block1_nodes, pair.block2_nodes):
            self._reject(
                pair,
                RejectReason.NOT_STRUCTURALLY_SIMILAR,
                trace="  REJECTED: Not structurally similar",
            )
            return None
        return value_prod1

    # -- 4 ---------------------------------------------------------------------

    def _unify_pair(
        self,
        pair: CodeBlockPair,
        analysis: _BindingAnalysis,
        ctx: _PairContext,
        *,
        defer_nested_binding_proof: bool = False,
    ) -> Optional[_Unified]:
        """Anti-unify the blocks and align the variables each must return."""
        debug_enabled = debugging(VALIDATION)
        blocks = [pair.block1_nodes, pair.block2_nodes]
        hygienic_renames: List[Dict[str, str]] = [{}, {}]
        if debug_enabled:
            VALIDATION.debug("  Attempting unification...")
        substitution = self._unify_memoized(
            blocks,
            hygienic_renames,
            (ModuleText(pair.file_path, pair.source1), ModuleText(pair.file_path2, pair.source2)),
            # Strict mode keeps each common literal in its own module's pool;
            # relaxed mode moves it with the code (docs/design/DECISIONS.md,
            # "Relaxed mode moves equal literals into a shared helper").
            thread_literal_pools=self.strict
            and os.path.abspath(pair.file_path) != os.path.abspath(pair.file_path2),
        )
        if not substitution:
            self._reject(
                pair,
                RejectReason.UNIFICATION_FAILED,
                trace="  REJECTED: Unification failed (no substitution)",
            )
            return None
        if defer_nested_binding_proof and self._nested_pair_binding_rejected(pair, ctx):
            return None
        if debug_enabled:
            VALIDATION.debug("  ✓ Unification successful")
            VALIDATION.debug(f"  Substitution: {substitution}")
        if (
            self.strict
            and not argument_ownership._supported_runtime()
            # Strict mode only: relaxed mode does not promise release order.
            and any(
                len(lifetime_bound_names(nodes, returned)) > 1
                for nodes, returned in (
                    (pair.block1_nodes, analysis.return_variables1),
                    (pair.block2_nodes, analysis.return_variables2),
                )
            )
        ):
            self._debug_reject(RejectReason.LIFETIME_ORDER_UNCERTIFIED, pair)
            return None
        aligned = align_return_variables(
            analysis.return_variables1,
            analysis.return_variables2,
            analysis.snapshot1.bound_in_block,
            analysis.snapshot2.bound_in_block,
            hygienic_renames,
            template_order=self._return_order(pair, ctx, analysis),
        )
        if aligned is None or (
            # Relaxed mode assumes no program observes the order in which a
            # frame releases its locals, so any order of the returned names
            # serves; strict mode keeps each site's own.
            self.strict
            and not all(
                lifetime_order_preserved(nodes, function, analyzer, returned)
                for nodes, function, analyzer, returned in (
                    (pair.block1_nodes, ctx.func1, ctx.scope_analyzer, aligned[0]),
                    (pair.block2_nodes, ctx.func2, ctx.scope_analyzer2, aligned[1]),
                )
            )
        ):
            self._debug_reject(RejectReason.RETURN_VARIABLES_NOT_ALIGNED, pair)
            return None
        for function, nodes, source, analyzer, site, returned in (
            (ctx.func1, pair.block1_nodes, pair.source1, ctx.scope_analyzer, ctx.site1, aligned[0]),
            (
                ctx.func2,
                pair.block2_nodes,
                pair.source2,
                ctx.scope_analyzer2,
                ctx.site2,
                aligned[1],
            ),
        ):
            if (
                nested_bindings_escape(function, nodes)
                and self._if_binding_transfer(
                    function,
                    nodes,
                    source,
                    analyzer,
                    site=site,
                    returned=returned,
                )
                is None
            ):
                self._debug_reject(RejectReason.RETURN_VARIABLES_NOT_ALIGNED, pair)
                return None
        if aligned[0] and (
            self._is_value_producing(pair.block1_nodes)
            or self._is_value_producing(pair.block2_nodes)
        ):
            # A call statement is either `x = helper()` or `return helper()`;
            # a block that both returns early and binds live variables needs both.
            self._debug_reject(RejectReason.MIXED_RETURN_AND_VARIABLES, pair)
            return None
        return _Unified(substitution, hygienic_renames, aligned)

    # -- 5 ---------------------------------------------------------------------

    def _helper_scope(
        self, pair: CodeBlockPair, ctx: "_PairContext", functions: FunctionIndex
    ) -> _HelperScope:
        """The function the helper may go into, and the names it must not shadow there."""
        dce_insert_func: Optional[str] = None
        dce_node: Optional[FunctionNode] = None
        same_file = not pair.is_cross_file
        if same_file:
            dce_insert_func = self._deepest_common_ancestry(
                pair.function1_ancestry, pair.function2_ancestry
            )
            # Ancestry is a list of names, and methods of different classes
            # share names (prompt_toolkit: two ``_all_children``). The helper
            # may go into a function only when exactly one function of that
            # name encloses both blocks' functions.
            if dce_insert_func:
                dce_node = self._enclosing_function_named(
                    dce_insert_func, pair.file_path, functions, (ctx.func1, ctx.func2)
                )
                if dce_node is None:
                    dce_insert_func = None

        enclosing_names = set(ctx.root_scope.bindings.keys())
        if dce_insert_func:
            for artifact in functions.named(pair.file_path2, dce_insert_func)[:1]:
                func_scope = artifact.scope_analyzer.node_scopes.get(artifact.node)
                if func_scope is not None:
                    enclosing_names.update(func_scope.bindings.keys())
        # The same enrichment, keyed on the first file: kept as it always was, so
        # the hygiene set is identical to the original computation.
        target_insert_fn = (
            self._deepest_common_ancestry(pair.function1_ancestry, pair.function2_ancestry)
            if same_file
            else None
        )
        if target_insert_fn:
            for artifact in functions.named(pair.file_path, target_insert_fn)[:1]:
                func_scope = artifact.scope_analyzer.node_scopes.get(artifact.node)
                if func_scope is not None:
                    enclosing_names.update(func_scope.bindings.keys())
        return _HelperScope(dce_insert_func, dce_node, enclosing_names)

    # -- 6 ---------------------------------------------------------------------

    def _free_variables(
        self,
        pair: CodeBlockPair,
        ctx: "_PairContext",
        analysis: _BindingAnalysis,
        unified: _Unified,
        *,
        forced_parameters: FrozenSet[str] = frozenset(),
        in_class_body: bool = False,
    ) -> Optional[_FreeVariables]:
        """The helper's free variables, checked for lifetime, declared, and thunked as needed.

        A name in ``forced_parameters`` that the template reads is a parameter.
        With ``in_class_body`` the helper can only be a method of the class
        holding both blocks, compiled in its body, so it reads ``__class__``
        bare: its own cell is that class, as each site's is, and zero-argument
        ``super()`` in it needs that cell, which a parameter of the name hides.
        """
        debug_enabled = debugging(VALIDATION)
        scope_analyzer, scope_analyzer2 = ctx.scope_analyzer, ctx.scope_analyzer2
        free_vars1 = scope_analyzer.free_variables(pair.block1_nodes) if scope_analyzer else set()
        free_vars2 = scope_analyzer2.free_variables(pair.block2_nodes) if scope_analyzer2 else set()
        # The helper ends with ``return (v, ...)``. A variable bound only on some
        # path through the block, such as inside a branch that raises, is unbound
        # there unless it entered as a parameter; the original block left the
        # caller's binding untouched on that path instead of raising.
        for index, (nodes, entering) in enumerate(
            ((pair.block1_nodes, free_vars1), (pair.block2_nodes, free_vars2))
        ):
            bound_at_exit = definitely_bound_after(nodes)
            if bound_at_exit is None:
                continue
            not_definite = [
                name
                for name in unified.ordered_return_variables[index]
                if name not in entering and name not in bound_at_exit
            ]
            if not_definite:
                self._debug_reject(RejectReason.CONDITIONALLY_BOUND_RETURN, pair, str(not_definite))
                return None
        # A free variable bound after the block would be read before it is defined.
        # A comprehension's variable read by an expression inside it is the
        # comprehension's own, whatever its function binds later by that name.
        late1 = analysis.snapshot1.bound_after_block - comprehension_locals(pair.block1_nodes)
        late2 = analysis.snapshot2.bound_after_block - comprehension_locals(pair.block2_nodes)
        if free_vars1 & late1:
            incomplete_vars = free_vars1 & late1
            if debug_enabled:
                VALIDATION.debug(
                    f"  REJECTED: Block1 uses variables defined AFTER the block: {incomplete_vars}"
                )
                VALIDATION.debug("    These variables would be used before they're defined")
            self._debug_reject(RejectReason.INCOMPLETE_LIFETIME_BLOCK1, pair, str(incomplete_vars))
            return None
        if free_vars2 & late2:
            incomplete_vars = free_vars2 & late2
            if debug_enabled:
                VALIDATION.debug(
                    f"  REJECTED: Block2 uses variables defined AFTER the block: {incomplete_vars}"
                )
            self._debug_reject(RejectReason.INCOMPLETE_LIFETIME_BLOCK2, pair, str(incomplete_vars))
            return None
        # Relaxed mode counts the module's functions, classes and imports
        # among the names a call site resolves (``stable_module_names``).
        available = (
            call_site_names(
                ctx.func1, pair.block1_nodes, ctx.scope_analyzer, stable_modules=not self.strict
            ),
            call_site_names(
                ctx.func2, pair.block2_nodes, ctx.scope_analyzer2, stable_modules=not self.strict
            ),
        )
        for reason, func, nodes, entering, resolvable in (
            (
                RejectReason.INCOMPLETE_LIFETIME_BLOCK1,
                ctx.func1,
                pair.block1_nodes,
                free_vars1,
                available[0],
            ),
            (
                RejectReason.INCOMPLETE_LIFETIME_BLOCK2,
                ctx.func2,
                pair.block2_nodes,
                free_vars2,
                available[1],
            ),
        ):
            # Read before its lifetime begins, as a name bound after the block is.
            read_early = _read_before_own_binding(func, nodes, entering, resolvable)
            if read_early:
                self._debug_reject(reason, pair, str(read_early))
                return None

        substitution = unified.substitution
        aug_assign_vars = self._reserve_augassign_params(pair, substitution)
        spellings = self._builtin_spellings(pair, ctx, free_vars1 | free_vars2)
        if spellings is None:
            return None
        # The forced names are ones the rendered helper read bare from a host
        # that a site in another module does not share; the passed builtins
        # are ones only some sites' functions bind.
        passed = forced_parameters | spellings.passed
        free_vars1, free_vars2 = free_vars1 | passed, free_vars2 | passed
        free_vars = self._working_free_vars(substitution, aug_assign_vars, free_vars1) - (
            spellings.read_bare - passed
        )
        # A parameter cannot also be declared global or nonlocal in the helper,
        # and what the helper declares, it declares for every site.
        declarations = self._global_nonlocal_declarations(pair, (ctx.func1, ctx.func2), free_vars)
        if declarations is None:
            self._debug_reject(RejectReason.SCOPE_DECLARATIONS_DIFFER, pair)
            return None
        globals_to_declare, nonlocals_to_declare, free_vars = declarations
        module_names = self._names_kept_free(pair, ctx, free_vars - forced_parameters)
        free_vars -= module_names
        if in_class_body:
            free_vars -= {"__class__"}
        if self._rejects_module_data_lookup(
            pair, pair.scope_analyzer1, pair.scope_analyzer2, deferred=module_names
        ):
            return None
        # An external name another function may rebind is snapshotted by the
        # call unless the helper reads it bare.
        if any(
            self._rebound_external_names(func, nodes, analyzer, site) - module_names
            for func, nodes, analyzer, site in (
                (ctx.func1, pair.block1_nodes, scope_analyzer, ctx.site1),
                (ctx.func2, pair.block2_nodes, scope_analyzer2, ctx.site2),
            )
        ):
            self._debug_reject(RejectReason.REBOUND_EXTERNAL_BINDING, pair)
            return None
        defer_impure_parameters(
            substitution, pair.block1_nodes, available, callees_by_value=not self.strict
        )
        free_vars = _thunk_uncertain_free_variables(
            substitution,
            free_vars,
            ((ctx.func1, pair.block1_nodes), (ctx.func2, pair.block2_nodes)),
            unified.hygienic_renames,
            available,
            tuple(
                self._rebindable_module_names(
                    module_resolved_names(
                        function, analyzer, set().union(*map(loaded_names, nodes))
                    ),
                    analyzer,
                )
                for function, nodes, analyzer in (
                    (ctx.func1, pair.block1_nodes, scope_analyzer),
                    (ctx.func2, pair.block2_nodes, scope_analyzer2),
                )
            ),
        )
        return _FreeVariables(
            free_vars,
            free_vars1,
            free_vars2,
            globals_to_declare,
            nonlocals_to_declare,
            available,
            module_names,
        )

    def _builtin_spellings(
        self, pair: CodeBlockPair, ctx: "_PairContext", free_names: Set[str]
    ) -> Optional[_BuiltinSpellings]:
        """What becomes of the builtin spellings among a cross-file pair's free names.

        Each module's analysis lists a builtin spelling as free only where
        some scope of that module binds the name, so across modules the two
        blocks can disagree about one both read. A spelling both sites
        resolve at module scope, or nowhere, is a builtin to the helper, read
        bare in a same-module helper; across modules it requires a caller
        lookup thunk under the explicit opt-in. One both sites'
        functions bind, as a local or a cell, stays an ordinary parameter, each
        site passing its own. One that only one site's function binds is what
        a builtin parameter would have to carry: the pair is declined, unless
        ``parameterize_builtins`` permits it, and then every site passes the
        name, its local or the builtin. A same-file pair's analysis lists the
        spelling for both blocks, so it becomes a parameter, and the site that
        would hand over the builtin is decided when its call is generated
        (``builtins_passed``).
        """
        if not pair.is_cross_file:
            return _BuiltinSpellings()
        spellings = frozenset(name for name in free_names if name in BUILTIN_NAMES)
        if not spellings:
            return _BuiltinSpellings()
        sites = (
            (ctx.func1, ctx.scope_analyzer, pair.block1_nodes, pair.function1_name),
            (ctx.func2, ctx.scope_analyzer2, pair.block2_nodes, pair.function2_name),
        )
        read = [spellings & set().union(*map(loaded_names, nodes)) for _, _, nodes, _ in sites]
        at_module = [
            module_resolved_names(function, analyzer, names)
            for (function, analyzer, _, _), names in zip(sites, read)
        ]
        local = [names - module for names, module in zip(read, at_module)]
        mixed = (local[0] & at_module[1]) | (local[1] & at_module[0])
        if mixed and not self.parameterize_builtins:
            name = min(mixed)
            binder, reader = (0, 1) if name in local[0] else (1, 0)
            self._debug_reject(
                RejectReason.BUILTIN_ARGUMENT,
                pair,
                detail=f"{name}: {sites[binder][3]} binds it, {sites[reader][3]} does not",
            )
            return None
        return _BuiltinSpellings(read_bare=spellings - local[0] - local[1], passed=frozenset(mixed))

    def _names_kept_free(
        self, pair: CodeBlockPair, ctx: "_PairContext", free_vars: Set[str]
    ) -> FrozenSet[str]:
        """The shared free names a same-file helper reads as bare references.

        A name every read of which, at both sites, the module binds or nothing
        binds is the same lookup from a helper in that module: the helper's
        home encloses both sites (module level, their common function, or
        their class), so no scope between it and the module binds the name,
        and the helper reads it where the block did, as late and as
        conditionally. Passing it instead would snapshot module data at the
        call. Across files the other module's same-named binding may differ,
        so the name stays a parameter there, except in relaxed mode a module
        both modules bind by one and the same ``import`` (``modules_imported_alike``),
        and each module has executed that import before the statement that
        defines the function holding its block. The helper reads the host's
        binding, which exists whenever it runs; the borrower's original read
        raised ``NameError`` if the borrower called its function before its
        own import ran.
        """
        if not free_vars or (pair.is_cross_file and self.strict):
            return frozenset()
        # A shared free name is spelled the same at both sites: hygienic
        # renaming touches only the names a block binds.
        kept = module_resolved_names(ctx.func1, ctx.scope_analyzer, free_vars)
        kept = module_resolved_names(ctx.func2, ctx.scope_analyzer2, kept)
        if not pair.is_cross_file:
            return kept
        modules = [
            tree
            for tree in (ctx.scope_analyzer.analyzed_tree, ctx.scope_analyzer2.analyzed_tree)
            if isinstance(tree, ast.Module)
        ]
        if len(modules) != 2:
            return frozenset()
        return kept & modules_imported_alike(modules) & self._bound_before_both_sites(ctx)

    @staticmethod
    def _bound_before_both_sites(ctx: "_PairContext") -> FrozenSet[str]:
        """Module names each site's module binds before the statement defining the site's function.

        A module name the helper reads bare from its host must already have
        been bound in the borrower whenever the borrower's own code read it:
        otherwise the original raised ``NameError`` where the helper succeeds.
        Nothing calls a function before its definition runs, so a binding on
        every path before that statement suffices.
        """
        bound: List[FrozenSet[str]] = []
        for function, tree in (
            (ctx.func1, ctx.scope_analyzer.analyzed_tree),
            (ctx.func2, ctx.scope_analyzer2.analyzed_tree),
        ):
            if not isinstance(tree, ast.Module):
                return frozenset()
            bound.append(module_names_bound_before_definition(function, tree))
        return bound[0] & bound[1]

    # -- 7 ---------------------------------------------------------------------

    def _render_helper(
        self,
        pair: CodeBlockPair,
        ctx: "_PairContext",
        unified: _Unified,
        scope: _HelperScope,
        free: _FreeVariables,
        value_producing: bool,
    ) -> Optional[_RenderedHelper]:
        """The helper definition, with leading thunks inlined where nothing can observe it."""
        try:
            func_def, param_order = self.extractor.extract_function(
                template_block=pair.block1_nodes,
                source_parameters=tuple(parameter_names(ctx.func1.args)),
                substitution=unified.substitution,
                free_variables=free.free_vars,
                enclosing_names=scope.enclosing_names | free.module_names,
                is_value_producing=value_producing,
                return_variables=list(unified.ordered_return_variables[0]),
                global_decls=free.globals_to_declare if free.globals_to_declare else None,
                nonlocal_decls=free.nonlocals_to_declare if free.nonlocals_to_declare else None,
                # Use hygienic double-underscore name; engine will prefix underscore for methods.
                function_name="__extracted_func",
                oldest_python=min(
                    self._declared_python_for(path) or (3, 11)
                    for path in (pair.file_path, pair.file_path2)
                ),
            )
        except UnsupportedExtraction as error:
            self._debug_reject(RejectReason.UNSUPPORTED_EXTRACTION, pair, detail=str(error))
            return None
        policy = self._value_policy(
            (
                (ctx.func1, pair.block1_nodes, ctx.scope_analyzer, free.available_names[0]),
                (ctx.func2, pair.block2_nodes, ctx.scope_analyzer2, free.available_names[1]),
            ),
            unified.hygienic_renames,
        )
        param_order = reorder_eligible_thunk_parameters(
            func_def, unified.substitution, param_order, policy
        )
        inline_leading_thunks(func_def, unified.substitution, param_order, policy)
        if has_impure_eager_parameters(unified.substitution, free.available_names):
            self._debug_reject(RejectReason.IMPURE_EAGER_PARAMETER, pair)
            return None
        # A helper that computes nothing, only forwards, or only calls
        # generated helpers shares no logic; decline it here, before the call
        # sites, clustering and placement are worked out for a helper that
        # will be dropped.
        trivial = self._trivial_helper_reason(func_def)
        if trivial is not None:
            self._debug_reject(trivial, pair)
            return None
        preamble_length = int(bool(free.globals_to_declare)) + int(bool(free.nonlocals_to_declare))
        return _RenderedHelper(func_def, param_order, preamble_length)

    # -- 8 ---------------------------------------------------------------------

    def _leaves_orphans(self, pair: CodeBlockPair, unified: _Unified) -> bool:
        """Whether moving the blocks would leave a later read without its binding.

        A name the helper returns is rebound by the generated call on every
        path out of the block, so a later read of it is not orphaned.
        """
        # The functions holding the blocks: two classes may each define a
        # method of the same name, so a lookup by name could find the other.
        if is_expression_block(pair.block1_nodes):
            return False  # an expression candidate binds nothing a later read could miss
        func1, func2 = pair.function1_node, pair.function2_node
        indices1 = self._get_block_indices(func1, pair.block1_nodes)
        indices2 = self._get_block_indices(func2, pair.block2_nodes)
        if not (indices1 and indices2):
            return False
        body1 = body_without_docstring(func1.body)
        body2 = body_without_docstring(func2.body)
        orphans1 = orphaned_variables(body1, indices1)
        orphans2 = orphaned_variables(body2, indices2)
        orphans1 -= set(unified.ordered_return_variables[0])
        orphans2 -= set(unified.ordered_return_variables[1])
        if orphans1 or orphans2:
            self._debug_reject(
                RejectReason.ORPHANED_VARIABLES, pair, detail=str(sorted(orphans1 | orphans2))
            )
            return True
        return False

    # -- 9 ---------------------------------------------------------------------

    def _call_sites(
        self,
        pair: CodeBlockPair,
        setup: _PairSetup,
        analysis: _BindingAnalysis,
        unified: _Unified,
        scope: _HelperScope,
        free: _FreeVariables,
        rendered: _RenderedHelper,
        value_producing: bool,
        functions: FunctionIndex,
    ) -> Optional[_CallSites]:
        """The generated call for each block, verified by instantiation, plus clustered sites."""
        replacements: List[Replacement] = []
        for block_idx in (0, 1):
            replacement = self._call_for_block(
                pair, setup, analysis, unified, free, rendered, value_producing, block_idx
            )
            if replacement is None:
                return None
            replacements.append(replacement)
        # A tool directive moves into the helper only where both blocks carry
        # it alike: the helper has one line where they had two.
        conflict = directive_conflict(
            rendered.func_def.body[rendered.preamble_length :],
            [replacement.comments for replacement in replacements],
        )
        if conflict is not None:
            self._reject_comments(pair, conflict)
            return None
        # Same-file clustering: further identical blocks join this proposal.
        cluster_contexts: Dict[int, ClusterContext] = {}
        if not pair.is_cross_file:
            self._add_clustered_replacements(
                HelperTemplate(
                    pair=pair,
                    source_parameters=tuple(parameter_names(setup.ctx.func1.args)),
                    func_def=rendered.func_def,
                    func_def_dump=canonical_dump(rendered.func_def),
                    param_order=rendered.param_order,
                    preamble_length=rendered.preamble_length,
                    free_vars=free.free_vars,
                    enclosing_names=scope.enclosing_names,
                    is_value_producing=value_producing,
                    globals_to_declare=free.globals_to_declare,
                    nonlocals_to_declare=free.nonlocals_to_declare,
                    # Only the names the template block reads can matter to a
                    # candidate's eager-argument check; the rest would make
                    # the template's key differ per function position.
                    available_names=free.available_names[0]
                    & set().union(*(loaded_names(node) for node in pair.block1_nodes)),
                    return_variables=tuple(unified.ordered_return_variables[0]),
                    bound_in_block=frozenset(analysis.snapshot1.bound_in_block),
                    module_names=free.module_names,
                    declared=(
                        function_names(setup.ctx.func1).declared_global,
                        function_names(setup.ctx.func1).declared_nonlocal,
                    ),
                ),
                scope.dce_node,
                functions,
                replacements,
                cluster_contexts,
            )
        return _CallSites(replacements, cluster_contexts)

    def _call_for_block(
        self,
        pair: CodeBlockPair,
        setup: _PairSetup,
        analysis: _BindingAnalysis,
        unified: _Unified,
        free: _FreeVariables,
        rendered: _RenderedHelper,
        value_producing: bool,
        block_idx: int,
    ) -> Optional[Replacement]:
        """The call that replaces block ``block_idx``, or None when it cannot be generated soundly.

        The call may name only what is bound before the block, the free
        variables, and a few builtins (a leaked placeholder or an invented
        local would be an undefined name at the site), it may hand the helper
        no builtin (``builtins_passed``), and instantiating the helper with it
        must give back the block.
        """
        func_def = rendered.func_def
        if block_idx == 0:
            block_range, file_path, nodes = pair.block1_range, pair.file_path, pair.block1_nodes
            snapshot, free_here = analysis.snapshot1, free.free_vars1
            class_name, method_info = pair.class1_name, setup.method_info1
        else:
            block_range, file_path, nodes = pair.block2_range, pair.file_path2, pair.block2_nodes
            snapshot, free_here = analysis.snapshot2, free.free_vars2
            class_name, method_info = pair.class2_name, setup.method_info2
        try:
            call_node = self.extractor.generate_call(
                function_name=func_def.name,
                block_idx=block_idx,
                substitution=unified.substitution,
                param_order=rendered.param_order,
                free_variables=free.free_vars,
                is_value_producing=value_producing,
                return_variables=list(unified.ordered_return_variables[block_idx]),
                hygienic_renames=unified.hygienic_renames,
            )
        except UnsupportedExtraction as error:
            self._debug_reject(
                RejectReason.UNSUPPORTED_EXTRACTION, pair, detail=f"block{block_idx+1}: {error}"
            )
            return None
        if needs_class_body([call_node]):
            # The call would evaluate ``super()`` in a thunk, a lambda with no
            # receiver, or pass ``super`` for the helper to call; neither frame
            # reads the method's receiver, and the helper's may have no cell.
            self._debug_reject(RejectReason.SUPER_IN_CALL, pair, detail=f"block{block_idx+1}")
            return None
        if any(_is_forwarding_lambda(node) for node in ast.walk(call_node)):
            # ``lambda *args, **kwargs: callee(*args, **kwargs)`` keeps the
            # callee's timing but re-evaluates its expression on every call
            # and reads worse than the duplication it removes. Declined; a
            # callee the site resolves is passed as a thunk or inlined.
            self._debug_reject(RejectReason.FORWARDED_CALLEE, pair, detail=f"block{block_idx+1}")
            return None
        function = setup.ctx.func1 if block_idx == 0 else setup.ctx.func2
        site = setup.ctx.site1 if block_idx == 0 else setup.ctx.site2
        analyzer = setup.ctx.scope_analyzer if block_idx == 0 else setup.ctx.scope_analyzer2
        # Python makes a name local to a function if any of its code binds it.
        # Where the block holds the function's only binding of a name, the
        # rest of the function would read the name somewhere else once the
        # block moves, a module name or a builtin where it raised
        # ``UnboundLocalError``, unless the call statement binds it again.
        moving = self._moves_only_binding(
            function, nodes, bindings_of(call_node, into_nested_scopes=False), site=site
        )
        if moving:
            self._debug_reject(
                RejectReason.MOVES_ONLY_BINDING,
                pair,
                detail=f"block{block_idx+1}: {sorted(moving)}",
            )
            return None
        # A thunk written inside a comprehension would close over its targets,
        # which no block of statements can ask of one; such a call is declined.
        hidden = comprehension_locals(nodes)
        if thunk_reads_possibly_unbound_local(
            call_node,
            self._own_scope_locals(function, site) | hidden,
            free.available_names[block_idx] - hidden,
        ):
            # See :func:`thunk_reads_possibly_unbound_local`.
            self._debug_reject(
                RejectReason.THUNK_OF_POSSIBLY_UNBOUND_LOCAL, pair, detail=f"block{block_idx+1}"
            )
            return None
        emptied = thunk_meets_an_inlined_comprehension(call_node, function, analyzer)
        if emptied:
            # See :func:`thunk_meets_an_inlined_comprehension`: the thunk's
            # cell is empty on Python 3.12 and later.
            self._debug_reject(
                RejectReason.THUNK_OF_POSSIBLY_UNBOUND_LOCAL,
                pair,
                detail=f"block{block_idx+1}: {sorted(emptied)} rebound by an inlined comprehension",
            )
            return None
        allowed_before = set(snapshot.bound_before_block) | set(free_here)
        invalid_names = {
            name
            for name in _call_site_reads(call_node)
            if name != func_def.name
            and (
                is_generated_parameter(name, function)
                or (name not in allowed_before and name not in CALL_ARGUMENT_BUILTINS)
            )
        }
        if invalid_names:
            self._debug_reject(
                RejectReason.UNDEFINED_NAMES_IN_CALL,
                pair,
                detail=f"block{block_idx+1}: {sorted(invalid_names)}",
            )
            return None
        mismatch = instantiation_mismatch(
            func_def,
            call_node,
            nodes,
            unified.hygienic_renames[0],
            unified.hygienic_renames[block_idx],
            site_function_names=function_scope_names(function, analyzer, nodes),
            preamble_length=rendered.preamble_length,
            returns_variables=bool(unified.ordered_return_variables[0]),
        )
        if mismatch is not None:
            self._debug_reject(
                RejectReason.INSTANTIATION_MISMATCH, pair, detail=f"block{block_idx+1}: {mismatch}"
            )
            return None
        handed = builtins_passed(
            call_node,
            func_def.name,
            function,
            analyzer,
            permitted=self._builtin_parameter_positions(rendered.param_order, unified.substitution),
        )
        if handed:
            # Only a site whose function binds the name hands over its own
            # local; a name the site reads from the builtins stays out.
            self._debug_reject(
                RejectReason.BUILTIN_ARGUMENT, pair, detail=f"block{block_idx+1}: {sorted(handed)}"
            )
            return None
        safe_call, handoff = call_node, None
        if self.strict:
            # Exact lifetimes: values held on both sides of the helper's frame
            # are released in the original order, or the block is left alone.
            # Relaxed mode calls the helper directly.
            safe_call = spell_retained_bindings(function, nodes, call_node)
            ownership = self._frame_ownership(function, nodes, site=site)
            if ownership.split and not argument_ownership._supported_runtime():
                self._debug_reject(RejectReason.LIFETIME_ORDER_UNCERTIFIED, pair)
                return None
            if ownership.split and ownership.whole_body:
                handoff = self._argument_handoff_plan(
                    function, nodes, analyzer, safe_call, func_def
                )
            if handoff is not None and not argument_handoff_fits(
                func_def, self.unifier.max_parameters
            ):
                self._debug_reject(RejectReason.OWNERSHIP_PARAMETER_BUDGET, pair)
                return None
            if ownership.split and handoff is None:
                self._debug_reject(
                    RejectReason.OWNED_BINDING_FRAME_BOUNDARY,
                    pair,
                    detail=f"block{block_idx+1}: inside={sorted(ownership.inside)}, outside={sorted(ownership.outside)}",
                )
                return None
        source = pair.source1 if block_idx == 0 else pair.source2
        columns = BlockColumns.of(nodes)
        expression = expression_site(nodes)
        if expression is not None:
            block_range, columns = replacement_span(source, expression)
            safe_call = as_expression_call(safe_call)
        return Replacement(
            line_range=block_range,
            columns=columns,
            node=safe_call,
            argument_handoff=handoff,
            file_path=file_path,
            class_name=class_name,
            method_kind=method_info.kind,
            implicit_param=method_info.implicit_param,
            comments=comments_at(
                source,
                nodes,
                call_argument_lines(unified.substitution, block_idx),
                self._coverage_exclusion(file_path).pattern,
            ),
            expression=None if expression is None else expression.place,
        )

    # -- 10 --------------------------------------------------------------------

    def _place_helper(
        self,
        pair: CodeBlockPair,
        setup: _PairSetup,
        scope: _HelperScope,
        sites: _CallSites,
        helper: ast.FunctionDef,
        functions: FunctionIndex,
        class_infos: List[ClassInfo],
        *,
        literal_pool: Optional[LiteralPool] = None,
    ) -> Optional[_Placement]:
        """Where the helper lives: a unique enclosing function, a class, or a module that closes no cycle."""
        ctx = setup.ctx
        home = self._helper_home(pair, setup, scope, helper, functions, class_infos)
        if setup.needs_class_body and home.insert_into_class is None:
            # Zero-argument ``super()`` means what it meant only in a helper
            # compiled in the class body that holds both blocks; a module or
            # nested function has no cell for it. Nothing else can host it.
            self._debug_reject(RejectReason.NEEDS_CLASS_BODY, pair)
            return None
        replacements = sites.replacements
        if any(replacement.argument_handoff is not None for replacement in replacements):
            placed_helper = copy.deepcopy(helper)
            if home.insert_into_class is not None:
                self._prepare_extracted_method_signature(
                    placed_helper, home.method_kind or "instance", home.method_param_name
                )
            if not argument_handoff_fits(placed_helper, self.unifier.max_parameters):
                self._debug_reject(RejectReason.OWNERSHIP_PARAMETER_BUDGET, pair)
                return None
        if home.insert_into_class is not None and sites.cluster_contexts:
            # The helper is a method called through the receiver. A clustered
            # block in another class, in a module-level function, or in a
            # function merely nested in a method has no such receiver, so it
            # keeps its code (pyflakes: sibling TestCase classes).
            replacements = [
                replacement
                for index, replacement in enumerate(replacements)
                if index not in sites.cluster_contexts
                or (
                    sites.cluster_contexts[index].class_name == home.insert_into_class
                    and sites.cluster_contexts[index].method == setup.method_info1
                )
            ]
        # Only moving the cell's reads, writes or declaration needs this guard.
        if _touches_nonlocal(ctx.func1, pair.block1_nodes) or _touches_nonlocal(
            ctx.func2, pair.block2_nodes
        ):
            self._debug_reject(RejectReason.NONLOCAL_SAFETY_SKIP, pair)
            return None
        canonical_file = self._safe_home_across_modules(pair, home, replacements, functions)
        if canonical_file is None:
            return None
        projection = (
            None if literal_pool is None else (literal_pool.parameter, len(literal_pool.keys))
        )
        # Relaxed mode lets equal literals move into a helper in another
        # module ("Relaxed mode moves equal literals into a shared helper").
        if (
            self.strict
            and retained_literal_pool(helper.body, trusted_projection=projection)
            and any(
                os.path.abspath(replacement.file_path or home.file_path)
                != os.path.abspath(canonical_file)
                for replacement in replacements
            )
        ):
            self._debug_reject(RejectReason.LITERAL_POOL_BOUNDARY, pair)
            return None
        destination_class = home.insert_into_class
        if home.insert_into_function:
            destinations = {
                a.class_name for a in functions.named(canonical_file, home.insert_into_function)
            }
            destination_class = next(iter(destinations)) if len(destinations) == 1 else None
        # Only the helper's remaining private reads move. A substituted
        # receiver expression in a caller thunk keeps the caller's mangling.
        if _helper_reads_class_private_names(helper) and any(
            replacement.class_name and replacement.class_name != destination_class
            for replacement in replacements
        ):
            self._debug_reject(RejectReason.PRIVATE_NAME_LEXICAL_CLASS, pair)
            return None
        # The cross-module check may move the helper to another file.
        return _Placement(dataclasses.replace(home, file_path=canonical_file), replacements)

    def _helper_home(
        self,
        pair: CodeBlockPair,
        setup: _PairSetup,
        scope: _HelperScope,
        helper: ast.FunctionDef,
        functions: FunctionIndex,
        class_infos: List[ClassInfo],
    ) -> "HelperHome":
        """The function or class the helper goes into, if any; otherwise the pair's own module."""
        canonical_file = pair.file_path
        if not pair.is_cross_file and scope.dce_insert_func:
            # The helper is placed textually by function name (FuncLocator),
            # so the name must identify one function in the file. When two
            # classes have a same-named method (tornado: several
            # ``get_handlers``), the deepest common enclosing function is a
            # real, unique node, but the name alone would resolve to the
            # wrong one and the call sites would not see the helper. Every
            # free variable is already a parameter, so a module-level helper
            # is equally correct; fall back to it when the name is ambiguous.
            if len(functions.named(canonical_file, scope.dce_insert_func)) == 1:
                return HelperHome(canonical_file, None, scope.dce_insert_func, None, None)
        class_plan = self._choose_class_insertion(
            pair, setup.method_info1, setup.method_info2, class_infos, helper
        )
        if class_plan is not None:
            return HelperHome(
                class_plan.file_path,
                class_plan.class_name,
                None,
                class_plan.method_kind,
                class_plan.implicit_param,
            )
        return HelperHome(canonical_file, None, None, None, None)

    def _safe_home_across_modules(
        self,
        pair: CodeBlockPair,
        home: "HelperHome",
        replacements: Sequence[Replacement],
        functions: FunctionIndex,
    ) -> Optional[str]:
        """The module the helper is defined in once every participating module can import it.

        A helper shared across modules is refused when a participating module
        declares a global, when a relative import the helper runs would name
        a different module from some participating module
        (``relative_imports_resolve_alike``), when no participating module can
        be imported by all the others as the program's own imports show
        (``ImportModel.spelling``), or when the import would close a cycle
        that no other participating module can host instead.
        """
        canonical_file = home.file_path
        participating = {canonical_file} | {
            replacement.file_path or canonical_file for replacement in replacements
        }
        if len(participating) == 1:
            return canonical_file
        if any(functions.declares_global(path) for path in participating):
            self._debug_reject(RejectReason.CROSS_MODULE_GLOBAL_DECLARATION, pair)
            return None
        # The helper runs the template's imports in whichever module hosts
        # it, and every participating module is a candidate host, so each
        # must resolve them alike.
        if not relative_imports_resolve_alike(
            participating, relative_import_levels(pair.block1_nodes)
        ):
            self._debug_reject(RejectReason.RELATIVE_IMPORT_ACROSS_PACKAGES, pair)
            return None
        # The helper lives in ``canonical_file`` and every other participating
        # module imports it. When that closes an import cycle, a plain
        # module-level helper may move to another participating module that
        # the others already import; only a genuine cycle declines the pair.
        candidates = [canonical_file]
        if home.insert_into_class is None and home.insert_into_function is None:
            candidates += sorted(participating - {canonical_file})
        # Each other module must import the host by a name the program's own
        # imports show to work where the program runs (docs/design/DECISIONS.md,
        # "Import names come from the program"); a host no import is known to
        # reach from every borrower is never taken.
        program = self.import_graph.program_for(Path(canonical_file))
        importable = [
            candidate
            for candidate in candidates
            if all(
                program.spelling(Path(borrower), Path(candidate)) is not None
                for borrower in participating - {candidate}
            )
        ]

        def name(path: str) -> str:
            return program.module_name(Path(path)) or _dotted_name(Path(path))

        if not importable:
            borrower = next(
                other
                for other in sorted(participating - {canonical_file})
                if program.spelling(Path(other), Path(canonical_file)) is None
            )
            self._debug_reject(
                RejectReason.UNPROVEN_IMPORT,
                pair,
                subject=f"no import of {name(canonical_file)} is known to work in {name(borrower)}",
            )
            return None
        refusal: Optional[RejectReason] = None
        subject: Optional[str] = None
        for candidate in importable:
            if would_create_import_cycle(candidate, participating, self.import_graph):
                if subject is None:
                    others = ", ".join(name(path) for path in sorted(participating - {candidate}))
                    subject = (
                        f"{name(candidate)} imports {others}, so importing it back closes a cycle"
                    )
                continue
            # The other modules would import the helper through the host's
            # stub, which a type checker reads in its place and lacks it.
            if host_has_stub(candidate, self.import_graph):
                if refusal is None:
                    refusal, subject = RejectReason.HOST_HAS_STUB, f"{name(candidate)} has a stub"
                continue
            # The new import must not change what importing a borrower does: a
            # host that prints or registers at import time would do so wherever
            # the borrower is imported, one that needs an absent package or one
            # that does not ship with the borrower would stop its import.
            changes = [
                (borrower, change)
                for borrower in sorted(participating - {candidate})
                if (change := import_change(candidate, borrower, self.import_graph)) is not None
            ]
            if changes:
                if refusal is None:
                    borrower, change = changes[0]
                    refusal = _IMPORT_CHANGE_REASONS[change]
                    subject = _import_change_subject(name(borrower), name(candidate), change)
                continue
            return candidate
        self._debug_reject(refusal or RejectReason.IMPORT_CYCLE, pair, subject=subject)
        return None

    # -- 11 --------------------------------------------------------------------

    def _finish_proposal(
        self,
        pair: CodeBlockPair,
        unified: _Unified,
        rendered: _RenderedHelper,
        placement: _Placement,
        functions: FunctionIndex,
    ) -> Optional[RefactoringProposal]:
        """The proposal, annotated as configured.

        A site that is the whole body of an existing function is never
        redirected to call another existing function: that call would look
        the other up in its module at every call, so patching or rebinding it
        would change this one too. Declined when a site is the whole body of
        a helper an earlier pass inserted while another site is not a whole
        body (``_helper_reduced_to_forwarder``): the helper would keep only
        the new call, one more layer of indirection with no logic of its own.
        """
        is_cross_file = pair.is_cross_file
        desc = f"Extract common code from {pair.function1_name}"
        if pair.function1_node is pair.function2_node:
            desc = f"Extract code repeated in {pair.function1_name}"
        elif is_cross_file:
            desc += f" ({Path(pair.file_path).name}) and {pair.function2_name} ({Path(pair.file_path2).name})"
        else:
            desc += f" and {pair.function2_name}"
        home = placement.home
        participating_paths = {home.file_path} | {
            replacement.file_path or home.file_path for replacement in placement.replacements
        }
        comments = merge_comments(
            rendered.func_def.body[rendered.preamble_length :],
            [
                (
                    replacement.comments,
                    os.path.abspath(replacement.file_path or home.file_path)
                    == os.path.abspath(home.file_path),
                )
                for replacement in placement.replacements
            ],
            rendered.preamble_length,
            home_class=home.insert_into_class,
            home_function=home.insert_into_function,
        )
        if isinstance(comments, CommentConflict):
            self._reject_comments(pair, comments)
            return None
        proposal = RefactoringProposal(
            file_path=home.file_path,
            extracted_function=rendered.func_def,
            replacements=placement.replacements,
            description=desc,
            parameters_count=len(unified.substitution.param_expressions),
            return_variables=list(unified.ordered_return_variables[0]),
            insert_into_class=home.insert_into_class,
            insert_into_function=home.insert_into_function,
            method_kind=home.method_kind,
            method_param_name=home.method_param_name,
            source_digests=tuple(
                sorted(
                    (path, digest)
                    for path in participating_paths
                    if (digest := functions.source_digest(path)) is not None
                )
            ),
            helper_comments=comments,
        )
        separated = narrowing_lost_at_call_site(rendered.func_def, placement.replacements)
        if separated is None:
            separated = parameterized_narrowing_lost(
                rendered.func_def,
                placement.replacements,
                functions,
                home.file_path,
                self._parse_source,
                self.import_graph,
            )
        if separated is not None:
            # A thunk outside its test cannot be repaired by a helper signature.
            # An erased predicate can instead force Any on a separately passed
            # subject; retain its original refinement rather than erase types.
            # Both constructions can be recognized before project validation.
            self._debug_reject(RejectReason.NARROWING_LOST_AT_CALL_SITE, pair, detail=separated)
            return None
        identity = proposal_identity(proposal)
        self._pair_identity = identity
        self._trace_at_identity = len(self._captured_trace or ())
        if identity in self._seen_proposals:
            # The same helper over the same sites, found through another pair:
            # nothing the rest of this stage computes would differ.
            self._debug_reject(RejectReason.DUPLICATE_PROPOSAL, pair)
            return None
        self._seen_proposals.add(identity)
        redirected = self._redirect_to_existing_function(proposal, functions)
        if redirected is not None:
            return redirected
        if self.skip_trivial_helpers:
            # A handoff changes the owned render copy's signature. An existing
            # provider must keep its bookkeeping and every original consumer.
            needs_handoff = any(rep.argument_handoff is not None for rep in proposal.replacements)
            reused = None if needs_handoff else self._reusing_generated_helper(proposal, functions)
            if reused is not None:
                return reused
            forwarder = self._helper_reduced_to_forwarder(proposal, functions)
            if forwarder is not None:
                self._debug_reject(
                    RejectReason.EXISTING_HELPER_BECOMES_FORWARDER, pair, detail=forwarder
                )
                return None
        if self.annotate_helpers:
            proposal = self._with_helper_annotations(proposal, functions)
        if self.skip_trivial_helpers and proposal.reused_function is None:
            helper = self._prepare_helper_interface(proposal, reserve_ownership_holder=True)
            if proposal.wants_type_inference:
                # Materialization completes partially annotated signatures. Even
                # without a checker, each bare parameter acquires an Any; count
                # that minimum interface before offering a marginal proposal.
                helper = complete_with_any(helper, None, self._receiver_name(proposal)).helper
            refusal = helper_rejection(
                helper,
                proposal.replacements,
                self._rendered_call_sites(proposal, reserve_ownership_holder=True),
            )
            if refusal is not None:
                self._debug_reject(refusal, pair)
                return None
        return proposal

    def _resolve_pair_context(
        self,
        pair: CodeBlockPair,
        functions: FunctionIndex,
    ) -> "_PairContext":
        """The pair's functions, analyzers and root scope, with where each block stands."""
        return _PairContext(
            func1=pair.function1_node,
            func2=pair.function2_node,
            scope_analyzer=pair.scope_analyzer1,
            scope_analyzer2=pair.scope_analyzer2,
            root_scope=pair.root_scope1,
            site1=self._block_site(pair.function1_node, pair.block1_nodes),
            site2=self._block_site(pair.function2_node, pair.block2_nodes),
        )
