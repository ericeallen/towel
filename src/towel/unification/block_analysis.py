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

"""Facts about one block within its function, and the filters that read them.

What a block binds, reads, and returns; whether it produces a value;
whether it reassigns a name it did not bind; which external names another
function may rebind while it runs, and whether it reads module data a
callback could rebind (exempting names the helper reads bare); which names
must be declared
global or nonlocal in a helper; and the one filter (``_trivial_helper_reason``)
that declines helpers which compute nothing, only forward, only rename, or
only call helpers this tool generated. Every
answer is memoized per block site (``BlockSite``) or per function, since the
pair stages ask the same questions of the same blocks many times; a site,
not the block's structure, because the answers read the block's context.
"""

from __future__ import annotations

import ast
from itertools import accumulate
import sys
from types import CodeType
from weakref import WeakKeyDictionary

from typing import (
    AbstractSet,
    Callable,
    Dict,
    FrozenSet,
    Iterable,
    List,
    Mapping,
    Optional,
    Sequence,
    Set,
    Tuple,
    TypeVar,
    cast,
)
from .assignment_analyzer import (
    stored_names,
    Binding,
    own_scope_bindings,
    _collect_block_binding_stats,
    analyze_assignments,
)
from . import argument_ownership
from .argument_ownership import argument_handoff_plan
from .extraction_policy import overlaps_protected
from .block_signature import BlockSignature, BlockSignatureIndex, extract_block_signature
from .bounded_cache import memoizing
from .builtins import BUILTIN_NAMES
from .class_private import function_mangling_classes, mangled
from .extractor import has_complete_return_coverage, is_value_producing
from .function_scope import code_names, function_names, identifiers, scope_moving_names
from .frame_ownership import FrameOwnership, frame_ownership
from .resource_guard import ResourceImports, resource_bound_names
from .models import (
    BlockBindingSnapshot,
    ArgumentHandoff,
    CodeBlockPair,
    FunctionNode,
    RejectReason,
    encloses,
    is_generated_helper_name,
)
from .parameters import GENERATED_PARAMETER_PREFIX, parameter_names
from .narrowing import caller_narrowing_leaves_with_block, may_establish_caller_narrowing
from .scope_analyzer import FunctionSymbols, ScopeAnalyzer
from .semantic_safety import (
    nested_bindings_escape,
    own_scope_locals,
    module_resolved_names,
    rebound_external_names,
    stable_module_names,
    walk_own_scope,
)
from .thunk_inlining import ValuePolicy
from .if_binding_transfer import IfBindingTransfer, IfTransferSite, certify_if_binding_transfer
from .return_source_uses import return_statement_usages
from .statement_facts import memoized_per_node, statement_facts
from .static_positions import (
    TYPING_FORMS_BY_NAME,
    TranslationKeywords,
    TypingForms,
    configured_translation_keywords,
)
from ..analysis_sources import parser_configuration
from .run_syntax import run_syntax
from .literal_windows import CheckedWindow, exceeds_literal_parameter_limit
from .structural_memo import load_substitution, store_substitution
from .ast_paths import has_shared_expressions
from .expression_sites import (
    comprehension_locals,
    expression_signature,
    expression_site,
    is_expression_block,
    expression_sites,
    in_exact_truth_form,
    standing_block,
)
from .typing_forms import ModuleText, typing_forms_of
from .substitution import Substitution
from .visitors import (
    AugAssignFinder,
    NameCollector,
    body_without_docstring,
)
from ..diagnostics import VALIDATION, debugging

from .engine_state import BlockSite, EngineState, GuardKey, PerBlockKey, UnifyKey
from .function_index import FunctionIndex

T = TypeVar("T")


_FIRST_UNSPELLABLE_INT = 10**sys.int_info.str_digits_check_threshold
"""The least int with more decimal digits than every interpreter will read.

Generated code spells an int as ``ast.unparse`` does, in decimal, and a
decimal literal compiles only up to the interpreter's ``int_max_str_digits``:
4,300 digits by default, and as few as 640 (``str_digits_check_threshold``)
where ``PYTHONINTMAXSTRDIGITS`` lowers it. A literal the source spelled in
hexadecimal compiles at any width, so written back in decimal it could stop
the module importing.
"""

_SPELLS_UNSPELLABLE_INT: "WeakKeyDictionary[ast.AST, bool]" = WeakKeyDictionary()


def holds_unspellable_int(statement: ast.AST) -> bool:
    """Whether ``statement`` holds an int literal generated code could not spell back.

    Such a block is never a candidate: its helper would carry the literal
    in decimal. The AST keeps a literal's value, not its spelling, so any
    int of more than 640 digits counts, however the source wrote it.
    Memoized per statement, since every block spanning it asks.
    """
    return memoized_per_node(_SPELLS_UNSPELLABLE_INT, statement, _holds_unspellable_int)


def _holds_unspellable_int(statement: ast.AST) -> bool:
    return any(
        isinstance(node, ast.Constant)
        and type(node.value) is int
        and abs(node.value) >= _FIRST_UNSPELLABLE_INT
        for node in ast.walk(statement)
    )


def align_return_variables(
    first: Set[str],
    second: Set[str],
    bound_first: Set[str],
    bound_second: Set[str],
    renames: Sequence[Dict[str, str]],
    *,
    template_order: Sequence[str] = (),
) -> Optional[Tuple[List[str], List[str]]]:
    """Order both blocks' live variables so one helper return serves every call.

    Each block reads its own set of names after the block, possibly under
    different spellings unified by alpha-renaming. The helper returns the
    union, spelled in the template's names and sorted; each call assigns the
    same positions under its own spelling. ``None`` means a live variable of
    one block has no binding in the other, so no single helper can return it.
    """
    template_renames = renames[0] if renames else {}
    block_renames = renames[1] if len(renames) > 1 else {}
    canonical_to_template = {canonical: name for name, canonical in template_renames.items()}
    canonical_to_block = {canonical: name for name, canonical in block_renames.items()}

    def to_template(name: str) -> str:
        canonical = block_renames.get(name, name)
        return canonical_to_template.get(canonical, canonical)

    def to_block(name: str) -> str:
        canonical = template_renames.get(name, name)
        return canonical_to_block.get(canonical, canonical)

    names = set(first) | {to_template(name) for name in second}
    template_names = [name for name in template_order if name in names]
    template_names.extend(sorted(names - set(template_names)))
    block_names = [to_block(name) for name in template_names]
    if not set(template_names) <= bound_first or not set(block_names) <= bound_second:
        return None
    return template_names, block_names


def _may_own_observable_value(expression: ast.AST) -> bool:
    """Only a literal constant proves its result needs no lifetime retention.

    Properties, subscription, arithmetic and other implicit protocols can
    produce resources without an explicit Call node. A bare name can also
    add the caller's last surviving reference when later code deletes its
    original binding. Syntax alone does not prove those values harmless.
    """
    return not isinstance(expression, ast.Constant)


_LIFETIME_BINDINGS: "WeakKeyDictionary[ast.AST, FrozenSet[str]]" = WeakKeyDictionary()


def _statement_lifetime_bindings(statement: ast.AST) -> FrozenSet[str]:
    """Immutable ownership facts for one immutable statement, without AST references.

    Every nonliteral result already seeds ownership, including bare aliases.
    Consequently no fixed-point propagation is needed: a constant cannot
    load an owned name, and every expression that can load one is opaque.
    """
    names: Set[str] = set()
    for node in walk_own_scope(statement):
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            value = node.value
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if value is not None and _may_own_observable_value(value):
                for target in targets:
                    names |= stored_names(target)
        elif isinstance(node, ast.NamedExpr) and _may_own_observable_value(node.value):
            names.add(node.target.id)
        elif isinstance(node, (ast.For, ast.AsyncFor)):
            names |= stored_names(node.target)
        elif isinstance(node, (ast.With, ast.AsyncWith)):
            for item in node.items:
                if item.optional_vars is not None:
                    names |= stored_names(item.optional_vars)
    return frozenset(names)


def lifetime_bound_names(block: Sequence[ast.stmt], initially_bound: Set[str]) -> Set[str]:
    """Fresh block-bound names whose opaque object must outlive the helper.

    A literal constant has no observable finalizer; every other expression,
    iterator target and manager target may. Facts depend only on each parsed
    statement, never the surrounding block or caller's initial-binding set.
    The weak memo dies with the immutable AST and is bypassed under
    ``memoization_disabled``. The intersection is always a fresh mutable set.
    """
    owned: Set[str] = set()
    for statement in block:
        facts: FrozenSet[str] = memoized_per_node(
            _LIFETIME_BINDINGS, statement, _statement_lifetime_bindings
        )
        owned.update(facts)
    return owned & initially_bound


def first_assignment_order(block: Sequence[ast.stmt]) -> Tuple[str, ...]:
    """The names ``block`` binds in its own scope, in the order it first binds them.

    Relaxed mode returns a helper's variables in this order: what a reader
    of the block would write, where strict mode follows the frame's release
    order and otherwise the alphabet.
    """
    return tuple(dict.fromkeys(binding.name for binding in own_scope_bindings(block)))


_POSITIONED_BINDINGS: "WeakKeyDictionary[ast.AST, Tuple[Tuple[Binding, Tuple[int, int]], ...]]" = (
    WeakKeyDictionary()
)


def _positioned_bindings(function: ast.AST) -> Tuple[Tuple[Binding, Tuple[int, int]], ...]:
    """Own-scope binding positions, with no strong reference to the parsed tree."""
    assert isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef))
    positions = {
        id(node): (node.lineno, node.col_offset)
        for node in ast.walk(function)
        if hasattr(node, "lineno") and hasattr(node, "col_offset")
    }
    return tuple(
        (binding, positions[binding.node_id])
        for binding in own_scope_bindings(function.body)
        if binding.node_id in positions and not binding.deleted_on_exit
    )


_EXCEPTION_BOUNDARY_NODES: "WeakKeyDictionary[ast.AST, FrozenSet[int]]" = WeakKeyDictionary()


def _exception_boundary_nodes(function: ast.AST) -> FrozenSet[int]:
    """Nodes whose enclosing handler/manager remains outside an extracted helper."""
    assert isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef))
    protected: Set[int] = set()
    pending: List[Tuple[ast.AST, bool]] = [(statement, False) for statement in function.body]
    boundaries: Tuple[type[ast.AST], ...] = (ast.Try, ast.With, ast.AsyncWith)
    try_star = getattr(ast, "TryStar", None)
    if try_star is not None:
        boundaries += (try_star,)
    while pending:
        node, inside = pending.pop()
        if inside:
            protected.add(id(node))
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        pending.extend(
            (child, inside or isinstance(node, boundaries)) for child in ast.iter_child_nodes(node)
        )
    return frozenset(protected)


def owned_binding_crosses_exception_boundary(
    function: FunctionNode, nodes: Sequence[ast.stmt]
) -> bool:
    """A failed helper cannot transfer its new locals back to an outer handler.

    Returning an owned local preserves normal completion, but an exception
    bypasses that return. A caller's handler or manager can then continue
    after the helper frame releases the value, whereas the original caller
    kept it. Until exceptional transfers are modeled, refuse these sites.
    A complete manager/try statement can still move as one block.
    """
    protected = memoized_per_node(_EXCEPTION_BOUNDARY_NODES, function, _exception_boundary_nodes)
    if not nodes or id(nodes[0]) not in protected:
        return False
    bound = {binding.name for binding in own_scope_bindings(nodes) if not binding.deleted_on_exit}
    return bool(lifetime_bound_names(nodes, bound))


def expression_arguments_outlive_a_handler(
    analyzer: ScopeAnalyzer, function: FunctionNode, nodes: Sequence[ast.stmt]
) -> bool:
    """Strict mode: whether a failed helper of an expression could hold a value past its release.

    The helper's frame holds its arguments, and a helper that raises stays
    on the traceback until the handler or manager around its site is done,
    or for as long as the program keeps the exception. Where the site's
    function then rebinds a name the expression read (``x = None`` in the
    handler), the original released the value and the helper still holds
    it. Outside a handler or manager the exception leaves the site's frame
    too, which holds the same values for as long. So under one, every name
    the expression reads must be a module name or a parameter the function
    never binds again, deletes or lets a nested scope rebind. A
    comprehension's variable is rebound by every step, and is released
    when the comprehension fails; it is not such a name.
    """
    site = expression_site(nodes)
    if site is None:
        return False
    protected = memoized_per_node(_EXCEPTION_BOUNDARY_NODES, function, _exception_boundary_nodes)
    if id(site.anchor) not in protected:
        return False
    read = frozenset(node.id for node in ast.walk(site.expression) if isinstance(node, ast.Name))
    held = read - module_resolved_names(function, analyzer, read)
    bound = function_names(function).bound
    parameters = frozenset(parameter_names(function.args))
    rebound = {
        name
        for node in ast.walk(function)
        for name in (
            node.names
            if isinstance(node, ast.Nonlocal)
            else (
                [node.id]
                if isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load)
                else []
            )
        )
    }
    return any(name not in parameters or bound[name] != 1 or name in rebound for name in held)


def helper_declarations(
    function: FunctionNode, analyzer: ScopeAnalyzer, mentioned: AbstractSet[str]
) -> Optional[Tuple[FrozenSet[str], FrozenSet[str]]]:
    """Which of the helper's spellings this site declares global or nonlocal.

    Python treats a private name and its explicitly mangled spelling as one
    binding. A helper that separated them could snapshot a local before its
    other spelling writes it, or separate an external store from its declaration.
    Leave the binding at its site if the function uses both spellings.
    """
    names = function_names(function)
    module = analyzer.analyzed_tree
    owner = function_mangling_classes(module).get(function) if module is not None else None
    if owner is not None:
        spellings = (
            names.declared_global
            | names.declared_nonlocal
            | names.bound.keys()
            | names.read.keys()
            | names.nested.keys()
        )
        for spelling in spellings:
            stored = mangled(spelling, owner)
            if stored != spelling and stored in spellings and {spelling, stored} & mentioned:
                return None
    return names.declared_global & mentioned, names.declared_nonlocal & mentioned


def guarded_resource_crosses_exception_boundary(
    analyzer: ScopeAnalyzer,
    function: FunctionNode,
    nodes: Sequence[ast.stmt],
    names: Optional[FrozenSet[str]] = None,
) -> bool:
    """Relaxed mode's remainder of ``owned_binding_crosses_exception_boundary``.

    A helper that raises returns nothing, so a guarded resource the block
    had bound (``resource_guard``) would be released while the caller's
    handler or manager goes on, where the original kept it. Only a block
    binding such a resource is refused; every other owned value is covered
    by relaxed mode's assumption about finalization.
    """
    protected = memoized_per_node(_EXCEPTION_BOUNDARY_NODES, function, _exception_boundary_nodes)
    if not nodes or id(nodes[0]) not in protected:
        return False
    bound = {binding.name for binding in own_scope_bindings(nodes) if not binding.deleted_on_exit}
    resources = resource_bound_names(nodes, analyzer.analyzed_tree) if names is None else names
    return bool(resources & bound)


_LOCAL_ORDERS: "WeakKeyDictionary[ast.AST, Mapping[Tuple[str, int], Tuple[str, ...]]]" = (
    WeakKeyDictionary()
)


def _compiled_local_orders(module: ast.AST) -> Mapping[Tuple[str, int], Tuple[str, ...]]:
    """Compile without executing: names in each frame's local cleanup order."""
    orders: Dict[Tuple[str, int], Tuple[str, ...]] = {}
    if not isinstance(module, ast.Module):
        return orders
    try:
        pending = [compile(module, "<towel-lifetime-order>", "exec", dont_inherit=True)]
    except (SyntaxError, ValueError, TypeError):
        return orders
    while pending:
        code = pending.pop()
        orders[(code.co_name, code.co_firstlineno)] = tuple(
            dict.fromkeys((*code.co_varnames, *code.co_cellvars))
        )
        pending.extend(item for item in code.co_consts if isinstance(item, CodeType))
    return orders


def local_cleanup_order(function: FunctionNode, analyzer: ScopeAnalyzer) -> Tuple[str, ...]:
    """Original local slots, including cells; unavailable compiler evidence yields no order."""
    if not argument_ownership._supported_runtime():
        return ()
    module = analyzer.analyzed_tree
    if not isinstance(module, ast.Module):
        return ()
    orders = memoized_per_node(_LOCAL_ORDERS, module, _compiled_local_orders)
    first_line = min([function.lineno, *(node.lineno for node in function.decorator_list)])
    return orders.get((function.name, first_line), ())


def lifetime_order_preserved(
    block: Sequence[ast.stmt],
    function: FunctionNode,
    analyzer: ScopeAnalyzer,
    returned: Sequence[str],
) -> bool:
    """Returning owned values must preserve their relative finalization order."""
    owned = lifetime_bound_names(block, set(returned))
    if len(owned) < 2:
        return True
    if not argument_ownership._supported_runtime():
        return False
    original = [name for name in local_cleanup_order(function, analyzer) if name in owned]
    return original == [name for name in returned if name in owned]


def _awaited(value: Optional[ast.expr]) -> Optional[ast.expr]:
    """What ``await`` awaits, or ``value`` itself."""
    return value.value if isinstance(value, ast.Await) else value


class BlockAnalysis(EngineState):
    """See the module docstring."""

    # The files of the analysis the translation keywords were last read for,
    # and those keywords.
    _keywords_read_for: Optional[Tuple[Tuple[str, ...], TranslationKeywords]] = None

    def _translation_keywords(self) -> TranslationKeywords:
        """The markers extraction reads in the projects being analyzed, read once per analysis.

        Unification and the clustering scans are memoized by structure
        alone, which is sound while the keywords stay the same; when the
        files belong to a project that configures others, both are dropped.
        """
        paths = self._analysis_paths
        known = self._keywords_read_for
        if known is not None and (known[0] is paths or known[0] == paths):
            if known[0] is not paths:
                self._keywords_read_for = (paths, known[1])
            return known[1]
        keywords = configured_translation_keywords(paths)
        if known is not None and known[1] != keywords:
            self._unify_cache.clear()
            self._cluster_scan_cache.clear()
        self._keywords_read_for = (paths, keywords)
        return keywords

    def _typing_forms(self, block: Sequence[ast.stmt], module: Optional[ModuleText]) -> TypingForms:
        """What the block's callees denote among the typing forms, as its module binds them.

        A block whose module is not given is taken to call the forms its
        callees' names spell.
        """
        if module is None:
            return TYPING_FORMS_BY_NAME
        return typing_forms_of(block, module, self.import_graph)

    def _unify_memoized(
        self,
        blocks: Sequence[Sequence[ast.stmt]],
        hygienic_renames: List[Dict[str, str]],
        modules: Optional[Sequence[ModuleText]] = None,
        *,
        thread_literal_pools: bool = False,
    ) -> Optional[Substitution]:
        """Unify two blocks, reusing the result for any pair with the same structure.

        ``modules`` holds each block's module, where its callees are resolved
        to the typing forms they denote; the same structure calling other
        objects is another pair, so the forms are part of the key.
        """
        if (
            len(blocks) == 2
            and (modules is None or len(modules) == 2)
            and self._over_literal_limit(blocks[0], blocks[1])
        ):
            self._check_over_limit_windows(blocks, modules)
            return None
        if any(has_shared_expressions(block) for block in blocks):
            return None
        keywords = self._translation_keywords()
        forms = tuple(
            self._typing_forms(block, module)
            for block, module in zip(
                blocks, modules if modules is not None else [None] * len(blocks), strict=True
            )
        )
        if len(blocks) != 2:
            return self.unifier.unify_blocks(
                blocks,
                hygienic_renames,
                translation_keywords=keywords,
                typing_forms=forms,
                thread_literal_pools=thread_literal_pools,
            )
        key = UnifyKey(
            self._sid(blocks[0]), self._sid(blocks[1]), forms[0], forms[1], thread_literal_pools
        )
        if key in self._unify_cache:
            stored = self._unify_cache[key]
            if stored is None:
                return None
            substitution, renames = load_substitution(stored, blocks)
            for target, source in zip(hygienic_renames, renames):
                target.clear()
                target.update(source)
            return substitution
        result = self.unifier.unify_blocks(
            blocks,
            hygienic_renames,
            translation_keywords=keywords,
            typing_forms=forms,
            thread_literal_pools=thread_literal_pools,
        )
        self._unify_cache[key] = (
            None if result is None else store_substitution(result, blocks, hygienic_renames)
        )
        return result

    def _over_literal_limit(self, left: Sequence[ast.stmt], right: Sequence[ast.stmt]) -> bool:
        """Reuse only the literal proof. Typing lookups and earlier guards still run."""
        limit = self.unifier.max_parameters
        if not left or len(left) != len(right) or not isinstance(left[0], ast.Expr):
            return False
        if self._output_origin is None or not memoizing():
            return exceeds_literal_parameter_limit(left, right, limit)
        try:
            key = (self._sid(left), self._sid(right), limit)
        except RecursionError:
            # Computing the structural key can recurse past the short prefix the proof reads.
            return exceeds_literal_parameter_limit(left, right, limit)
        if key in self._over_limit_pairs:
            return True
        if not exceeds_literal_parameter_limit(left, right, limit):
            return False
        # A dense bucket can have over a million pairs. Keep their content IDs
        # without owning ASTs, and bound even a run over many such buckets.
        if len(self._over_limit_pairs) >= 2_000_000:
            self._over_limit_pairs.clear()
        self._over_limit_pairs.add(key)
        return True

    def _check_over_limit_windows(
        self, blocks: Sequence[Sequence[ast.stmt]], modules: Optional[Sequence[ModuleText]]
    ) -> None:
        """Preserve the diagnostic-producing setup of a proven unification failure.

        A shared expression stops both blocks before any typing lookup. Once
        a live window passed that check and resolved its forms without side
        effects, later over-limit pairs containing it need neither walk.
        """
        facts = run_syntax.get()
        parser = parser_configuration()
        windows = (
            CheckedWindow(tuple(block), None if modules is None else modules[index], parser)
            for index, block in enumerate(blocks)
        )
        unchecked = [w for w in windows if facts is None or w not in facts.checked_literal_windows]
        if any(has_shared_expressions(window.statements) for window in unchecked):
            return
        self._translation_keywords()
        for window in unchecked:
            self._typing_forms(window.statements, window.module)
            if facts is not None and window.reusable():
                facts.checked_literal_windows[window] = True

    def _block_rejected(
        self,
        guard: Callable[..., bool],
        nodes: Sequence[ast.stmt],
        func: FunctionNode,
        analyzer: Optional[ScopeAnalyzer] = None,
        *,
        site: Optional[BlockSite],
        strict: Optional[bool] = None,
    ) -> bool:
        """Evaluate a block guard once per (guard, block site, chosen mode).

        ``site`` is ``_block_site(func, nodes)``, which a caller evaluating
        several guards of one block computes once; a block without one is
        judged afresh. The guard is called with ``analyzer`` and a ``strict``
        keyword only when each is given.
        """
        key = None if site is None else GuardKey(guard, site, strict)
        if key is not None:
            cached = self._block_guard_cache.get(key)
            if cached is not None:
                return cached
        options = {} if strict is None else {"strict": strict}
        if analyzer is not None:
            verdict = bool(guard(analyzer, func, list(nodes), **options))
        else:
            verdict = bool(guard(func, list(nodes), **options))
        if key is not None:
            self._block_guard_cache[key] = verdict
        return verdict

    def _if_binding_transfer(
        self,
        function: FunctionNode,
        nodes: Sequence[ast.stmt],
        source: str,
        analyzer: ScopeAnalyzer,
        *,
        site: Optional[BlockSite],
        returned: Optional[Sequence[str]] = None,
    ) -> Optional[IfBindingTransfer]:
        """Certify current ownership and outputs, sharing source proof only for owned analysis trees."""
        module = analyzer.analyzed_tree
        block_range = self._block_line_span(nodes)
        if site is None or not isinstance(module, ast.Module) or block_range is None:
            return None
        reassignments = self._get_assignment_reuse(function)
        snapshot = self._build_block_binding_snapshot(
            function, nodes, block_range, reassignments, site=site
        )
        required = self._find_return_variables(
            function, block_range, snapshot.initially_bound, nodes, module=module
        )
        outputs = tuple(sorted(required)) if returned is None else tuple(returned)
        if not required <= set(outputs):
            return None
        return certify_if_binding_transfer(
            source,
            module,
            function,
            nodes,
            IfTransferSite(site.module_digest, site.function_position, site.block_position),
            outputs,
        )

    def _nested_bindings_rejected(
        self,
        function: FunctionNode,
        nodes: Sequence[ast.stmt],
        source: str,
        analyzer: ScopeAnalyzer,
        *,
        site: Optional[BlockSite],
        allow_if_transfer: bool,
    ) -> bool:
        """Default nested guard, with only an original-source two-site IF proof as an exception.

        Additional nested clustered callers remain conservative. A construction
        or snapshot cache hit never discharges the source certificate itself.
        """
        if not self._block_rejected(nested_bindings_escape, nodes, function, site=site):
            return False
        return (
            not allow_if_transfer
            or self._if_binding_transfer(function, nodes, source, analyzer, site=site) is None
        )

    def _is_value_producing(self, block: Sequence[ast.stmt]) -> bool:
        """``is_value_producing`` memoized per block: a block is paired many times."""
        if not block:
            return False
        first = block[0]
        by_length = self._value_producing_cache.get(first)
        if by_length is None:
            by_length = {}
            self._value_producing_cache[first] = by_length
        result = by_length.get(len(block))
        if result is None:
            result = is_value_producing(block)
            by_length[len(block)] = result
        return result

    def _get_assignment_reuse(self, func: FunctionNode) -> Dict[int, bool]:
        """Return (and cache) assignment analysis for a function definition."""
        cached = self._assignment_cache.get(func)
        if cached is not None:
            return cached
        analysis = analyze_assignments(func)
        self._assignment_cache[func] = analysis
        return analysis

    def _signed_blocks(
        self, function: FunctionNode
    ) -> List[Tuple[Tuple[int, int], List[ast.stmt], BlockSignature]]:
        """Share one block/signature enumeration across pairing and clustering."""
        cached = self._signed_block_cache.get(function)
        if cached is None:
            signatures = BlockSignatureIndex(function)
            cached = [
                (span, nodes, extract_block_signature(nodes, index=signatures))
                for span, nodes in self._extract_code_blocks(function)
                if span[1] - span[0] + 1 >= self.min_lines
            ]
            self._signed_block_cache[function] = cached
            self._remember(
                (self._function_paths.get(function),), self._signed_block_cache, function
            )
        return cached

    def _signed_expressions(
        self, function: FunctionNode
    ) -> List[Tuple[Tuple[int, int], List[ast.stmt], BlockSignature]]:
        """The function's expression candidates, each as its standing block, signed for pairing.

        Enumerated once per function and shared by pairing and clustering,
        like its statement blocks. An expression on a line of a definition
        marked ``# towel: no-extract`` is left out.
        """
        if not self.expression_candidates:
            return []
        cached = self._signed_expression_cache.get(function)
        if cached is None:
            protected = self._extraction_exclusions.get(function, ())
            cached = []
            for site in expression_sites(function, self.min_lines):
                span = (site.first_line, site.last_line)
                if protected and overlaps_protected(span, protected):
                    continue
                block = standing_block(site)
                cached.append((span, [block], expression_signature(block)))
            self._signed_expression_cache[function] = cached
            self._remember(
                (self._function_paths.get(function),), self._signed_expression_cache, function
            )
        return cached

    def _in_exact_truth_form(self, block: Sequence[ast.stmt]) -> List[ast.stmt]:
        """The exact-truth block of an expression candidate's site, made once per site."""
        exact = self._exact_truth_blocks.get(block[0])
        if exact is None:
            exact = [in_exact_truth_form(cast(ast.Return, block[0]))]
            self._exact_truth_blocks[block[0]] = exact
        return exact

    def _extract_code_blocks(
        self, function: FunctionNode
    ) -> List[Tuple[Tuple[int, int], List[ast.stmt]]]:
        """
        Extract all contiguous code blocks from a function body, including nested bodies.

        Args:
            function: Function definition

        Returns:
            List of (line_range, statements) tuples
        """

        function_span = (function.lineno, function.end_lineno or function.lineno)
        protected = tuple(
            span
            for span in self._extraction_exclusions.get(function, ())
            if overlaps_protected(function_span, (span,))
        )
        if any(start <= function_span[0] and function_span[1] <= end for start, end in protected):
            return []

        def extract_from_body(
            body: List[ast.stmt], parent: Optional[ast.stmt] = None
        ) -> List[Tuple[Tuple[int, int], List[ast.stmt]]]:
            results: List[Tuple[Tuple[int, int], List[ast.stmt]]] = []

            # An ``elif`` is the sole statement of its parent's ``orelse`` and
            # shares the parent's column. It has no position of its own in the
            # source, so a block starting there would be rendered as a sibling
            # of the parent ``if`` and run unconditionally. Its own body and
            # branches are still visited below.
            is_elif = (
                isinstance(parent, ast.If)
                and len(body) == 1
                and isinstance(body[0], ast.If)
                and body[0].col_offset == parent.col_offset
            )

            # A statement contributes to many overlapping intervals. Compute
            # the exact, additive rejection facts once for this suite, and
            # materialize a statement slice only when a remaining guard or
            # accepted candidate needs one. Caller-dependent guards retain
            # their complete implementation after their necessary-condition
            # gate; these prefixes never discharge a positive guard.
            definitions = tuple(
                accumulate(
                    (
                        int(isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)))
                        for stmt in body
                    ),
                    initial=0,
                )
            )
            unspellable = tuple(
                accumulate((int(holds_unspellable_int(s)) for s in body), initial=0)
            )
            returns = tuple(
                accumulate((int(statement_facts(s).contains_return) for s in body), initial=0)
            )
            narrowing = tuple(
                accumulate((int(may_establish_caller_narrowing(s)) for s in body), initial=0)
            )
            for length in range(0 if is_elif else len(body), 0, -1):
                for start in range(len(body) - length + 1):
                    stop = start + length
                    if definitions[stop] != definitions[start]:
                        continue
                    if unspellable[stop] != unspellable[start]:
                        continue
                    # The original span reads only the interval's endpoints.
                    span = self._block_line_span((body[start], body[stop - 1]))
                    if span is None or (protected and overlaps_protected(span, protected)):
                        continue
                    start_line, end_line = span
                    if end_line - start_line + 1 < self.min_lines:
                        continue
                    produces_value = returns[stop] != returns[start] or (
                        length == 1 and isinstance(body[start], ast.Expr)
                    )
                    block = body[start:stop]
                    if produces_value and not has_complete_return_coverage(block):
                        continue
                    # Filter before maximal-block pairing, so an invalid
                    # large window cannot hide a smaller valid extraction.
                    if narrowing[stop] != narrowing[start] and caller_narrowing_leaves_with_block(
                        function, block
                    ):
                        continue
                    results.append(((start_line, end_line), block))

            # Recurse into nested bodies for control-flow/container statements
            for stmt in body:
                # Skip nested function/class definitions to avoid crossing scopes
                if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    continue

                # Common body/orelse containers
                if hasattr(stmt, "body") and isinstance(getattr(stmt, "body"), list):
                    results.extend(extract_from_body(getattr(stmt, "body")))
                if hasattr(stmt, "orelse") and isinstance(getattr(stmt, "orelse"), list):
                    results.extend(extract_from_body(getattr(stmt, "orelse"), stmt))

                # With and AsyncWith already covered by .body
                # Try/Except/Finally blocks
                if isinstance(stmt, (ast.Try, ast.TryStar)):
                    if stmt.handlers:
                        for h in stmt.handlers:
                            if hasattr(h, "body") and isinstance(h.body, list):
                                results.extend(extract_from_body(h.body))
                    if hasattr(stmt, "finalbody") and isinstance(stmt.finalbody, list):
                        results.extend(extract_from_body(stmt.finalbody))
                # A case owns a statement suite even though Match has no
                # .body. Its pattern and guard remain at the original site.
                if isinstance(stmt, ast.Match):
                    for case in stmt.cases:
                        results.extend(extract_from_body(case.body))

            return results

        # Prepare top-level body (skip docstring)
        body = body_without_docstring(function.body)

        return extract_from_body(body)

    def _used_names(self, node: ast.AST) -> Set[str]:
        """
        Get all variable names that are used (read from) in an AST node.

        This collects all Name nodes with Load context.

        Args:
            node: AST node to analyze

        Returns:
            Set of variable names that are read in the node
        """
        cached = self._used_names_cache.get(node)
        if cached is not None:
            return set(cached)

        collector = NameCollector()
        collector.visit(node)

        frozen = frozenset(collector.used)
        self._used_names_cache[node] = frozen
        return set(frozen)

    def _collect_parameter_names(self, func: FunctionNode) -> Set[str]:
        """Return all argument names for a function (including pos-only and varargs)."""

        params = set(parameter_names(func.args))

        return params

    @staticmethod
    def _enclosing_function_named(
        name: str,
        file_path: str,
        functions: FunctionIndex,
        inner: Sequence[FunctionNode],
    ) -> Optional[FunctionNode]:
        """The one function called ``name`` in ``file_path`` enclosing every ``inner`` function."""
        matches = [
            entry.node
            for entry in functions.named(file_path, name)
            if all(encloses(entry.node, function) for function in inner)
        ]
        return matches[0] if len(matches) == 1 else None

    def _deepest_common_ancestry(
        self, anc1: Optional[List[str]], anc2: Optional[List[str]]
    ) -> Optional[str]:
        """Return deepest shared symbol in two ancestry chains."""

        if not anc1 or not anc2:
            return None

        dce: Optional[str] = None
        for left, right in zip(anc1, anc2):
            if left == right:
                dce = left
            else:
                break
        return dce

    def _per_block(self, name: str, compute: Callable[[], T], *, site: Optional[BlockSite]) -> T:
        """Compute an immutable result about the block at ``site`` once per analysis.

        ``compute`` must be a function of the site alone: of the block's
        module, function and position (see ``BlockSite``). The cache holds
        results of every analysis under one name each; the result type
        follows the ``compute`` of the name asked for. A block without a
        site is computed afresh.
        """
        if site is None:
            return compute()
        key = PerBlockKey(name, site)
        if key in self._per_block_cache:
            return cast(T, self._per_block_cache[key])
        return cast(T, self._per_block_cache.put(key, compute()))

    def _frame_ownership(
        self, function: FunctionNode, nodes: Sequence[ast.stmt], *, site: Optional[BlockSite]
    ) -> FrameOwnership:
        """Immutable caller/block ownership facts once per original block site."""
        return self._per_block(
            "frame_ownership", lambda: frame_ownership(function, nodes), site=site
        )

    def _argument_handoff_plan(
        self,
        function: FunctionNode,
        nodes: Sequence[ast.stmt],
        analyzer: ScopeAnalyzer,
        call_node: ast.stmt,
        helper_ast: ast.FunctionDef,
    ) -> Optional[ArgumentHandoff]:
        """Certify the current site, sharing only exact immutable ownership results."""
        return argument_handoff_plan(
            function,
            nodes,
            analyzer,
            call_node,
            helper_ast,
            memo=self._argument_handoff_memo,
            source_digest=self._module_digest(function),
        )

    def _by_value_names(
        self,
        function: FunctionNode,
        nodes: Sequence[ast.stmt],
        analyzer: ScopeAnalyzer,
        available: AbstractSet[str],
    ) -> FunctionSymbols:
        """Names bound at the call whose lookup can move across the helper's effects.

        A callee can write a cell of this function or resume the frame that owns
        a free variable. Only plain locals belong exclusively to this frame.
        Relaxed mode also assumes stable module functions, classes and imports.
        """
        module = analyzer.analyzed_tree
        if not isinstance(module, ast.Module):
            return FunctionSymbols()
        site = expression_site(nodes)
        scope = site.compiler_scope if site is not None else None
        symbols = analyzer.function_symbols(scope or (function.name, function.lineno))
        owner = function_mangling_classes(module).get(function)
        module_names: FrozenSet[str] = frozenset()
        if not self.strict:
            module_names = (symbols.globals & stable_module_names(module)).difference(
                mangled(name, owner) for name in comprehension_locals(nodes)
            )

        def available_spellings(names: FrozenSet[str]) -> FrozenSet[str]:
            if owner is None:
                return names & available
            return frozenset(name for name in available if mangled(name, owner) in names)

        return FunctionSymbols(
            available_spellings(symbols.plain_locals), available_spellings(module_names)
        )

    def _value_policy(
        self,
        sites: Sequence[Tuple[FunctionNode, Sequence[ast.stmt], ScopeAnalyzer, AbstractSet[str]]],
        renames: Sequence[Mapping[str, str]],
    ) -> ValuePolicy:
        """What this mode lets the inlining pass assume about a helper's ``sites``.

        Each site gives its function, block, analyzer and the names its call
        resolves. A name is passed by value wherever the helper used it only
        if no callee can rebind it meanwhile (``_by_value_names``).
        The same per-site proof limits external reads before a moved expression.
        """
        by_value = tuple(
            self._by_value_names(function, nodes, analyzer, available)
            for function, nodes, analyzer, available in sites
        )
        # The helper of sites in one module stands in that module and reads
        # its names as they do.
        one_module = len({id(analyzer.analyzed_tree) for _, _, analyzer, _ in sites}) == 1
        certain = (
            frozenset.intersection(*(site.globals for site in by_value))
            if by_value
            else frozenset()
        )
        if not one_module:
            # A shared helper retains only builtin spellings; other module
            # names may be absent from its host. Explicit parameterization
            # preserves the builtin lookup at each caller instead.
            certain = certain & BUILTIN_NAMES if not self.parameterize_builtins else frozenset()
        return ValuePolicy(
            any_result=not self.strict,
            plain_values=not self.strict,
            by_value_names=tuple(site.plain_locals | site.globals for site in by_value),
            renames=tuple(renames),
            certain_names=certain,
        )

    def _own_scope_locals(
        self, function: FunctionNode, site: Optional[BlockSite]
    ) -> FrozenSet[str]:
        """``own_scope_locals(function)``, computed once per block site of an analysis.

        Every call site of every pair asks, 12,202 times for fifty functions
        on the similar-blocks benchmark. The answer reads the function's own
        code and nothing around it, which the site's module digest and the
        function's position fix, so the block's site holds everything it
        depends on; the site's block position only divides the reuse by the
        blocks of each function.
        """
        local: FrozenSet[str] = self._per_block(
            "own_scope_locals", lambda: own_scope_locals(function), site=site
        )
        return local

    def _moves_only_binding(
        self,
        function: FunctionNode,
        block: Sequence[ast.stmt],
        rebound_by_call: Iterable[str],
        *,
        site: Optional[BlockSite],
    ) -> FrozenSet[str]:
        """The names whose scope in ``function`` moving ``block`` would change.

        These are the names only the block makes local that the function's
        other code reads (``scope_moving_names``), less those the call that
        replaces the block assigns, which stay local to the function. The
        first part is the site's alone and is computed once per site.
        """
        moving: FrozenSet[str] = self._per_block(
            "scope_moving_names", lambda: scope_moving_names(function, block), site=site
        )
        return moving - frozenset(rebound_by_call)

    def _build_block_binding_snapshot(
        self,
        func: FunctionNode,
        block_nodes: Sequence[ast.stmt],
        block_range: Tuple[int, int],
        reassignments: Dict[int, bool],
        *,
        site: Optional[BlockSite],
    ) -> BlockBindingSnapshot:
        """Binding statistics for a block, computed once per block site.

        What is bound before and after the block depends on where it stands
        in the function, so the snapshot is its site's, not its structure's.
        """
        snapshot: BlockBindingSnapshot = self._per_block(
            "snapshot",
            lambda: self._compute_block_binding_snapshot(
                func, block_nodes, block_range, reassignments
            ),
            site=site,
        )
        return snapshot

    def _compute_block_binding_snapshot(
        self,
        func: FunctionNode,
        block_nodes: Sequence[ast.stmt],
        block_range: Tuple[int, int],
        reassignments: Dict[int, bool],
    ) -> BlockBindingSnapshot:
        """Aggregate binding stats for a block."""

        if is_expression_block(block_nodes):
            # An expression candidate binds nothing in its function: it holds
            # no assignment expression, and a comprehension's targets and a
            # lambda's parameters are their own.
            bound_in_block: Set[str] = set()
            reassigned_in_block: Set[str] = set()
        else:
            bound_in_block, reassigned_in_block = _collect_block_binding_stats(
                block_nodes, reassignments
            )

        first, last = block_nodes[0], block_nodes[-1]
        start = (first.lineno, first.col_offset)
        end = (last.end_lineno or last.lineno, last.end_col_offset or last.col_offset)
        bindings = memoized_per_node(_POSITIONED_BINDINGS, func, _positioned_bindings)
        initial = [
            (binding.name, position)
            for binding, position in bindings
            if not binding.reads_first and not reassignments.get(binding.node_id, False)
        ]
        # An enclosing compound statement starts before its child block, but
        # bindings inside that block do not. Compare actual binding positions,
        # including columns for multiple statements on one source line.
        bound_before_block = {name for name, position in initial if position < start}
        bound_before_block.update(self._collect_parameter_names(func))
        bound_after_block = {name for name, position in initial if position >= end}

        initially_bound = bound_in_block - bound_before_block

        return BlockBindingSnapshot(
            bound_in_block=bound_in_block,
            reassigned_in_block=reassigned_in_block,
            bound_before_block=bound_before_block,
            bound_after_block=bound_after_block,
            initially_bound=initially_bound,
        )

    def _find_return_variables(
        self,
        func: FunctionNode,
        block_range: Tuple[int, int],
        initially_bound: Set[str],
        block: Sequence[ast.stmt] = (),
        *,
        module: Optional[ast.AST] = None,
        resource_imports: Optional[ResourceImports] = None,
        debug_label: Optional[str] = None,
    ) -> Set[str]:
        """The newly bound variables the helper must return.

        A name later code reads, and in strict mode, when the function goes
        on after the block, a name bound to an object whose lifetime that
        later code could observe (see ``lifetime_bound_names``): the original
        kept it until the function returned, and a helper would drop it on
        its own return. Relaxed mode assumes no program observes that
        (docs/design/DECISIONS.md, "Relaxed mode is the default; strict mode keeps
        exact lifetimes"), except for a local bound to a resource whose
        finalizer destroys what the program can still reach (see
        ``resource_guard``); ``module`` is the block's parsed module, whose
        imports say which calls construct one.
        """

        if not initially_bound:
            return set()

        result: Set[str] = set()
        debug_enabled = debugging(VALIDATION)
        if block and not self._is_value_producing(block):
            # Keeping caller ownership also matters at the end of a nested
            # suite, before its enclosing manager/finally cleanup executes.
            if self.strict:
                result |= lifetime_bound_names(block, initially_bound)
            else:
                result |= resource_bound_names(block, module, resource_imports) & initially_bound

        for usage in return_statement_usages(
            self, func, self._used_names, _end_position(block, block_range)
        ):
            uses = set(usage.names)
            if debug_enabled and debug_label:
                VALIDATION.debug(f"  {debug_label}: stmt@{usage.lineno} ({usage.kind}) uses {uses}")

            overlap = uses & initially_bound
            if overlap:
                result.update(overlap)
                if debug_enabled and debug_label:
                    VALIDATION.debug(
                        f"    RETURN NEEDED ({debug_label}): Variable(s) {overlap} will be returned from extracted function"
                    )

        if debug_enabled and debug_label and result:
            VALIDATION.debug(f"{debug_label} requires returning: {result}")

        return result

    def _global_nonlocal_declarations(
        self,
        pair: CodeBlockPair,
        functions: Tuple[FunctionNode, FunctionNode],
        free_vars: Set[str],
    ) -> Optional[Tuple[Set[str], Set[str], Set[str]]]:
        """Names the helper must declare global/nonlocal, and free_vars pruned of them.

        A name the block binds that its function declares ``global`` or
        ``nonlocal`` is bound there, not locally, so the helper must declare
        it too, whatever construct binds it: an assignment, a tuple target,
        an import, a walrus, a ``match`` capture. A free variable declared so
        cannot also be a parameter (``SyntaxError: name 'x' is parameter and
        global``) and is left a free reference. Both sites' functions are
        read, and one helper serves both only where they declare alike every
        name the blocks mention: a declaration in the helper makes the name
        global at every site. None where they differ.
        Returns (globals_to_declare, nonlocals_to_declare, pruned_free_vars).
        """
        blocks = (pair.block1_nodes, pair.block2_nodes)
        mentioned = identifiers((*blocks[0], *blocks[1]))
        first = helper_declarations(functions[0], pair.scope_analyzer1, mentioned)
        if first is None or first != helper_declarations(
            functions[1], pair.scope_analyzer2, mentioned
        ):
            return None
        global_vars, nonlocal_vars = first
        if not global_vars and not nonlocal_vars:
            return set(), set(), free_vars
        in_blocks = code_names([*blocks[0], *blocks[1]])
        bound = set(in_blocks.bound)
        globals_to_declare = (bound & global_vars) - in_blocks.declared_global
        nonlocals_to_declare = (bound & nonlocal_vars) - in_blocks.declared_nonlocal
        # Leave the declared free variables free, so the helper references the
        # outer binding rather than shadowing it with a parameter.
        return globals_to_declare, nonlocals_to_declare, free_vars - (global_vars | nonlocal_vars)

    @staticmethod
    def _reserve_augassign_params(pair: CodeBlockPair, substitution: Substitution) -> Set[str]:
        """Keep augmented-assignment targets free variables rather than parameters.

        ``total += x`` reads ``total`` before writing it, so it must stay a
        parameter even when unification matched it as a substitutable expression.
        Removes those parameters from the substitution and records, per block, the
        name each maps to (for call generation). Returns the target names.
        """
        aug_finder = AugAssignFinder()
        for node in pair.block1_nodes:
            aug_finder.visit(node)
        aug_assign_vars = aug_finder.aug_assign_targets

        aug_assign_param_mappings: Dict[str, Dict[int, str]] = {}
        params_to_remove = []
        for param_name, exprs in list(substitution.param_expressions.items()):
            for block_idx, expr in exprs:
                if block_idx == 0 and isinstance(expr, ast.Name) and expr.id in aug_assign_vars:
                    if param_name not in aug_assign_param_mappings:
                        aug_assign_param_mappings[param_name] = {}
                    aug_assign_param_mappings[param_name][block_idx] = expr.id
            if 0 in aug_assign_param_mappings.get(param_name, {}):
                params_to_remove.append(param_name)

        aug_mappings = substitution.aug_assign_mappings
        for param_name, block_mappings in aug_assign_param_mappings.items():
            if 0 in block_mappings:
                aug_mappings[block_mappings[0]] = block_mappings

        for param_name in params_to_remove:
            del substitution.param_expressions[param_name]
        return aug_assign_vars

    @staticmethod
    def _working_free_vars(
        substitution: Substitution, aug_assign_vars: Set[str], free_vars1: Set[str]
    ) -> Set[str]:
        """Block1's free variables minus the ones now carried as parameters.

        A variable that became a parameter is no longer free, except an
        augmented-assignment target, which stays free so it is passed in and out.
        """
        parameterized_vars = set()
        for param_name, exprs in substitution.param_expressions.items():
            for block_idx, expr in exprs:
                if block_idx == 0 and isinstance(expr, ast.Name) and expr.id not in aug_assign_vars:
                    parameterized_vars.add(expr.id)
        return set(free_vars1) - parameterized_vars

    def _rebound_external_names(
        self,
        func: FunctionNode,
        nodes: Sequence[ast.stmt],
        analyzer: ScopeAnalyzer,
        site: Optional[BlockSite],
    ) -> FrozenSet[str]:
        """``rebound_external_names`` of the block, computed once per block site.

        The answer reads the scopes enclosing the function and the module's
        hazards: the same nested function under an enclosing function that
        rebinds the name it reads has another answer.
        """
        return self._per_block(
            "rebound_external_names",
            lambda: rebound_external_names(analyzer, func, nodes),
            site=site,
        )

    def _rejects_module_data_lookup(
        self,
        pair: CodeBlockPair,
        analyzer1: Optional[ScopeAnalyzer],
        analyzer2: Optional[ScopeAnalyzer],
        deferred: AbstractSet[str] = frozenset(),
    ) -> bool:
        """True when a block reads a module-level name that a callback could rebind.

        Module data can be rebound between two reads; passing it as a helper
        argument snapshots the value. A name in ``deferred`` is exempt: the
        helper keeps it as a bare reference and reads it where the block did.
        """
        for block, block_analyzer in (
            (pair.block1_nodes, analyzer1),
            (pair.block2_nodes, analyzer2),
        ):
            if block_analyzer is None or block_analyzer.root_scope is None:
                continue
            for statement in block:
                for node in ast.walk(statement):
                    if not isinstance(node, ast.Name) or not isinstance(node.ctx, ast.Load):
                        continue
                    if node.id in deferred:
                        continue
                    binding = block_analyzer.identifier_bindings.get(
                        node
                    ) or block_analyzer.root_scope.bindings.get(node.id)
                    if (
                        binding is not None
                        and binding.scope_id == block_analyzer.root_scope.scope_id
                        and isinstance(
                            binding.node, (ast.Assign, ast.AnnAssign, ast.AugAssign, ast.Name)
                        )
                    ):
                        self._debug_reject(RejectReason.MODULE_DATA_LOOKUP, pair)
                        return True
        return False

    def _trivial_helper_reason(self, func: ast.FunctionDef) -> Optional[RejectReason]:
        """Why the rendered helper shares too little to be extracted; None when it shares logic.

        The one place a helper is declined for being trivial:

        - one that computes nothing (``_helper_computes_nothing``) shares only
          its sites' ``return``, as blocks that each return a name they were
          given always did, and is declined whatever ``skip_trivial_helpers``
          says (``trivial_return_blocks``);
        - one whose only computation is calling helpers this tool generated
          shares nothing the user wrote, and is declined whatever the setting
          too;
        - one that only forwards, renames or unpacks shares a name and no
          logic, and is declined unless ``skip_trivial_helpers`` is off.
        """
        if self._helper_computes_nothing(func):
            return RejectReason.TRIVIAL_RETURN_BLOCKS
        if self._helper_only_calls_generated_helpers(func) or (
            self.skip_trivial_helpers and self._helper_is_trivial_forwarding(func)
        ):
            return RejectReason.TRIVIAL_FORWARDING_HELPER
        return None

    @staticmethod
    def _helper_computes_nothing(func: ast.FunctionDef) -> bool:
        """Whether the helper would run none of its sites' operations: it hands back what it gets.

        Its one statement, beside ``global`` and ``nonlocal`` declarations,
        returns nothing, or returns or evaluates what ``_hands_back`` accepts:
        names, literals, tuples of them, and the thunks the sites pass, which
        are their own code. Two ``return`` statements whose whole expressions
        differ unify this way, as rich's ``Tag.markup`` and
        ``MofNCompleteColumn.render`` did into ``return __param_0``; each site
        then passes its own expression to be handed back. A body that binds
        names first is ``_helper_only_renames``'s, which the setting governs.
        """
        body = [
            statement
            for statement in func.body
            if not isinstance(statement, (ast.Global, ast.Nonlocal))
        ]
        if len(body) != 1:
            return False
        statement = body[0]
        thunks = frozenset(
            argument.arg
            for argument in (*func.args.posonlyargs, *func.args.args)
            if argument.arg.startswith(GENERATED_PARAMETER_PREFIX)
        )
        if isinstance(statement, ast.Return):
            return statement.value is None or _hands_back(statement.value, thunks)
        return isinstance(statement, ast.Expr) and _hands_back(statement.value, thunks)

    @staticmethod
    def _helper_is_trivial_forwarding(func: ast.FunctionDef) -> bool:
        """Whether the helper body is a single forwarding statement with no logic.

        A lone ``raise``, a ``return`` of a single call, or a bare call expression
        just forwards to something else, so extracting it trades a readable inline
        statement for an indirection. Size is not the signal -- a passthrough that
        forwards many arguments is verbose yet worthless -- so this matches on
        structure. Anything with real computation or more than one statement is
        left for the ordinary gates.
        """
        body = [
            statement
            for statement in func.body
            if not isinstance(statement, (ast.Global, ast.Nonlocal))
        ]
        if BlockAnalysis._helper_only_renames(body):
            return True
        if len(body) == 2:
            # ``name = call(...)`` then ``return name``, or ``a, b = call(...)``
            # then ``return (b, a)``, forwards just as a lone ``return call(...)``
            # does: the results go back as they came, in whatever order. Left
            # unfiltered, two such helpers pair with each other and extract a
            # third, without end (h2 under Black, whose wrapping of the call
            # took the body over the line minimum; sqlglot, whose call sites
            # each unpacked a helper's tuple in their own order, so that every
            # new helper returned the previous one's permuted).
            first, second = body
            if not (
                isinstance(first, ast.Assign)
                and len(first.targets) == 1
                and isinstance(_awaited(first.value), ast.Call)
                and isinstance(second, ast.Return)
                and second.value is not None
            ):
                return False
            return BlockAnalysis._repacks_names(first.targets[0], second.value)
        if len(body) != 1:
            return False
        statement = body[0]
        if isinstance(statement, ast.Raise):
            return True
        # ``await call(...)`` forwards just as ``call(...)`` does.
        if isinstance(statement, ast.Return) and isinstance(_awaited(statement.value), ast.Call):
            return True
        if isinstance(statement, ast.Expr) and isinstance(_awaited(statement.value), ast.Call):
            return True
        return False

    @staticmethod
    def _helper_only_renames(body: Sequence[ast.stmt]) -> bool:
        """Whether the body computes nothing: it binds names to parameters or
        literals and returns some of them.

        Such a helper turns ``a = 0; b = x`` into a call that unpacks a tuple,
        which is longer and says less (pycodestyle's initialization blocks
        once returned variables became extractable). A body with any call,
        operator, attribute, subscript, or compound statement is not this.
        """
        if not body:
            return False

        def is_plain(value: ast.expr) -> bool:
            if isinstance(value, (ast.Name, ast.Constant)):
                return True
            if isinstance(value, ast.Tuple):
                return all(is_plain(element) for element in value.elts)
            return False

        statements = list(body)
        if isinstance(statements[-1], ast.Return):
            returned = statements[-1].value
            if returned is not None and not is_plain(returned):
                return False
            statements = statements[:-1]
        if not statements:
            return False
        for statement in statements:
            if isinstance(statement, ast.Assign):
                if not is_plain(statement.value) or not all(
                    isinstance(target, (ast.Name, ast.Tuple)) for target in statement.targets
                ):
                    return False
            elif isinstance(statement, ast.AnnAssign):
                if statement.value is None or not is_plain(statement.value):
                    return False
            else:
                return False
        return True

    @staticmethod
    def _repacks_names(target: ast.expr, returned: ast.expr) -> bool:
        """Whether ``returned`` is only names ``target`` binds: one of them, or a tuple or list.

        Their order does not matter, nor does leaving some out: either way the
        helper returns nothing the call did not. A starred target builds a
        list, which is something of its own.
        """
        bound = _plain_names(target)
        given = _plain_names(returned)
        return bound is not None and given is not None and set(given) <= set(bound)

    @staticmethod
    def _helper_only_calls_generated_helpers(func: ast.FunctionDef) -> bool:
        """Whether all the helper would compute is calls of helpers this tool generated.

        Each statement binds, returns or evaluates such calls, evaluates a
        thunk the call site passes, or re-packs what they return, and every
        argument is a name, a literal, a thunk, or another such call. The
        blocks it came from differ only in what they pass to an earlier
        helper, which already holds everything they share that the user
        wrote, so this helper would share nothing, and its call sites would
        have the same shape again. Declining it is what makes the fixed point
        end: every other extraction replaces something the user wrote in at
        least two places, a computation or at least a statement, with one
        copy in a helper, and there is only so much of it; a call of a
        generated helper, and the thunks it is passed, are not the user's.
        So it is declined whatever ``skip_trivial_helpers`` says.
        """
        thunks = frozenset(
            argument.arg
            for argument in (*func.args.posonlyargs, *func.args.args)
            if argument.arg.startswith(GENERATED_PARAMETER_PREFIX)
        )
        values: List[ast.expr] = []
        for statement in func.body:
            if isinstance(statement, (ast.Global, ast.Nonlocal)):
                continue
            if isinstance(statement, ast.Assign):
                if any(_plain_names(target) is None for target in statement.targets):
                    return False
                values.append(statement.value)
            elif isinstance(statement, (ast.Return, ast.Expr)):
                if statement.value is not None:
                    values.append(statement.value)
            else:
                return False
        return any(
            _calls_generated_helper(node) for value in values for node in ast.walk(value)
        ) and all(_is_plumbing(value, thunks) for value in values)


def _plain_names(node: ast.expr) -> Optional[List[str]]:
    """The names ``node`` spells when it is a name or a tuple or list of them, nested or not."""
    if isinstance(node, ast.Name):
        return [node.id]
    if isinstance(node, (ast.Tuple, ast.List)):
        names: List[str] = []
        for element in node.elts:
            inner = _plain_names(element)
            if inner is None:
                return None
            names.extend(inner)
        return names
    return None


def _hands_back(node: ast.expr, thunks: AbstractSet[str]) -> bool:
    """Whether evaluating ``node`` runs none of the helper's own operations.

    A name, a literal, a tuple of such values, or a call without arguments of
    one of ``thunks``, the helper's own parameters, which evaluates code of
    the call site's. Unpacking a starred value iterates it, and a list display
    makes a new list, so neither is among them.
    """
    if isinstance(node, (ast.Name, ast.Constant)):
        return True
    if isinstance(node, ast.Tuple):
        return all(_hands_back(element, thunks) for element in node.elts)
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in thunks
        and not node.args
        and not node.keywords
    )


def _calls_generated_helper(node: ast.AST) -> bool:
    """Whether ``node`` is a call of a helper this tool generated, bare or through a receiver."""
    if not isinstance(node, ast.Call):
        return False
    callee = node.func
    if isinstance(callee, ast.Name):
        return is_generated_helper_name(callee.id)
    return (
        isinstance(callee, ast.Attribute)
        and isinstance(callee.value, ast.Name)
        and is_generated_helper_name(callee.attr)
    )


def _is_plumbing(node: ast.expr, thunks: AbstractSet[str]) -> bool:
    """Whether ``node`` computes nothing of its own: it only moves values between calls.

    A name, a literal, a tuple of such values or a starred one; a lambda that
    takes nothing and returns such a value (the extractor's ``lambda:
    __param_0()`` forwarding a thunk); or a call, with such arguments, of a
    generated helper or of one of ``thunks``, the helper's own parameters,
    which evaluates code of the call site's. A list display is not among
    them: it makes a new list each time.
    """
    if isinstance(node, (ast.Name, ast.Constant)):
        return True
    if isinstance(node, ast.Tuple):
        return all(_is_plumbing(element, thunks) for element in node.elts)
    if isinstance(node, ast.Starred):
        return _is_plumbing(node.value, thunks)
    if isinstance(node, ast.Lambda):
        arguments = node.args
        return (
            not (arguments.posonlyargs or arguments.args or arguments.kwonlyargs)
            and arguments.vararg is None
            and arguments.kwarg is None
            and _is_plumbing(node.body, thunks)
        )
    if isinstance(node, ast.Call) and (
        _calls_generated_helper(node)
        or (isinstance(node.func, ast.Name) and node.func.id in thunks)
    ):
        return all(_is_plumbing(argument, thunks) for argument in node.args) and all(
            _is_plumbing(keyword.value, thunks) for keyword in node.keywords
        )
    return False


def _end_position(block: Sequence[ast.stmt], block_range: Tuple[int, int]) -> Tuple[int, int]:
    """Where the block ends, as a (line, column) pair: its last statement's end.

    Given only the block's lines, the start of the line after its last one.
    """
    last = block[-1] if block else None
    if last is not None and last.end_lineno is not None and last.end_col_offset is not None:
        return (last.end_lineno, last.end_col_offset)
    return (block_range[1] + 1, 0)
