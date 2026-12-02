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

"""Conservative guards for extractions that change execution context.

Suspension and zero-argument ``super``, external names another function may
rebind while the block runs, nested scopes and loop control that cross the
block boundary, names the block unbinds or
declares ``global``/``nonlocal``, arguments that cannot be evaluated eagerly,
and the names a block resolves at module scope, which a same-module helper
may read bare.
"""

from __future__ import annotations

import ast
import builtins
import sys
from itertools import chain
from typing import (
    Callable,
    Dict,
    Optional,
    AbstractSet,
    TYPE_CHECKING,
    FrozenSet,
    Iterable,
    Iterator,
    List,
    Mapping,
    Sequence,
    Set,
    Tuple,
    Union,
    cast,
)
from dataclasses import dataclass
from weakref import WeakKeyDictionary

from .defaults import DEFAULT_STRICT
from .binding_detector import BindingDetector
from .builtins import BUILTIN_NAMES, PYTHON_BUILTINS
from .class_private import (
    function_mangling_classes,
    is_class_private,
    mangled,
    mangling_classes,
    rewritten_identifiers,
)
from .expression_sites import comprehension_locals, expression_site, is_expression_block
from .definite_assignment import (
    definitely_bound_in_header,
    definitely_bound_after,
    definitely_bound_before,
    locally_bound_names,
)
from .lexical_scopes import (
    comprehension_results,
    comprehension_targets,
    free_reads,
    nested_scope_names,
)
from .function_scope import function_names
from .parameters import fresh_parameter_name
from .models import FunctionNode
from .module_bindings import global_bindings
from .bounded_cache import BoundedCache, memoizing
from ..analysis_sources import ParserConfiguration, parser_configuration, parsing_is_pure
from .scope_analyzer import ScopeAnalyzer, _postpones_annotations, type_parameter_names
from .parameters import parameter_names
from .statement_facts import (
    bindings_of,
    import_binding_names,
    loaded_names,
    memoized_per_node,
    pattern_capture_names,
)
from .structural_memo import structural_id
from .visitors import (
    FreeNameCollector,
    OwnScopeVisitor,
    annotation_expressions,
    evaluated_before_definition,
    type_parameter_expressions,
)

if TYPE_CHECKING:
    from .substitution import Substitution


_PRIVATE_NAME_USE: BoundedCache[str, bool] = BoundedCache(65_536)
"""Whether nodes use a class-private name, by structural id.

Asked of every function that hosts a clustered site, once per proposal
that clusters into it; the answer depends only on the names the nodes
spell, which their structure holds. Per process; the workers fork after
parsing and each keeps its own copy.
"""


def uses_class_private_names(nodes: Iterable[ast.AST]) -> bool:
    """Whether moving these nodes to a different class changes name mangling."""
    block = tuple(nodes)
    key = structural_id(block)
    cached = _PRIVATE_NAME_USE.get(key)
    if cached is None:
        cached = _PRIVATE_NAME_USE.put(key, _uses_class_private_names(block))
    return cached


def _uses_class_private_names(nodes: Sequence[ast.AST]) -> bool:
    """Whether the nodes spell a class-private name anywhere the class's mangling rewrites one.

    Every such position counts (``rewritten_identifiers``): a parameter
    ``__p`` is stored as ``_A__p`` in ``class A`` while a keyword ``__p=``
    is passed as written, so ``(lambda __p=0: 7)(__p=y)`` raises in a method
    and returns 7 in a module-level helper.
    """
    return any(
        is_class_private(name)
        for statement in nodes
        for node in ast.walk(statement)
        for name in rewritten_identifiers(node)
    )


def nested_bindings_escape(function: FunctionNode, nodes: Iterable[ast.AST]) -> bool:
    """Reject nested extraction whose local writes are observable outside it.

    The engine's return-variable analysis covers top-level statement slices.
    A loop/branch body needs control-flow liveness, including reads on the next
    loop iteration. Until that analysis exists, require its bindings to remain
    entirely inside the extracted block. Attribute/subscript mutations do not
    rebind their base objects and are not counted as local writes.
    """
    block = tuple(nodes)
    if all(node in function.body for node in block):
        return False
    if is_expression_block(block):
        # An expression candidate holds no assignment expression, and the
        # targets of its comprehensions and lambdas are theirs alone.
        return False
    extracted = {child for statement in block for child in ast.walk(statement)}
    detector = BindingDetector()
    for statement in block:
        detector.visit(statement)
    bound = {binding.name for binding in detector.bindings}
    # Deletion changes the original local binding too, and is not a binding
    # construct reported by BindingDetector. Store contexts also conservatively
    # include declarations that do not initialize a value.
    bound.update(
        node.id
        for node in extracted
        if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del))
    )
    if not bound:
        return False
    for node in ast.walk(function):
        if node in extracted:
            continue
        if (
            isinstance(node, ast.Name)
            and isinstance(node.ctx, (ast.Load, ast.Del))
            and node.id in bound
        ):
            return True
        if (
            isinstance(node, ast.AugAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id in bound
        ):
            return True
    return False


UNKNOWABLE_HAZARD = "*"
"""Stands for every external name when the module's scopes cannot be trusted."""


def rebound_external_names(
    analyzer: ScopeAnalyzer,
    function: FunctionNode,
    nodes: Iterable[ast.AST],
) -> FrozenSet[str]:
    """The external names the block reads that another function may rebind meanwhile.

    Passing such a name to the helper snapshots it before the block's later
    reads; a helper that reads it bare, where the block did, sees the
    rebinding as the block did. Explicit global/nonlocal declarations
    identify the bindings another function can update. An unresolved nonlocal
    binding makes that identification unreliable, and a function the analyzer
    could not place is ``UNKNOWABLE_HAZARD``. Reflective namespace mutation and
    opaque mutation from outside the module are not modeled.
    """
    scope = analyzer.node_scopes.get(function)
    root = analyzer.root_scope
    if scope is None or root is None:
        return frozenset({UNKNOWABLE_HAZARD})
    hazards = analyzer.external_binding_hazards
    if hazards is None:
        return frozenset({UNKNOWABLE_HAZARD})
    rebound = hazards.rebound
    unreliable = hazards.unresolved_nonlocal
    found: Set[str] = set()
    for statement in nodes:
        for node in ast.walk(statement):
            if not isinstance(node, ast.Name) or not isinstance(node.ctx, ast.Load):
                continue
            binding = scope.lookup(node.id)
            if binding is None:
                if unreliable or (root.scope_id, node.id) in rebound:
                    found.add(node.id)
                continue
            # A local captured by a nested function is a mutable cell too.
            # Passing it to the helper snapshots it before that function runs.
            if (binding.scope_id, node.id) in rebound:
                found.add(node.id)
            elif binding.scope_id != scope.scope_id and unreliable:
                found.add(node.id)
    return frozenset(found)


def snapshots_rebound_external_names(
    analyzer: ScopeAnalyzer,
    function: FunctionNode,
    nodes: Iterable[ast.AST],
    deferred: AbstractSet[str] = frozenset(),
) -> bool:
    """Whether passing the block's external names would snapshot a rebinding hazard.

    Names in ``deferred`` are read bare by the helper and are no hazard.
    """
    return bool(rebound_external_names(analyzer, function, nodes) - deferred)


def _has_comprehension_assignment(nodes: Iterable[ast.AST]) -> bool:
    """Whether a comprehension writes a binding in its containing function.

    This requires return/liveness analysis across the comprehension boundary;
    until that is modeled, such a comprehension must remain in its caller.
    """
    return any(
        isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp))
        and any(isinstance(child, ast.NamedExpr) for child in ast.walk(node))
        for statement in nodes
        for node in ast.walk(statement)
    )


@dataclass(frozen=True)
class FrameAliases:
    """Module aliases through which zero-argument ``super`` can be called.

    Resolved from imports and assignments at any depth. A shadowing local
    with the same name is conservatively treated as the alias.
    """

    builtins_modules: FrozenSet[str] = frozenset()
    super_functions: FrozenSet[str] = frozenset()


NO_ALIASES = FrameAliases()
_FRAME_ALIASES: "WeakKeyDictionary[ast.AST, FrameAliases]" = WeakKeyDictionary()


def frame_aliases(module: Optional[ast.AST]) -> FrameAliases:
    """The module's aliases of ``super``, computed once per tree."""
    if module is None:
        return NO_ALIASES
    known = _FRAME_ALIASES.get(module)
    if known is not None:
        return known
    builtins_modules: Set[str] = set()
    super_functions: Set[str] = set()
    assignments: List[Union[ast.Assign, ast.AnnAssign]] = []
    for node in ast.walk(module):
        if isinstance(node, ast.Import):
            builtins_modules.update(
                alias.asname or alias.name for alias in node.names if alias.name == "builtins"
            )
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module == "builtins":
            super_functions.update(
                alias.asname or alias.name for alias in node.names if alias.name == "super"
            )
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            assignments.append(node)
    # An assignment can alias another alias; take the closure of these names.
    grew = True
    while grew:
        grew = False
        for node in assignments:
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if len(targets) != 1 or not isinstance(targets[0], ast.Name):
                continue
            aliased = targets[0].id
            value = node.value
            if isinstance(value, ast.Name):
                super_alias = value.id == "super" or value.id in super_functions
            elif isinstance(value, ast.Attribute) and isinstance(value.value, ast.Name):
                super_alias = value.value.id in builtins_modules and value.attr == "super"
            else:
                continue
            if super_alias and aliased not in super_functions:
                super_functions.add(aliased)
                grew = True
    result = FrameAliases(frozenset(builtins_modules), frozenset(super_functions))
    _FRAME_ALIASES[module] = result
    return result


def requires_original_frame(nodes: Iterable[ast.AST], aliases: FrameAliases = NO_ALIASES) -> bool:
    """Reject control flow, ``yield`` and aliased ``super`` that cannot move.

    Generator delegation needs a separate transformation preserving send/throw
    and return values (``holds_yield``). A block that awaits moves into an
    ``async def`` helper that its site awaits, and is not refused here. An aliased zero-argument ``super`` needs the original
    class cell and receiver. Reflection is outside the preservation contract.
    Each statement's verdict is memoized: it is a property of that statement
    and its module alone, and a statement belongs to every block that spans it.
    """
    return any(
        memoized_per_node(
            _FRAME_SENSITIVE,
            statement,
            lambda item: _statement_requires_original_frame(item, aliases),
        )
        for statement in nodes
    )


def block_requires_original_frame(
    analyzer: "ScopeAnalyzer", function: FunctionNode, nodes: Sequence[ast.stmt]
) -> bool:
    """``requires_original_frame`` with the module's aliases resolved (the guard-memo form).

    A block that needs its class body (``needs_class_body``) counts too when
    its function's ``super()`` could mean something else in a helper of that
    class (``_super_differs_in_a_helper``): no home at all would keep it.
    """
    return (
        requires_original_frame(nodes, frame_aliases(analyzer.analyzed_tree))
        or (needs_class_body(nodes) and _super_differs_in_a_helper(function))
        or _returns_from_an_async_generator(function, nodes)
    )


def holds_yield(nodes: Iterable[ast.AST]) -> bool:
    """Whether the block holds ``yield`` or ``yield from``, which no helper of its own can share."""
    return any(
        isinstance(node, (ast.Yield, ast.YieldFrom))
        for statement in nodes
        for node in ast.walk(statement)
    )


def _returns_from_an_async_generator(function: FunctionNode, nodes: Sequence[ast.stmt]) -> bool:
    """A ``return`` in an async generator, whose call would be ``return await helper()``.

    An async generator's ``return`` takes no value, so the call that stands
    for a block that returns could not be written.
    """
    if not isinstance(function, ast.AsyncFunctionDef) or not any(
        isinstance(node, (ast.Yield, ast.YieldFrom))
        for statement in function.body
        for node in walk_own_scope(statement)
    ):
        return False
    return any(
        isinstance(node, ast.Return) for statement in nodes for node in walk_own_scope(statement)
    )


def needs_class_body(nodes: Iterable[ast.AST]) -> bool:
    """Whether moved code reads its class's ``__class__`` cell through ``super``.

    Zero-argument ``super()`` is ``super(__class__, first)``. ``__class__`` is
    the cell the compiler gives every function of a class body that loads
    the name ``super`` or ``__class__``, and ``first`` is the current value of
    the calling frame's first argument. A helper compiled in the same class
    body gets the same cell, and one reached as ``self.__extracted_func_0()``
    has the method's receiver first; a module-level function has no cell,
    and its ``super()`` raises ``RuntimeError``. Such code may therefore move
    only into a method helper of the class that holds it, and placement
    declines every other home (docs/design/DECISIONS.md, "A method helper lives in
    the class that holds both duplicates").

    A call of ``super`` with a leading positional argument names its class
    and object, reads no cell, and moves anywhere. Every other load of the
    name counts: a call that may pass nothing (``super(*args)``,
    ``super(**kwargs)``), and the bare value, which whatever receives it may
    call with nothing (``s = super; s()`` works only in a function of the
    class body). A nested function, lambda or comprehension in the code
    counts as well; its cell is the same class's in a same-class helper, and
    its own first argument moves with it, so each behaves as it did.
    """
    return any(
        memoized_per_node(_CLASS_BODY_NEEDED, statement, _statement_needs_class_body)
        for statement in nodes
    )


_CLASS_BODY_NEEDED: "WeakKeyDictionary[ast.AST, bool]" = WeakKeyDictionary()


def _statement_needs_class_body(statement: ast.AST) -> bool:
    explicit = {
        id(node.func)
        for node in ast.walk(statement)
        if isinstance(node, ast.Call) and not _may_pass_no_arguments(node)
    }
    return any(
        isinstance(node, ast.Name)
        and node.id == "super"
        and isinstance(node.ctx, ast.Load)
        and id(node) not in explicit
        for node in ast.walk(statement)
    )


def _may_pass_no_arguments(call: ast.Call) -> bool:
    """Whether ``call`` may pass no positional argument: none written, or a leading ``*iterable``."""
    return not call.args or isinstance(call.args[0], ast.Starred)


def _super_differs_in_a_helper(function: FunctionNode) -> bool:
    """Whether zero-argument ``super()`` in ``function`` could mean something else in a method helper.

    The helper's ``super()`` reads the helper's own cell and first
    parameter, the method's reads the method's. They agree only while the
    method's first positional parameter is the receiver that
    ``self.__extracted_func_0()`` passes: never rebound or deleted in the
    method, not even through a nested function's ``nonlocal``. The method
    must also leave ``__class__`` alone: one that binds it, takes it as a
    parameter, or declares it ``global`` or ``nonlocal`` has no cell, and its
    ``super()`` raises where a helper's would not. A function with no
    positional parameter has no receiver for ``super()`` to read either.
    """
    positional = [*function.args.posonlyargs, *function.args.args]
    if not positional:
        return True
    rebound = set(
        chain.from_iterable(
            bindings_of(statement, into_nested_scopes=False) for statement in function.body
        )
    )
    rebound.update(
        name
        for node in ast.walk(function)
        if isinstance(node, (ast.Global, ast.Nonlocal))
        for name in node.names
    )
    return positional[0].arg in rebound or "__class__" in rebound | set(
        parameter_names(function.args)
    )


def frame_read_outside_block(
    analyzer: "ScopeAnalyzer", function: FunctionNode, nodes: Sequence[ast.stmt]
) -> bool:
    """Whether moving a class-cell load can break an aliased ``super`` outside it.

    Loading ``super`` or ``__class__`` may be what gives the function its
    compiler-provided class cell. Moving that load into the helper removes
    the cell needed by an aliased zero-argument ``super`` left in the caller.
    """
    aliases = frame_aliases(analyzer.analyzed_tree)
    if not (aliases.super_functions or aliases.builtins_modules) or not _loads_class_cell_name(
        nodes
    ):
        return False
    inside = set(map(id, nodes))
    return any(
        isinstance(node, ast.Call) and _is_aliased_super_call(node, aliases)
        for statement in function.body
        for node in _walk_own_scope_outside(statement, inside)
    )


def _walk_own_scope_outside(node: ast.AST, excluded: AbstractSet[int]) -> Iterator[ast.AST]:
    """``walk_own_scope(node)`` without the nodes whose ids are ``excluded``, or anything in them.

    The rest of a compound statement that holds the block is still walked;
    an aliased ``super`` can precede or follow the extracted statements.
    """
    pending = [node]
    while pending:
        current = pending.pop()
        if id(current) in excluded:
            continue
        yield current
        if isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        pending.extend(ast.iter_child_nodes(current))


def _is_aliased_super_call(call: ast.Call, aliases: FrameAliases) -> bool:
    """``super()`` reached through another name, with possibly no arguments: ``s()``, ``bi.super()``.

    Like ``super()`` it reads the calling frame's ``__class__`` cell and
    first argument, but the compiler gives a function that cell only for
    loads of the names ``super`` and ``__class__`` in it; ``s()`` works in a
    method only while something else in the method loads one of them. A
    helper holding the call may lack the cell the method had, so the call
    requires its original frame. The name ``super`` itself is the case
    ``needs_class_body`` handles.
    """
    if not _may_pass_no_arguments(call):
        return False
    callee = call.func
    if isinstance(callee, ast.Name):
        return callee.id != "super" and callee.id in aliases.super_functions
    return (
        isinstance(callee, ast.Attribute)
        and callee.attr == "super"
        and isinstance(callee.value, ast.Name)
        and callee.value.id in aliases.builtins_modules
    )


def _loads_class_cell_name(nodes: Iterable[ast.AST]) -> bool:
    """Whether the nodes load ``super`` or ``__class__``, either of which gives a function its class cell."""
    return any(
        isinstance(node, ast.Name)
        and node.id in {"super", "__class__"}
        and isinstance(node.ctx, ast.Load)
        for statement in nodes
        for node in ast.walk(statement)
    )


_FRAME_SENSITIVE: "WeakKeyDictionary[ast.AST, bool]" = WeakKeyDictionary()


def _statement_requires_original_frame(statement: ast.AST, aliases: FrameAliases) -> bool:
    block = (statement,)
    if has_external_loop_control(block) or _has_comprehension_assignment(block):
        return True
    for node in ast.walk(statement):
        # ``await``, ``async for``, ``async with`` and async comprehensions
        # move into an ``async def`` helper that each site awaits
        # (``async_helpers``); a generator's ``yield`` cannot move.
        if isinstance(node, (ast.Yield, ast.YieldFrom)):
            return True
        if isinstance(node, ast.Call) and _is_aliased_super_call(node, aliases):
            return True
    return False


class _LoopControlVisitor(OwnScopeVisitor):
    def __init__(self) -> None:
        self.depth = 0
        self.external = False

    def visit_Break(self, node: ast.Break) -> None:
        if self.depth == 0:
            self.external = True

    def visit_Continue(self, node: ast.Continue) -> None:
        if self.depth == 0:
            self.external = True

    def _visit_loop(self, node: Union[ast.For, ast.AsyncFor, ast.While]) -> None:
        self.depth += 1
        for statement in node.body:
            self.visit(statement)
        self.depth -= 1
        # A loop's else-suite is outside that loop's break/continue scope.
        for statement in node.orelse:
            self.visit(statement)

    visit_For = _visit_loop
    visit_AsyncFor = _visit_loop
    visit_While = _visit_loop

    def _nested_class(self, node: ast.ClassDef) -> None:
        """A loop inside a nested class body is not the block's loop."""


def has_external_loop_control(nodes: Iterable[ast.AST]) -> bool:
    """Whether break/continue targets a loop outside the extraction boundary."""

    visitor = _LoopControlVisitor()
    for statement in nodes:
        visitor.visit(statement)
    return visitor.external


def bound_names(nodes: Iterable[ast.AST]) -> Set[str]:
    """Every name a node binds or unbinds, including inside nested scopes.

    This over-approximates scope: a nested function's local counts too. The
    guards below use it to decide whether a nested scope and the extracted
    block could share a binding, where over-approximation only rejects.
    """
    names: Set[str] = set()
    for statement in nodes:
        bound: FrozenSet[str] = memoized_per_node(_BOUND_NAMES, statement, _all_bindings_of)
        names.update(bound)
    return names


_BOUND_NAMES: "WeakKeyDictionary[ast.AST, FrozenSet[str]]" = WeakKeyDictionary()


def _all_bindings_of(statement: ast.AST) -> FrozenSet[str]:
    return bindings_of(statement, into_nested_scopes=True)


def _deleted_names(nodes: Iterable[ast.AST]) -> Set[str]:
    """Names a block unbinds: explicit ``del`` and implicit except-clause cleanup."""
    names: Set[str] = set()
    for statement in nodes:
        deleted: FrozenSet[str] = memoized_per_node(
            _DELETED_NAMES, statement, _statement_deleted_names
        )
        names.update(deleted)
    return names


_DELETED_NAMES: "WeakKeyDictionary[ast.AST, FrozenSet[str]]" = WeakKeyDictionary()


def _statement_deleted_names(statement: ast.AST) -> FrozenSet[str]:
    names: Set[str] = set()
    for node in ast.walk(statement):
        if isinstance(node, ast.Delete):
            for target in node.targets:
                names.update(
                    child.id
                    for child in ast.walk(target)
                    if isinstance(child, ast.Name) and isinstance(child.ctx, ast.Del)
                )
        elif isinstance(node, ast.ExceptHandler) and node.name:
            names.add(node.name)
    return frozenset(names)


def unbinds_external_name(
    function: FunctionNode,
    nodes: Iterable[ast.AST],
    bound_before: Set[str],
) -> bool:
    """Whether the block deletes a binding that outlives it.

    Deleting a helper parameter leaves the caller's variable bound; the
    original raised ``UnboundLocalError`` on the next read. ``except ... as e``
    deletes ``e`` when the handler exits, so it is a deletion too. Global and
    nonlocal names are rejected because the helper holds no such declaration.
    """
    deleted = _deleted_names(nodes)
    if not deleted:
        return False
    declared: Set[str] = set()
    for node in ast.walk(function):
        if isinstance(node, (ast.Global, ast.Nonlocal)):
            declared.update(node.names)
    return bool(deleted & (bound_before | declared))


_NESTED_SCOPE_TYPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.GeneratorExp)

_TYPE_ALIAS: Optional[type] = getattr(ast, "TypeAlias", None)
"""``type X = ...`` (Python 3.12+), whose value is evaluated lazily, like a lambda's body."""


def _lazily_read_names(node: ast.AST) -> Optional[FrozenSet[str]]:
    """The names ``node`` reads when something later asks, not where it stands, if it is such a scope.

    A function, lambda or generator reads its free names when it runs. A
    ``type`` statement's value and the bounds, constraints and defaults of
    PEP 695 type parameters are evaluated only when ``__value__``,
    ``__bound__`` or ``__default__`` is first read, and so is, from Python
    3.14, the annotation of a class attribute: each reads the variable's
    binding at that moment, a closure like any other. A class body and its
    bases run once, where the class stands, and are not.
    """
    if isinstance(node, _NESTED_SCOPE_TYPES):
        # Parameters, locals and comprehension targets belong to their own
        # scopes. Defaults and a comprehension's first iterable still read
        # the enclosing scope, even when they spell one of those binders.
        reads = free_reads(node)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            # PEP 695 bounds/defaults have their own annotation scope. They
            # remain lazy captures even when a regular parameter shadows
            # their spelling in the function body.
            own_type_parameters = type_parameter_names(node)
            reads.update(
                name
                for expression in type_parameter_expressions(node)
                for name in free_reads(expression)
                if name not in own_type_parameters
            )
        return frozenset(reads)
    if _TYPE_ALIAS is not None and isinstance(node, _TYPE_ALIAS):
        # Its own type parameters are bound in its annotation scope.
        return frozenset(loaded_names(node) - type_parameter_names(node))
    if isinstance(node, ast.ClassDef):
        lazy: List[ast.AST] = [*type_parameter_expressions(node)]
        lazy.extend(
            statement.annotation for statement in node.body if isinstance(statement, ast.AnnAssign)
        )
        return frozenset(name for expression in lazy for name in loaded_names(expression))
    return None


class _ScopeFacts:
    """Nested scopes and top-level bindings of one function, computed once.

    The closure guard below runs once per candidate block; walking the whole
    function each time made it quadratic in the function's size per block.
    """

    def __init__(self, function: FunctionNode) -> None:
        self.nested: Tuple[Tuple[ast.AST, FrozenSet[str]], ...] = tuple(
            (node, lazy)
            for node in ast.walk(function)
            if node is not function and (lazy := _lazily_read_names(node)) is not None
        )
        self.top_level: Tuple[Tuple[ast.stmt, FrozenSet[str]], ...] = tuple(
            (statement, frozenset(bound_names([statement]))) for statement in function.body
        )


_SCOPE_FACTS: "WeakKeyDictionary[ast.AST, _ScopeFacts]" = WeakKeyDictionary()


def _scope_facts(function: FunctionNode) -> _ScopeFacts:
    facts = _SCOPE_FACTS.get(function)
    if facts is None:
        facts = _ScopeFacts(function)
        _SCOPE_FACTS[function] = facts
    return facts


def nested_scopes_cross_block_boundary(function: FunctionNode, nodes: Iterable[ast.AST]) -> bool:
    """Reject extraction when a closure and the block share a mutable binding.

    A nested function, lambda or generator reads its free names when it runs,
    not when it is defined, and a ``type`` statement or a type parameter's
    bound reads them when first asked (``_lazily_read_names``). If it is
    defined outside the block and the block rebinds one of those names, the
    helper rebinds its own local instead of the caller's cell. If it is defined inside the block and the caller rebinds one
    of its free names after the block, the closure keeps the helper's cell
    while the original saw the caller's rebinding; that holds whether the
    block bound the name itself (a loop target the caller assigns again
    later) or read it from the caller. Both cases are rejected; reads of
    names bound only before a top-level block remain eligible.
    """
    block = tuple(nodes)
    extracted = {child for statement in block for child in ast.walk(statement)}
    written_in_block = bound_names(block)
    facts = _scope_facts(function)
    if written_in_block and any(
        loaded & written_in_block for scope, loaded in facts.nested if scope not in extracted
    ):
        return True
    captured: Set[str] = set()
    inside = False
    for scope, loaded in facts.nested:
        if scope in extracted:
            inside = True
            captured.update(loaded)
    if not inside or not captured:
        return False
    top_level = all(node in function.body for node in block)
    block_end = max(getattr(node, "end_lineno", 0) or 0 for node in block)
    for statement, bound in facts.top_level:
        if statement in extracted:
            continue
        if top_level and (getattr(statement, "lineno", 0) or 0) <= block_end:
            continue
        if bound & captured:
            return True
    return False


_CONSUMING_BUILTINS = frozenset(
    {
        "all",
        "any",
        "dict",
        "frozenset",
        "list",
        "max",
        "min",
        "next",
        "set",
        "sorted",
        "sum",
        "tuple",
    }
)
"""Builtins that iterate their first argument where they are called and keep nothing of it."""

_WRAPPING_BUILTINS = frozenset({"enumerate", "filter", "map", "zip"})
"""Builtins whose iterator holds its arguments: consumed exactly when the iterator is."""

_KEY_CALLING_BUILTINS = frozenset({"max", "min", "sorted"})
"""Builtins that call a ``key=`` function on each element and keep nothing of it."""

_SHADOWED_BUILTINS: "WeakKeyDictionary[ast.AST, FrozenSet[str]]" = WeakKeyDictionary()


def _shadowable_names(module: Optional[ast.AST]) -> Optional[FrozenSet[str]]:
    """Every name the module binds anywhere, or None when a star import may bind any name.

    A builtin is trusted to call a key function and keep nothing only while
    no binding of the module can stand in for it; over-counting a local of
    another function as a shadow only declines.
    """
    if module is None:
        return None
    known = _SHADOWED_BUILTINS.get(module)
    if known is not None:
        return known
    if any(
        isinstance(node, ast.ImportFrom) and any(alias.name == "*" for alias in node.names)
        for node in ast.walk(module)
    ):
        return None
    names = bindings_of(module, into_nested_scopes=True)
    _SHADOWED_BUILTINS[module] = names
    return names


def created_object_escapes(
    analyzer: "ScopeAnalyzer",
    function: FunctionNode,
    nodes: Sequence[ast.stmt],
    *,
    strict: bool = DEFAULT_STRICT,
) -> bool:
    """Whether a created callable or iterator can outlive the extracted block.

    A closure moved into a helper captures the helper's bindings. If it
    escapes, later rebinding in the caller can change the original closure's
    result while leaving the helper's snapshot unchanged. Unification can
    also rename lambda parameters, changing an escaping callable's keyword
    interface. Neither change requires reflection to observe.

    The supported cases call a function or lambda within the block with
    arguments its parameters accept, use it as a known builtin's callback,
    or consume its iterator before leaving the block. A closed lambda can
    also escape in relaxed mode when unification preserves its parameter
    names. Other uses decline conservatively. Classes, coroutine functions
    and decorated definitions
    can expose closures or defer execution beyond the block, and are not
    analyzed more precisely here. Strict mode preserves the original refusal
    policy for created callables whose ``__qualname__`` could be observed.
    """
    block = list(nodes)
    shadowable = _shadowable_names(analyzer.analyzed_tree)
    parents: Dict[ast.AST, ast.AST] = {
        child: parent
        for statement in block
        for parent in ast.walk(statement)
        for child in ast.iter_child_nodes(parent)
    }
    inside = {id(node) for statement in block for node in ast.walk(statement)}
    context = _CreatedObjectContext(
        function, parents, inside, shadowable, _parameter_storage(analyzer.analyzed_tree, function)
    )
    for statement in block:
        for node in ast.walk(statement):
            if isinstance(node, (ast.ClassDef, ast.AsyncFunctionDef)):
                return True
            if isinstance(node, ast.FunctionDef):
                if (
                    node.decorator_list
                    or _makes_generator(node)
                    or not context.only_called(node.name, node.args)
                ):
                    return True
            elif isinstance(node, ast.Lambda):
                if _makes_generator(node) or (
                    not (
                        not strict
                        and lambda_body_is_closed(node)
                        and all(
                            context.stored_as(name) == name for name in parameter_names(node.args)
                        )
                    )
                    and not context.lambda_only_called(node)
                ):
                    return True
            elif isinstance(node, ast.GeneratorExp) and not context.consumed(node):
                return True
    return False


def lambda_body_is_closed(node: ast.Lambda) -> bool:
    """Whether the body reads only bindings the lambda itself creates.

    Defaults are evaluated at creation, not deferred. A closed lambda can
    outlive the block provided its keyword interface is retained; the
    unifier enforces that before sharing its template.
    """
    return not (free_reads(node.body) - nested_scope_names(node).local)


def _makes_generator(node: Union[ast.FunctionDef, ast.Lambda]) -> bool:
    """Whether calling ``node`` returns a generator that defers its body."""
    return any(isinstance(child, (ast.Yield, ast.YieldFrom)) for child in _walk_own_body(node))


def _walk_own_body(node: Union[ast.FunctionDef, ast.Lambda]) -> Iterable[ast.AST]:
    """The nodes of a function's or lambda's body, not of the scopes nested in it."""
    body: List[ast.AST] = list(node.body) if isinstance(node, ast.FunctionDef) else [node.body]
    for statement in body:
        yield from walk_own_scope(statement)


@dataclass(frozen=True)
class _CreatedObjectContext:
    """Where the objects a block creates stand, for ``created_object_escapes``.

    An object is looked at only through the expression that makes it or a
    local name bound to it, so each is followed to every place it is read:
    a function or lambda must be called there, a generator or a builtin's
    iterator over one must be iterated there, all inside the block.
    """

    function: FunctionNode
    parents: Dict[ast.AST, ast.AST]
    inside: AbstractSet[int]
    shadowable: Optional[FrozenSet[str]]
    # The name the compiler stores a parameter of a function the block makes
    # under (see ``_parameter_storage``).
    stored_as: Callable[[str], Optional[str]]

    def _builtin(self, callee: ast.AST, names: FrozenSet[str]) -> Optional[str]:
        """The builtin of ``names`` a callee spells, when nothing in the module can shadow it."""
        if (
            isinstance(callee, ast.Name)
            and callee.id in names
            and self.shadowable is not None
            and callee.id not in self.shadowable
        ):
            return callee.id
        return None

    def _local_reads(self, name: str) -> Optional[List[ast.Name]]:
        """Every read of ``name`` in the function, or None when one is outside the block.

        A ``global`` or ``nonlocal`` declaration of the name makes storing
        to it a store outside the block, so it counts as None too.
        """
        reads: List[ast.Name] = []
        for node in ast.walk(self.function):
            if isinstance(node, (ast.Global, ast.Nonlocal)) and name in node.names:
                return None
            if isinstance(node, ast.Name) and node.id == name and isinstance(node.ctx, ast.Load):
                if id(node) not in self.inside:
                    return None
                reads.append(node)
        return reads

    def _bound_name(self, node: ast.AST) -> Optional[str]:
        """The one local name an assignment whose value is ``node`` binds, if it is one."""
        parent = self.parents.get(node)
        if isinstance(parent, (ast.Assign, ast.AnnAssign)) and parent.value is node:
            targets = _assignment_targets(parent)
            if len(targets) == 1 and isinstance(targets[0], ast.Name):
                return targets[0].id
        return None

    def only_called(self, name: str, arguments: ast.arguments) -> bool:
        """Whether every read of a function's name, all inside the block, calls it where allowed."""
        reads = self._local_reads(name)
        return reads is not None and all(self._called_here(read, arguments) for read in reads)

    def lambda_only_called(self, node: ast.Lambda) -> bool:
        """Whether a lambda is only called: where it stands, or through the local name it is bound to."""
        name = self._bound_name(node)
        if name is not None:
            return self.only_called(name, node.args)
        return self._called_here(node, node.args)

    def _called_here(self, node: ast.AST, arguments: ast.arguments) -> bool:
        """Whether the function ``node`` evaluates to is called where it stands, and nothing more.

        Called directly with arguments that bind; the ``key=`` of a trusted
        ``sorted``, ``min`` or ``max``, which calls it with one argument; or
        the function of a trusted ``map`` or ``filter`` whose iterator is
        consumed on the spot.
        """
        parent = self.parents.get(node)
        if isinstance(parent, ast.Call) and parent.func is node:
            return _call_binds(arguments, parent, self.stored_as)
        if isinstance(parent, ast.keyword) and parent.arg == "key":
            call = self.parents.get(parent)
            return (
                isinstance(call, ast.Call)
                and self._builtin(call.func, _KEY_CALLING_BUILTINS) is not None
                and _binds(arguments, 1, (), self.stored_as)
            )
        if isinstance(parent, ast.Call) and parent.args and parent.args[0] is node:
            builtin = self._builtin(parent.func, frozenset({"map", "filter"}))
            iterables = parent.args[1:]
            if builtin is None or any(isinstance(item, ast.Starred) for item in iterables):
                return False
            arity = 1 if builtin == "filter" else len(iterables)
            return _binds(arguments, arity, (), self.stored_as) and self.consumed(parent)
        return False

    def consumed(self, node: ast.AST, seen: FrozenSet[str] = frozenset()) -> bool:
        """Whether an iterator the block makes is iterated where it stands, or through its local name.

        ``seen`` holds the names already being followed, so a name read in
        its own definition does not loop.
        """
        name = self._bound_name(node)
        if name is not None:
            reads = self._local_reads(name)
            return (
                name not in seen
                and reads is not None
                and all(self.consumed(read, seen | {name}) for read in reads)
            )
        parent = self.parents.get(node)
        if isinstance(parent, (ast.For, ast.comprehension)) and parent.iter is node:
            if isinstance(parent, ast.For):
                return True
            owner = self.parents.get(parent)
            return not isinstance(owner, ast.GeneratorExp) or self.consumed(owner, seen)
        if isinstance(parent, ast.Starred):
            return True
        if isinstance(parent, ast.Compare):
            return any(
                comparator is node and isinstance(op, (ast.In, ast.NotIn))
                for op, comparator in zip(parent.ops, parent.comparators)
            )
        if isinstance(parent, ast.Assign) and parent.value is node:
            return all(isinstance(target, (ast.Tuple, ast.List)) for target in parent.targets)
        if not isinstance(parent, ast.Call) or node not in parent.args:
            return False
        consumer = self._builtin(parent.func, _CONSUMING_BUILTINS)
        if consumer is not None:
            # ``min(a, gen)`` compares its arguments and may return one of them.
            return parent.args[0] is node and (
                consumer not in {"min", "max"} or len(parent.args) == 1
            )
        callee = parent.func
        if (
            isinstance(callee, ast.Attribute)
            and callee.attr == "join"
            and isinstance(callee.value, ast.Constant)
            and isinstance(callee.value.value, str)
        ):
            return parent.args == [node]
        if self._builtin(callee, _WRAPPING_BUILTINS) is not None:
            return self.consumed(parent, seen)
        return False


def _assignment_targets(statement: Union[ast.Assign, ast.AnnAssign]) -> List[ast.expr]:
    return list(statement.targets) if isinstance(statement, ast.Assign) else [statement.target]


def _as_written(name: str) -> Optional[str]:
    """A parameter's name outside every class body: stored as written."""
    return name


def _parameter_storage(
    tree: Optional[ast.AST], function: FunctionNode
) -> Callable[[str], Optional[str]]:
    """How the compiler stores the parameters of a function or lambda in ``function``'s body.

    A class-private name is mangled with the class whose body holds
    ``function`` (``function_mangling_classes``), found only when a
    parameter needs it; without the module's tree, or with a function the
    tree does not hold, its storage is unknown: None. Every other name is
    stored as written.
    """

    def stored_as(name: str) -> Optional[str]:
        if not is_class_private(name):
            return name
        classes = function_mangling_classes(tree) if tree is not None else {}
        if function not in classes:
            return None
        return mangled(name, classes[function])

    return stored_as


def _call_binds(
    arguments: ast.arguments,
    call: ast.Call,
    stored_as: Callable[[str], Optional[str]] = _as_written,
) -> bool:
    """Whether ``call`` binds its arguments to these parameters; unknowable with ``*``/``**``."""
    if any(isinstance(argument, ast.Starred) for argument in call.args):
        return False
    keywords = [keyword.arg for keyword in call.keywords]
    if any(keyword is None for keyword in keywords):
        return False
    return _binds(
        arguments, len(call.args), [keyword for keyword in keywords if keyword], stored_as
    )


def _binds(
    arguments: ast.arguments,
    positional: int,
    keywords: Sequence[str],
    stored_as: Callable[[str], Optional[str]] = _as_written,
) -> bool:
    """Whether ``positional`` arguments and these keywords bind without a TypeError.

    A keyword binds the parameter whose name, as the compiler stores it
    (``stored_as``), is the keyword
    as written: in a class body a parameter ``__p`` is stored mangled and
    the keyword ``__p=`` is not (``class_private``), so it does not bind
    there. A parameter whose storage is unknown binds nothing.
    """
    ordered = [*arguments.posonlyargs, *arguments.args]
    if positional > len(ordered) and arguments.vararg is None:
        return False
    stored = {
        argument.arg: stored_as(argument.arg) for argument in [*ordered, *arguments.kwonlyargs]
    }
    if any(name is None for name in stored.values()):
        return False
    filled = {stored[argument.arg] for argument in ordered[:positional]}
    by_keyword = {stored[argument.arg] for argument in [*arguments.args, *arguments.kwonlyargs]}
    for keyword in keywords:
        if keyword in by_keyword:
            if keyword in filled:
                return False  # multiple values for one parameter
            filled.add(keyword)
        elif arguments.kwarg is None:
            return False  # an unexpected keyword, or a positional-only one
    required = ordered[: len(ordered) - len(arguments.defaults)]
    required_keywords = [
        argument
        for argument, default in zip(arguments.kwonlyargs, arguments.kw_defaults)
        if default is None
    ]
    return all(stored[argument.arg] in filled for argument in [*required, *required_keywords])


def is_quiet_unary_literal(expression: ast.AST) -> bool:
    """Whether this unary operation on a Python literal can neither raise nor warn."""
    if not isinstance(expression, ast.UnaryOp) or not isinstance(expression.operand, ast.Constant):
        return False
    if isinstance(expression.op, ast.Not):
        return True
    kind = type(expression.operand.value)
    if isinstance(expression.op, (ast.UAdd, ast.USub)):
        return kind in (int, float, complex)
    # The exact type matters because inverting a bool can emit a deprecation warning.
    return isinstance(expression.op, ast.Invert) and kind is int


def is_eagerly_evaluable(expression: ast.AST, available: AbstractSet[str]) -> bool:
    """Whether hoisting this expression to the call site is unobservable.

    A parameter argument runs once, before the block, even when the block would
    have evaluated it later, repeatedly, conditionally, or not at all. Only
    expressions with no effects, no failure modes, and no fresh identity may
    move that way. These include literals, quiet unary operations on constants,
    names the caller has proved stable and bound, and tuples of those. A
    name the site cannot resolve raises NameError when hoisted out of a
    branch the block would not have taken. Attribute access can run a
    property, subscripts and operators can call arbitrary methods, calls are
    effects by definition, and mutable displays allocate.
    """
    if isinstance(expression, ast.Constant):
        return True
    if isinstance(expression, ast.Name):
        return expression.id in available
    # A tuple of such values is immutable, so one evaluation is as good as
    # many. List, set and dict displays create a fresh mutable object each
    # time they run; hoisting one out of a loop would alias every iteration.
    if isinstance(expression, ast.Tuple):
        return all(is_eagerly_evaluable(element, available) for element in expression.elts)
    return is_quiet_unary_literal(expression)


def bound_where_block_stands(function: FunctionNode, block: Sequence[ast.stmt]) -> Set[str]:
    """The function's own names bound on every path to where ``block`` stands.

    For statements, the names bound before the first. For an expression
    candidate, the names bound where its statement's header is evaluated
    (``definitely_bound_in_header``), less the targets of an enclosing
    comprehension that are still unassigned there, which hide the function's
    variables of the same names, plus the targets already bound.
    """
    if not block:
        return set()
    site = expression_site(block)
    if site is None:
        return definitely_bound_before(function, block[0])
    bound = definitely_bound_in_header(function, site.anchor) - site.unbound_names
    return bound | site.comprehension_names


def available_argument_names(
    function: FunctionNode, block: Sequence[ast.stmt], analyzer: "ScopeAnalyzer"
) -> FrozenSet[str]:
    """Names a call standing where ``block`` stands can read without raising.

    A name is available only when every path that can reach the call has
    bound it and none can have unbound it since:

    - the function's own locals bound on every path from its entry to the
      block (``definitely_bound_before``);
    - module-level names bound on every path through the module body before
      the top-level statement that contains the function, since the function
      cannot be called before its definition has run, unless a module-level
      ``del`` or a ``global`` declaration that deletes them exists anywhere;
    - an enclosing function's locals bound on every path from its entry to
      the statement that defines the inner function, unless the enclosing
      function deletes them anywhere: the inner function may run at any point
      after its definition, and a name the enclosing function binds later, or
      only on some path, is an empty cell until then.

    Class attributes never count: a method reads them through the instance or
    class. PEP 695 type parameters do count, through their annotation scope.
    A binding in a nearer scope shadows every outer binding of the same name,
    even on paths where it is unbound. Only unshadowed builtins are available.
    """
    names: Set[str] = set()
    module = analyzer.analyzed_tree
    if not isinstance(module, ast.Module):
        return frozenset(bound_where_block_stands(function, block))
    parents = _module_parents(module)
    shadowed: Set[str] = set()
    module_only: Set[str] = set()
    for scope in _lexical_name_scopes(function, analyzer):
        module_only.update(scope.global_names - shadowed)
        local_names = scope.local_names - module_only
        if isinstance(scope.node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if scope.node is function:
                bound = bound_where_block_stands(function, block)
            else:
                statement = _statement_within(parents, scope.node, function)
                bound = definitely_bound_before(scope.node, statement) - _deleted_names(
                    scope.node.body
                )
            names.update((bound & local_names) - shadowed)
        shadowed.update(local_names)
        parameters = scope.type_parameters - module_only
        names.update(parameters - shadowed)
        shadowed.update(parameters)
    if "__class__" not in shadowed | module_only and _within_class(parents, function):
        # The compiler fills the ``__class__`` cell before any method runs.
        names.add("__class__")
    module_names = _module_names_bound_before(module, _top_level_statement(parents, function))
    names.update((module_names | _AVAILABLE_BUILTINS) - shadowed)
    return frozenset(names)


_AVAILABLE_BUILTINS = frozenset(PYTHON_BUILTINS & vars(builtins).keys())


def stable_module_names(module: ast.Module) -> FrozenSet[str]:
    """The module's functions, classes and imported names that relaxed mode takes as fixed.

    Relaxed mode assumes that a function, class or module bound at module
    level is not rebound while a helper runs (docs/DECISIONS.md, "Relaxed
    mode passes arguments by value"). A name qualifies when the module's own
    code agrees with that: every statement of the module's scope that binds
    it is a ``def``, a ``class`` or an import, at least one of them stands at
    the top level outside any branch, loop or ``try``, nothing deletes it,
    and no function declares it ``global``. A name that is also assigned,
    such as ``json = None`` in an ``except ImportError``, is module data and
    keeps strict mode's treatment.
    """
    return frozenset(_stable_bindings(module))


def modules_imported_alike(modules: Sequence[ast.Module]) -> FrozenSet[str]:
    """The names every module binds only to one and the same module by ``import``, and never otherwise.

    What an ``import`` binds is compared, not how it is spelled: ``import
    os.path`` binds ``os`` to the package ``os``, as ``import os`` does, while
    ``import os.path as osp`` binds ``osp`` to the submodule ``os.path``. So
    ``import a.b`` in one module and ``import a.b as a`` in another bind the
    same name to different modules, and do not count. A name that qualifies
    is the object ``sys.modules`` holds under one module name in all of them. Each module must also agree with relaxed mode's assumption
    of stable module names (``stable_module_names``): nothing in it rebinds,
    deletes or declares ``global`` the name. ``from`` imports do not count;
    what they bind is an attribute read once, not a module.
    """
    common: Optional[Dict[str, str]] = None
    for module in modules:
        targets: Dict[str, Set[str]] = {}
        others: Set[str] = set()
        for item in walk_own_scope(module):
            if isinstance(item, ast.Import):
                for alias in item.names:
                    # ``import a.b`` binds ``a`` to the package ``a``;
                    # ``import a.b as c`` binds ``c`` to the submodule ``a.b``.
                    package = alias.name.split(".", 1)[0]
                    bound, module_name = (
                        (alias.asname, alias.name) if alias.asname else (package, package)
                    )
                    targets.setdefault(bound, set()).add(module_name)
            elif isinstance(item, ast.ImportFrom):
                others.update(import_binding_names(item))
            elif isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                others.add(item.name)
        stable = stable_module_names(module)
        alike = {
            name: next(iter(found))
            for name, found in targets.items()
            if len(found) == 1 and name in stable and name not in others
        }
        common = (
            alike
            if common is None
            else {name: target for name, target in common.items() if alike.get(name) == target}
        )
    return frozenset(common or ())


def module_names_bound_before_definition(
    function: FunctionNode, module: ast.Module
) -> FrozenSet[str]:
    """Module names bound on every path before the top-level statement that defines ``function``.

    Nothing can call the function before that statement has run, so each of
    these names is bound whenever the function reads it
    (``_module_names_bound_before``).
    """
    return _module_names_bound_before(
        module, _top_level_statement(_module_parents(module), function)
    )


def module_binds(module: ast.Module, names: AbstractSet[str]) -> FrozenSet[str]:
    """Which of ``names`` the module binds in its own namespace, as its code is written.

    A definition, a class, an import, an assignment, a ``del`` or any other
    binding at module scope, and a ``global`` declaration in any function.
    A star import at module scope could bind any of them, so all count.
    """
    bound: Set[str] = set()
    for item in walk_own_scope(module):
        if isinstance(item, ast.ImportFrom) and any(alias.name == "*" for alias in item.names):
            return frozenset(names)
        if isinstance(item, (ast.Import, ast.ImportFrom)):
            bound.update(import_binding_names(item))
        elif isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            bound.add(item.name)
        elif isinstance(item, ast.Name) and not isinstance(item.ctx, ast.Load):
            bound.add(item.id)
        elif isinstance(item, ast.ExceptHandler) and item.name:
            bound.add(item.name)
        elif isinstance(item, (ast.MatchAs, ast.MatchStar)) and item.name:
            bound.add(item.name)
        elif isinstance(item, ast.MatchMapping) and item.rest:
            bound.add(item.rest)
        elif _namespace_subscript_store(item) is not None:
            # ``globals()["len"] = …`` or ``vars()["len"] = …`` at module scope.
            bound.add(cast(str, _namespace_subscript_store(item)))
    for item in ast.walk(module):
        if isinstance(item, ast.Global):
            bound.update(item.names)
    return frozenset(bound & names)


def _namespace_subscript_store(node: ast.AST) -> Optional[str]:
    """The key of a store or deletion into ``globals()`` or ``vars()`` by a constant string."""
    if not (isinstance(node, ast.Subscript) and not isinstance(node.ctx, ast.Load)):
        return None
    namespace, key = node.value, node.slice
    if (
        isinstance(namespace, ast.Call)
        and isinstance(namespace.func, ast.Name)
        and namespace.func.id in {"globals", "vars"}
        and not namespace.args
        and isinstance(key, ast.Constant)
        and isinstance(key.value, str)
    ):
        return key.value
    return None


def _stable_bindings(module: ast.Module) -> Mapping[str, int]:
    """Each stable module name with the index of the top-level statement that first binds it."""
    bindings: Mapping[str, int] = memoized_per_node(
        _STABLE_MODULE_NAMES, module, _stable_bindings_of
    )
    return bindings


_STABLE_MODULE_NAMES: "WeakKeyDictionary[ast.AST, Mapping[str, int]]" = WeakKeyDictionary()


def _stable_bindings_of(node: ast.AST) -> Mapping[str, int]:
    module = cast(ast.Module, node)

    def defined(statement: ast.AST) -> List[str]:
        if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            return [statement.name]
        if isinstance(statement, (ast.Import, ast.ImportFrom)):
            return import_binding_names(statement)
        return []

    certain: Dict[str, int] = {}
    for index, statement in enumerate(module.body):
        for name in defined(statement):
            certain.setdefault(name, index)
    other: Set[str] = set()
    for item in walk_own_scope(module):
        if isinstance(item, ast.Name) and not isinstance(item.ctx, ast.Load):
            other.add(item.id)
        elif isinstance(item, ast.ExceptHandler) and item.name:
            other.add(item.name)
        elif isinstance(item, (ast.MatchAs, ast.MatchStar)) and item.name:
            other.add(item.name)
        elif isinstance(item, ast.MatchMapping) and item.rest:
            other.add(item.rest)
        elif isinstance(item, (ast.Global, ast.Nonlocal)):
            other.update(item.names)
    # A function at any depth that declares the name ``global`` may rebind it.
    for item, owner in mangling_classes(module).items():
        if isinstance(item, ast.Global):
            other.update(mangled(name, owner.name if owner else None) for name in item.names)
    return {name: index for name, index in certain.items() if name not in other}


def _runs_nothing(statement: ast.stmt, quiet_bases: AbstractSet[str]) -> bool:
    """Whether executing a top-level ``statement`` cannot run a function of this module.

    A ``def`` runs nothing of its own, but its decorators, defaults and
    annotations are evaluated and applied as it is executed: it qualifies
    without decorators and with defaults and annotations that run nothing
    (``_expression_runs_nothing``). A ``class`` runs its body, and creating
    it runs its bases' ``__init_subclass__`` and its attributes'
    ``__set_name__``: it qualifies without decorators or keywords, with
    bases among ``quiet_bases`` (``_quiet_bases``), and with a body of such definitions and of assignments of
    values built from constants. An assignment to names, an expression and
    ``pass`` qualify when their expressions run nothing. An import does not:
    the imported module may import this one while it is still being
    executed and call its functions (a circular import).
    """
    if isinstance(statement, ast.Pass):
        return True
    if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef)):
        arguments = statement.args
        evaluated = [
            *arguments.defaults,
            *(default for default in arguments.kw_defaults if default is not None),
            *(
                argument.annotation
                for argument in (
                    *arguments.posonlyargs,
                    *arguments.args,
                    *arguments.kwonlyargs,
                    *(a for a in (arguments.vararg, arguments.kwarg) if a is not None),
                )
                if argument.annotation is not None
            ),
            *([statement.returns] if statement.returns is not None else []),
        ]
        return not statement.decorator_list and all(map(_expression_runs_nothing, evaluated))
    if isinstance(statement, ast.ClassDef):
        return (
            not statement.decorator_list
            and not statement.keywords
            and all(
                isinstance(base, ast.Name) and base.id in quiet_bases for base in statement.bases
            )
            and all(_class_statement_runs_nothing(inner, quiet_bases) for inner in statement.body)
        )
    if isinstance(statement, ast.Assign):
        return all(isinstance(target, ast.Name) for target in statement.targets) and (
            _expression_runs_nothing(statement.value)
        )
    if isinstance(statement, ast.AnnAssign):
        return (
            isinstance(statement.target, ast.Name)
            and _expression_runs_nothing(statement.annotation)
            and (statement.value is None or _expression_runs_nothing(statement.value))
        )
    if isinstance(statement, ast.Expr):
        return _expression_runs_nothing(statement.value)
    return False


def _class_statement_runs_nothing(statement: ast.stmt, quiet_bases: AbstractSet[str]) -> bool:
    """``_runs_nothing`` for a class body, whose assigned values may define ``__set_name__``."""
    if isinstance(statement, (ast.Assign, ast.AnnAssign)) and statement.value is not None:
        if any(isinstance(node, (ast.Name, ast.Attribute)) for node in ast.walk(statement.value)):
            return False
    if isinstance(statement, ast.Expr) and not isinstance(statement.value, ast.Constant):
        return False
    return _runs_nothing(statement, quiet_bases)


def _expression_runs_nothing(expression: ast.expr) -> bool:
    """Whether evaluating ``expression`` can run no code but what relaxed mode takes as plain.

    Reading names, attributes and subscripts, operators, comparisons and
    displays of constants' keys (the second assumption). Not a call, an
    ``await`` or ``yield``, iterating (``*x``, a comprehension), formatting
    (``__format__``) or hashing a key that is not a constant (``__hash__``).
    A lambda's body is made, not run; its defaults are evaluated.
    """
    pending: List[ast.AST] = [expression]
    while pending:
        node = pending.pop()
        if isinstance(
            node,
            (
                ast.Call,
                ast.Await,
                ast.Yield,
                ast.YieldFrom,
                ast.Starred,
                ast.ListComp,
                ast.SetComp,
                ast.DictComp,
                ast.GeneratorExp,
                ast.FormattedValue,
            ),
        ):
            return False
        if isinstance(node, ast.Dict) and not all(
            isinstance(key, ast.Constant) for key in node.keys
        ):
            return False
        if isinstance(node, ast.Set) and not all(
            isinstance(element, ast.Constant) for element in node.elts
        ):
            return False
        if isinstance(node, ast.Lambda):
            pending.extend(node.args.defaults)
            pending.extend(default for default in node.args.kw_defaults if default is not None)
            continue
        pending.extend(ast.iter_child_nodes(node))
    return True


_REBOUND_NAMES: WeakKeyDictionary[ast.AST, FrozenSet[str]] = WeakKeyDictionary()


def _rebound_names(module: ast.AST) -> FrozenSet[str]:
    rebound: set[str] = set()
    for node in ast.walk(module):
        if isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load):
            rebound.add(node.id)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            rebound.add(node.name)
        elif isinstance(node, ast.alias):
            rebound.add(node.asname or node.name.split(".")[0])
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            rebound.update(node.names)
    return frozenset(rebound)


def _quiet_bases(module: ast.Module) -> FrozenSet[str]:
    """The classes a class of ``module`` may derive from without running code as it is made.

    Builtin classes no code of the module rebinds, and the module's own
    stable classes made without decorators or keywords, from such bases,
    that never mention ``__init_subclass__``.
    """
    rebound = memoized_per_node(_REBOUND_NAMES, module, _rebound_names)
    if "*" in rebound:
        return frozenset()
    quiet = {
        name
        for name, value in vars(builtins).items()
        if isinstance(value, type) and name not in rebound
    }
    stable = _stable_bindings(module)
    for statement in module.body:
        if (
            isinstance(statement, ast.ClassDef)
            and statement.name in stable
            and not statement.decorator_list
            and not statement.keywords
            and all(isinstance(base, ast.Name) and base.id in quiet for base in statement.bases)
            and not any(
                (isinstance(node, ast.Name) and node.id == "__init_subclass__")
                or (
                    isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and node.name == "__init_subclass__"
                )
                for node in ast.walk(statement)
            )
        ):
            quiet.add(statement.name)
    return frozenset(quiet)


def _stable_names_bound_for(module: ast.Module, function: FunctionNode) -> FrozenSet[str]:
    """The stable module names bound whenever ``function`` can run.

    Those bound above the top-level statement that holds it, and, when
    nothing can run ``function`` before that statement completes
    (``_runs_only_after_its_statement``), those bound below it with nothing
    between but statements that run nothing (``_runs_nothing``). ``f()`` at
    the top level followed by ``def helper`` leaves ``helper`` unbound during
    that call, and a read of it on a path the call does not take must stay
    where it is.
    """
    known = _STABLE_BOUND_FOR.get(function)
    if known is None:
        parents = _module_parents(module)
        quiet_bases = _quiet_bases(module)
        statement = _top_level_statement(parents, function)
        index = next(i for i, item in enumerate(module.body) if item is statement)
        limit = index
        if _runs_only_after_its_statement(function, parents, quiet_bases):
            limit = next(
                (
                    later
                    for later in range(index + 1, len(module.body))
                    if not _runs_nothing(module.body[later], quiet_bases)
                ),
                len(module.body),
            )
        known = frozenset(
            name for name, bound_at in _stable_bindings(module).items() if bound_at < limit
        )
        _STABLE_BOUND_FOR[function] = known
    return known


_STABLE_BOUND_FOR: "WeakKeyDictionary[ast.AST, FrozenSet[str]]" = WeakKeyDictionary()


def _runs_only_after_its_statement(
    function: FunctionNode, parents: Mapping[ast.AST, ast.AST], quiet_bases: AbstractSet[str]
) -> bool:
    """Whether no code can call ``function`` before its top-level statement has completed.

    Walks outward from ``function``. Each definition on the way may have no
    decorators: they run once it exists and may call it. The rest of each
    enclosing block must run nothing: the statements after it in a class
    body, an ``if`` branch or a ``case``. A class on the way must also be
    made quietly (``_runs_nothing``, its own body aside), since its
    decorators, its metaclass, its bases' ``__init_subclass__`` and its
    attributes' ``__set_name__`` run once its body has. The rest of an
    enclosing function's body runs only when that function is called,
    which the walk covers by continuing from it. A loop, ``try`` or
    ``with`` around the definition runs code after it (another iteration,
    a handler, ``finally``, ``__exit__``), so the walk gives up there.
    """
    child: ast.AST = function
    while True:
        if (
            isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
            and child.decorator_list
        ):
            return False
        parent = parents.get(child)
        if parent is None or isinstance(parent, ast.Module):
            return True
        if isinstance(parent, (ast.FunctionDef, ast.AsyncFunctionDef)):
            child = parent
            continue
        if isinstance(parent, ast.ClassDef):
            if not isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                return False
            if not (
                not parent.keywords
                and all(
                    isinstance(base, ast.Name) and base.id in quiet_bases for base in parent.bases
                )
                and all(
                    _class_statement_runs_nothing(statement, quiet_bases)
                    for statement in parent.body
                    if statement is not child
                )
            ):
                return False
            child = parent
            continue
        if isinstance(parent, (ast.If, ast.match_case)):
            block = next(
                body
                for body in (
                    (parent.body, parent.orelse) if isinstance(parent, ast.If) else (parent.body,)
                )
                if any(statement is child for statement in body)
            )
            position = next(i for i, statement in enumerate(block) if statement is child)
            if not all(_runs_nothing(later, quiet_bases) for later in block[position + 1 :]):
                return False
            child = parents[parent] if isinstance(parent, ast.match_case) else parent
            continue
        return False


def call_site_names(
    function: FunctionNode,
    block: Sequence[ast.stmt],
    analyzer: "ScopeAnalyzer",
    *,
    stable_modules: bool,
) -> FrozenSet[str]:
    """The names an argument written where ``block`` stands is sure to resolve.

    ``available_argument_names``, and with ``stable_modules`` (relaxed mode)
    the module's functions, classes and imports that a read inside
    ``function`` reaches (``stable_module_names``), including those defined
    below the function when no module-level code can run it before they
    are (``_stable_names_bound_for``).
    """
    available = available_argument_names(function, block, analyzer)
    module = analyzer.analyzed_tree
    if not stable_modules or not isinstance(module, ast.Module):
        return available
    stable = _stable_names_bound_for(module, function)
    return available | module_resolved_names(function, analyzer, stable)


@dataclass(frozen=True)
class _LexicalNameScope:
    node: ast.AST
    local_names: FrozenSet[str]
    type_parameters: FrozenSet[str]
    global_names: FrozenSet[str]


def _lexical_name_scopes(
    function: FunctionNode, analyzer: "ScopeAnalyzer", *, exact: bool = False
) -> Iterable[_LexicalNameScope]:
    """Function locals and annotation scopes, nearest first; class attributes are skipped.

    With ``exact`` a function's locals are ``own_scope_locals``, which leave
    out a comprehension's targets; otherwise ``locally_bound_names``, which
    count them, an over-approximation for guards that only decline.
    """
    module = analyzer.analyzed_tree
    parents = _module_parents(module) if isinstance(module, ast.Module) else {}
    node: Optional[ast.AST] = function
    while node is not None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            local_names: Set[str] = set()
            global_names: Set[str] = set()
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                scope = analyzer.node_scopes.get(node)
                nonlocal_names: Set[str] = set()
                if scope is not None:
                    global_names = analyzer.global_vars.get(scope.scope_id, set())
                    nonlocal_names = analyzer.nonlocal_vars.get(scope.scope_id, set())
                bound: AbstractSet[str] = (
                    own_scope_locals(node) if exact else locally_bound_names(node)
                )
                local_names = set(bound) - global_names - nonlocal_names
            yield _LexicalNameScope(
                node, frozenset(local_names), type_parameter_names(node), frozenset(global_names)
            )
        node = parents.get(node)


_MODULE_PARENTS: "WeakKeyDictionary[ast.AST, Dict[ast.AST, ast.AST]]" = WeakKeyDictionary()


@dataclass(frozen=True)
class _BuiltinMappingSource:
    source: str
    configuration: ParserConfiguration
    may_replace: bool


_BUILTIN_MAPPING_SOURCE_BYTES = 8 * 1024 * 1024
_BUILTIN_MAPPING_SOURCES: "WeakKeyDictionary[ScopeAnalyzer, _BuiltinMappingSource]" = (
    WeakKeyDictionary()
)


def _module_may_replace_builtins(analyzer: ScopeAnalyzer, source: str) -> bool:
    """One warning-free source fact per live analyzer, with an 8 MiB source budget.

    This predicate depends on source and parser limits, not the analyzer's AST.
    Its weak owner only bounds lifetime. Warning-capable sources still take
    the native parsing path on every call; no AST or block fact is retained.
    """
    use_memo = memoizing() and type(source) is str and type(analyzer) is ScopeAnalyzer
    configuration = parser_configuration()
    if use_memo:
        known = _BUILTIN_MAPPING_SOURCES.get(analyzer)
        if known is not None and known.source == source and known.configuration == configuration:
            return known.may_replace
        _BUILTIN_MAPPING_SOURCES.pop(analyzer, None)
    bindings = global_bindings(source)
    may_replace = bindings is None or (
        bool(bindings.star_imports)
        or "__builtins__" in bindings.bindings
        or "__builtins__" in bindings.rebound_by_global
        or bindings.builtin_mapping_attribute_write
    )
    if use_memo:
        # Count the source object and a possible separately cached UTF-8 buffer,
        # as the lexical warning cache does; over-budget sources stay unretained.
        storage = sys.getsizeof(source) + (0 if source.isascii() else 4 * len(source) + 1)
        if storage <= _BUILTIN_MAPPING_SOURCE_BYTES and parsing_is_pure(source):
            _BUILTIN_MAPPING_SOURCES[analyzer] = _BuiltinMappingSource(
                source, configuration, may_replace
            )
    return may_replace


def builtin_mapping_reads(
    function: FunctionNode,
    nodes: Sequence[ast.stmt],
    analyzer: ScopeAnalyzer,
    source: str,
    *,
    project_may_replace: bool = False,
) -> FrozenSet[str]:
    """Builtin lookups that cannot move when this module may replace ``__builtins__``.

    CPython captures the mapping when it creates a function. A helper or a
    caller-side lookup lambda created later can capture another mapping.
    Mutating the shared mapping does not replace it, and local shadowing of
    a builtin keeps its ordinary parameter behavior.
    """
    module = analyzer.analyzed_tree
    known_source = (
        source
        if source.strip()
        else (ast.unparse(module) if isinstance(module, ast.Module) else "")
    )
    # Keep native source diagnostics even when the independently computed
    # project fact already prevents a shared-mapping proof.
    source_may_replace = not known_source or _module_may_replace_builtins(analyzer, known_source)
    if not project_may_replace and not source_may_replace:
        return frozenset()
    names, operations = _captured_mapping_dependencies(nodes, analyzer)
    # Every global lookup can fall back to a captured mapping, which may have
    # arbitrary keys. A list of the interpreter's standard builtins is not a
    # proof that other spellings share the same lookup behavior.
    return (
        module_resolved_names(function, analyzer, names, exact=True) - {"__debug__"}
    ) | operations


def _captured_mapping_dependencies(
    nodes: Sequence[ast.stmt], analyzer: ScopeAnalyzer
) -> Tuple[FrozenSet[str], FrozenSet[str]]:
    """Explicit and implicit mapping reads executed in the block's original frame.

    Nested callable bodies capture their mapping when they are created; their
    defaults still execute here. Generator bodies also have their own frame.
    List, set and dict comprehensions execute inline on Python 3.12+, so their
    reads must remain safe on those interpreters even when Towel runs on 3.11.
    Compiler operations consult their mapping key independently of lexical
    names: a local called ``__import__`` does not affect an import statement.
    """
    names: Set[str] = set()
    operations: Set[str] = set()
    pending: List[Tuple[ast.AST, FrozenSet[str]]] = [(node, frozenset()) for node in nodes]
    postponed = _postpones_annotations(analyzer.analyzed_tree)
    while pending:
        node, bound = pending.pop()
        if isinstance(node, ast.Name):
            if isinstance(node.ctx, ast.Load) and node.id not in bound:
                names.add(node.id)
            continue
        if isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name):
            if node.target.id not in bound:
                names.add(node.target.id)
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            operations.add("__import__")
            continue
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            generic_bound = bound | type_parameter_names(node)
            if not isinstance(node, ast.Lambda):
                pending.extend((expression, bound) for expression in node.decorator_list)
            if isinstance(node, ast.ClassDef):
                operations.add("__build_class__")
                pending.extend((expression, generic_bound) for expression in node.bases)
                pending.extend((keyword.value, generic_bound) for keyword in node.keywords)
            else:
                pending.extend((expression, generic_bound) for expression in node.args.defaults)
                pending.extend(
                    (expression, generic_bound)
                    for expression in node.args.kw_defaults
                    if expression is not None
                )
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and not postponed:
                    pending.extend(
                        (expression, generic_bound) for expression in annotation_expressions(node)
                    )
            continue
        if isinstance(node, ast.GeneratorExp):
            pending.append((node.generators[0].iter, bound))
            continue
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp)):
            pending.append((node.generators[0].iter, bound))
            comprehension_bound = bound | comprehension_targets(node)
            pending.extend(
                (generator.iter, comprehension_bound) for generator in node.generators[1:]
            )
            pending.extend((generator.target, comprehension_bound) for generator in node.generators)
            pending.extend(
                (condition, comprehension_bound)
                for generator in node.generators
                for condition in generator.ifs
            )
            pending.extend(
                (expression, comprehension_bound) for expression in comprehension_results(node)
            )
            continue
        if isinstance(node, ast.AnnAssign):
            # Function-local variable annotations never execute.
            pending.append((node.target, bound))
            if node.value is not None:
                pending.append((node.value, bound))
            continue
        pending.extend((child, bound) for child in ast.iter_child_nodes(node))
    return frozenset(names), frozenset(operations)


def module_resolved_names(
    function: FunctionNode,
    analyzer: "ScopeAnalyzer",
    names: AbstractSet[str],
    *,
    exact: bool = False,
) -> FrozenSet[str]:
    """Of ``names``, those a read inside ``function`` resolves at module scope or nowhere.

    A name the function binds anywhere is its local everywhere in it, and a
    name an enclosing function binds is a cell; either read is not the
    module's. The annotation scopes of generic functions and classes bind
    their type parameters too. Class attributes do not count.
    Anything else reaches the shared module namespace, then the builtin
    mapping captured separately by each function at its creation. Preserving
    that fallback requires the separate mapping guard. A comprehension's
    target counts as a function's local unless ``exact``
    (``_lexical_name_scopes``): the answer then under-counts module names,
    which only declines.
    """
    resolved = set(names)
    module_only: Set[str] = set()
    for scope in _lexical_name_scopes(function, analyzer, exact=exact):
        module_only.update(scope.global_names & resolved)
        resolved -= (scope.local_names | scope.type_parameters) - module_only
        if isinstance(scope.node, ast.ClassDef) and "__class__" not in module_only:
            # Only crossing an actual class boundary supplies its implicit
            # cell. A plain function can instead fall back to this arbitrary
            # key in its captured builtin mapping. Nearer global declarations
            # bypass the class cell just as they bypass enclosing locals.
            resolved.discard("__class__")
    return frozenset(resolved)


def function_scope_names(
    function: FunctionNode, analyzer: "ScopeAnalyzer", block: Sequence[ast.stmt]
) -> FrozenSet[str]:
    """The names ``block`` mentions that a read inside ``function`` resolves in a function scope.

    ``function``'s own locals and parameters, and an enclosing function's
    cells: the complement, among the names the block mentions, of
    ``module_resolved_names``, resolved exactly, so that a comprehension's
    target is not taken for the function's local. ``__class__`` is left
    out: a method helper compiled in the class the block's method is
    defined in has that cell too. The instantiation check tells by these
    which of the block's free names its helper can read only as arguments.
    """
    names = {
        name
        for statement in block
        for node in ast.walk(statement)
        for name in (
            [node.id]
            if isinstance(node, ast.Name)
            else node.names if isinstance(node, ast.Nonlocal) else []
        )
    }
    # Around an expression candidate a comprehension's targets are its own.
    module = module_resolved_names(function, analyzer, names, exact=True) - comprehension_locals(
        block
    )
    return frozenset(names - module - {"__class__"})


def _module_parents(module: ast.Module) -> Dict[ast.AST, ast.AST]:
    """Each node's parent in ``module``, computed once per tree.

    Top-level statements are absent: their parent is the module, and holding
    the module as a value would pin the weakly held key forever.
    """
    parents = _MODULE_PARENTS.get(module)
    if parents is None:
        parents = {
            child: parent
            for parent in ast.walk(module)
            if parent is not module
            for child in ast.iter_child_nodes(parent)
        }
        _MODULE_PARENTS[module] = parents
    return parents


_SCOPE_NODES = (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)


def _within_class(parents: Dict[ast.AST, ast.AST], node: ast.AST) -> bool:
    """Whether a class body encloses ``node`` at any depth."""
    current = parents.get(node)
    while current is not None:
        if isinstance(current, ast.ClassDef):
            return True
        current = parents.get(current)
    return False


def _statement_within(
    parents: Dict[ast.AST, ast.AST], enclosing: ast.AST, node: ast.AST
) -> ast.stmt:
    """The statement of ``enclosing``'s own flow (at any depth) that contains ``node``.

    Climbs from ``node`` until the next parent is ``enclosing``; a class body on
    the way is a statement of the enclosing function like any other.
    """
    current = node
    while parents.get(current) is not enclosing:
        current = parents[current]
    if not isinstance(current, ast.stmt):
        raise ValueError("a definition is a statement of its enclosing function")
    return current


def _top_level_statement(parents: Dict[ast.AST, ast.AST], node: ast.AST) -> ast.stmt:
    current = node
    while current in parents:
        current = parents[current]
    if not isinstance(current, ast.stmt):
        raise ValueError("a definition is a statement of its module")
    return current


_MODULE_BOUND_BEFORE: "WeakKeyDictionary[ast.AST, Dict[int, FrozenSet[str]]]" = WeakKeyDictionary()


def _module_names_bound_before(module: ast.Module, statement: ast.stmt) -> FrozenSet[str]:
    """Module names bound on every path before ``statement`` and never deleted.

    A binding inside ``try``, a branch without an else (``if TYPE_CHECKING``),
    a loop, or a ``match`` case is not on every path; an ``except ... as``
    name is unbound when its handler exits. A name a module-level ``del``
    removes, or that a function declares ``global`` and deletes, may be
    unbound whenever the function runs.
    """
    by_index = _MODULE_BOUND_BEFORE.get(module)
    if by_index is None:
        by_index = {}
        _MODULE_BOUND_BEFORE[module] = by_index
    index = next(i for i, item in enumerate(module.body) if item is statement)
    known = by_index.get(index)
    if known is not None:
        return known
    bound = definitely_bound_after(module.body[:index]) or set()
    deleted = set(_deleted_names(module.body))
    for node in ast.walk(module):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            declared = {
                name
                for item in walk_own_scope(node)
                if isinstance(item, ast.Global)
                for name in item.names
            }
            if declared:
                deleted |= declared & set(_deleted_names(node.body))
    result = frozenset(bound - deleted)
    by_index[index] = result
    return result


def passes_lambdas_through(expressions: Sequence[Tuple[int, ast.AST]]) -> bool:
    """Whether every argument of a parameter is a lambda that takes nothing.

    Only the unifier makes such a parameter (``Unifier._unify_thunks``), for
    a lambda each block hands to a call, makes at most once per run, and
    holds once. Making it at the call site instead is unobservable: a lambda
    that takes nothing evaluates nothing when it is made and cannot fail, it
    closes over the same variables of the same function as the block's. So
    it is passed as it is; a thunk around it would be the
    ``lambda: __param_0()`` the unifier avoided.
    """
    return all(
        isinstance(expression, ast.Lambda)
        and not (
            expression.args.posonlyargs
            or expression.args.args
            or expression.args.kwonlyargs
            or expression.args.vararg
            or expression.args.kwarg
        )
        for _block_idx, expression in expressions
    )


def has_impure_eager_parameters(
    substitution: "Substitution", by_value: Sequence[AbstractSet[str]]
) -> bool:
    """Whether any eagerly passed parameter argument may be observable when hoisted.

    ``by_value`` gives the names each site may evaluate at the call
    (``BlockAnalysis._by_value_names``). Lambda-lifted parameters and forwarded
    callees are evaluated inside the helper at the original position, so any
    expression is acceptable there, and a lambda passed through is made the
    same way at the call site (``passes_lambdas_through``). A callee passed
    by value (``Substitution.callees_by_value``) is an argument like any
    other and is checked as one. Call this after extraction, which is when
    callee parameters are known.
    """
    deferred = set(substitution.function_params) | set(substitution.inlined_parameters)
    if not substitution.callees_by_value:
        deferred |= set(substitution.params_used_as_callee)
    return any(
        not is_eagerly_evaluable(expression, by_value[block_idx])
        for name, expressions in substitution.param_expressions.items()
        if name not in deferred and not passes_lambdas_through(expressions)
        for block_idx, expression in expressions
    )


def defer_uncertain_free_variables(
    substitution: Substitution,
    free_variables: AbstractSet[str],
    blocks: Sequence[Sequence[ast.stmt]],
    renames: Sequence[Dict[str, str]],
    by_value: Sequence[AbstractSet[str]],
    *,
    already_deferred: AbstractSet[str] = frozenset(),
) -> Set[str]:
    """Pass free variables that the call site may not read by value as thunks.

    A free variable read only on some path inside the block must be read
    where the block read it unless the call site resolves it on every path
    (``available_argument_names``): a local bound only on some path before
    the block, a module name the module binds later or nowhere, or a cell of
    an enclosing function not yet filled would raise at the eager call where
    the block raised only on the path that read it. The thunk keeps the
    timing. Cells and rebindable module names also need a thunk when already
    bound. A joining site keeps thunks that the existing helper requires.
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

    # A parameter whose argument is a bare local name is read eagerly too.
    deferred = set(substitution.function_params) | set(substitution.params_used_as_callee)
    for parameter, expressions in substitution.param_expressions.items():
        if parameter in deferred:
            continue
        if any(
            isinstance(expression, ast.Name) and expression.id not in by_value[index]
            for index, expression in expressions
            if index < len(blocks)
        ):
            substitution.function_params[parameter] = []

    remaining = set(free_variables)
    for name in sorted(free_variables | already_deferred):
        if name not in already_deferred and all(
            spelling(index, name) in by_value[index] for index in range(len(blocks))
        ):
            continue
        parameter = _fresh_parameter_name(substitution, blocks)
        for index in range(len(blocks)):
            substitution.add_mapping(
                index, ast.Name(id=spelling(index, name), ctx=ast.Load()), parameter
            )
        substitution.function_params[parameter] = []
        remaining.discard(name)
    return remaining


def _fresh_parameter_name(substitution: Substitution, blocks: Sequence[Sequence[ast.stmt]]) -> str:
    taken = set(substitution.param_expressions) | {
        node.id
        for block in blocks
        for statement in block
        for node in ast.walk(statement)
        if isinstance(node, ast.Name)
    }
    name, _ = fresh_parameter_name(taken)
    return name


def defer_impure_parameters(
    substitution: "Substitution",
    template_block: Iterable[ast.AST],
    by_value: Sequence[AbstractSet[str]],
    *,
    callees_by_value: bool = False,
) -> None:
    """Turn parameters whose arguments cannot be hoisted into zero-argument thunks.

    The helper then evaluates ``__param_n()`` at the original position, as often
    and as conditionally as the block did. ``by_value`` gives, per block, the
    names an argument may read at its call: those the call resolves, less
    those the helper's own code may rebind before the block read them
    (``BlockAnalysis._by_value_names``). Parameters already lambda-lifted keep
    their arguments, and a lambda passed through needs no thunk
    (``passes_lambdas_through``).

    A parameter the helper only calls is, in strict mode, forwarded lazily by
    the extractor and needs no thunk. With ``callees_by_value`` (relaxed
    mode) a callee is an argument like any other: a name the site is sure to
    resolve is passed as it is (``helper(parse_user, path)``), and any other
    expression becomes a thunk the helper calls where the block looked the
    callee up (``__param_0()(user_id)``), which the inlining pass turns
    back into a value where it can. The choice is recorded on the
    substitution for the extractor.
    """
    substitution.callees_by_value = callees_by_value
    callees: Set[str] = set()
    if not callees_by_value:
        for statement in template_block:
            for node in ast.walk(statement):
                if isinstance(node, ast.Call):
                    parameter = substitution.get_param_for_expr(0, node.func)
                    if parameter is not None:
                        callees.add(parameter)
    for name, expressions in substitution.param_expressions.items():
        if (
            name in substitution.function_params
            or name in callees
            or passes_lambdas_through(expressions)
        ):
            continue
        if any(
            not is_eagerly_evaluable(expression, by_value[block_idx])
            for block_idx, expression in expressions
        ):
            substitution.function_params[name] = []


def thunk_reads_possibly_unbound_local(
    call: ast.AST, local: AbstractSet[str], available: AbstractSet[str]
) -> bool:
    """Whether a thunk in ``call`` reads a local of the site's function that may be unbound.

    ``local`` is that function's ``own_scope_locals``, which every call site of
    every pair asks for, so the caller keeps it; ``available`` is what the
    site has bound on every path.

    A thunk keeps a read where the block had it, so the name is looked up only
    on the path that reads it; that is why a local bound on some paths only is
    passed as one. The lookup is not the same, though. The block read the name
    as a local of its function, and an unbound local raises
    ``UnboundLocalError``; the thunk reads it as a free variable of a lambda,
    and an unfilled closure cell raises ``NameError``, with a different
    message. ``UnboundLocalError`` is the subclass, so a handler for it, or an
    ``isinstance`` test, no longer matches. No thunk can raise the original
    error without restating the interpreter's message, so such a call site is
    declined. A module name or an enclosing function's cell reads the same way
    from both places and is not a concern here.
    """
    for node in ast.walk(call):
        if isinstance(node, ast.Lambda):
            reader = FreeNameCollector()
            reader.visit(node)
            if (reader.used & local) - available:
                return True
    return False


def captured_comprehension_changes_enclosing_cell(
    analyzer: "ScopeAnalyzer", function: FunctionNode, nodes: Sequence[ast.stmt]
) -> bool:
    """Keep an inlined comprehension's captured target in its original free-cell frame.

    On Python 3.12/3.13 a target captured by a lambda or generator can be both a local
    cell and an enclosing free cell of its containing function. Moving
    the comprehension to a helper removes that topology and changes the
    caller's ordinary reads, including its errors. Refuse on every host
    version so generated projects preserve the supported interpreters.
    """
    references = frozenset(function_names(function).references)
    outer = references - own_scope_locals(function)
    outer -= module_resolved_names(function, analyzer, outer, exact=True)
    if not outer:
        return False
    pending: List[ast.AST] = list(nodes)
    while pending:
        node = pending.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            pending.extend(evaluated_before_definition(node))
            if isinstance(node, ast.ClassDef):
                pending.extend([*node.bases, *(keyword.value for keyword in node.keywords)])
            elif isinstance(
                node, (ast.FunctionDef, ast.AsyncFunctionDef)
            ) and not _postpones_annotations(analyzer.analyzed_tree):
                pending.extend(annotation_expressions(node))
            continue
        if isinstance(node, ast.GeneratorExp):
            # Its body has a separate frame; the first iterable runs here.
            if node.generators:
                pending.append(node.generators[0].iter)
            continue
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp)):
            targets = comprehension_targets(node) & outer
            if targets:
                scope = analyzer.node_scopes.get(node)
                for closure in ast.walk(node):
                    if isinstance(closure, ast.Lambda):
                        parts: List[ast.AST] = [closure.body]
                    elif isinstance(closure, ast.GeneratorExp):
                        # The first iterable is evaluated before this closure exists.
                        parts = [
                            *comprehension_results(closure),
                            *(generator.iter for generator in closure.generators[1:]),
                            *(
                                condition
                                for generator in closure.generators
                                for condition in generator.ifs
                            ),
                        ]
                    else:
                        continue
                    own = nested_scope_names(closure).local
                    captured = {name for part in parts for name in free_reads(part, own)} & targets
                    if not captured:
                        continue
                    for read in (read for part in parts for read in ast.walk(part)):
                        if (
                            not isinstance(read, ast.Name)
                            or not isinstance(read.ctx, ast.Load)
                            or read.id not in captured
                        ):
                            continue
                        binding = analyzer.identifier_bindings.get(read)
                        if scope is None or binding is None or binding.scope_id == scope.scope_id:
                            return True
        pending.extend(ast.iter_child_nodes(node))
    return False


def thunk_meets_an_inlined_comprehension(
    call: ast.AST, function: FunctionNode, analyzer: "ScopeAnalyzer"
) -> FrozenSet[str]:
    """The names a lambda in ``call`` reads that an inlined comprehension of ``function`` rebinds.

    From Python 3.12 a list, set or dict comprehension is compiled into the
    frame of the function that holds it (PEP 709). Where the function reads
    a name from an enclosing function and one of those comprehensions binds
    the same name as its target, a lambda of the function that reads the
    name finds its cell empty: CPython 3.12 and 3.13 raise ``NameError``
    ("cannot access free variable"), where 3.11 reads the enclosing
    function's value. A thunk the call hands its helper is such a lambda
    where the block had none, so the call site is declined. A name that is
    the function's own local, or its module's, reads alike from the thunk.
    """
    lambdas = [node for node in ast.walk(call) if isinstance(node, ast.Lambda)]
    if not lambdas:
        return frozenset()
    rebound = {
        name
        for statement in function.body
        for node in walk_own_frame(statement)
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp))
        for name in comprehension_targets(node)
    }
    read = set().union(*(free_reads(node) for node in lambdas)) & rebound
    if not read:
        return frozenset()
    return frozenset(
        read
        - own_scope_locals(function)
        - module_resolved_names(function, analyzer, read, exact=True)
    )


def builtins_passed(
    call: ast.AST,
    helper_name: str,
    function: FunctionNode,
    analyzer: "ScopeAnalyzer",
    *,
    permitted: AbstractSet[int] = frozenset(),
) -> FrozenSet[str]:
    """The builtins that ``call``, standing in ``function``, hands the helper ``helper_name``.

    No helper takes a builtin as a parameter: ``helper(rows, len)`` would
    surprise every reader. A builtin is handed over when an argument, or the
    value a lambda argument returns, is a name that the site reads from the
    builtins, bare or inside a literal tuple, list, set or dict:
    ``lambda: __import__`` and ``(int, str)`` are, ``lambda: len(rows)``
    is not, since it hands over what ``len`` computed. A name the site's
    function or an enclosing one binds is its own local and is not a
    builtin; one the site's module binds is counted all the same, being
    spelled as a builtin. The positional arguments at ``permitted`` are not
    counted: ``parameterize_builtins`` lets a site pass a builtin there, as
    its binding of a free variable (``free_variable_positions``).
    """
    handed: Set[str] = set()
    for node in ast.walk(call):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id == helper_name:
                arguments = [
                    argument for index, argument in enumerate(node.args) if index not in permitted
                ]
                for argument in [*arguments, *(keyword.value for keyword in node.keywords)]:
                    handed |= _builtin_values(argument, frozenset())
    return module_resolved_names(function, analyzer, handed) if handed else frozenset()


def free_variable_positions(
    param_order: Mapping[str, int], substitution: "Substitution"
) -> FrozenSet[int]:
    """Where a generated call passes a free variable of the blocks, as its site spells it.

    A parameter the substitution does not map is a free variable passed
    eagerly; one it maps to the same bare name at every site is a free
    variable passed as a thunk, because a site may not have bound it by the
    time of the call (``_thunk_uncertain_free_variables``). Every other
    parameter is a difference between the blocks, passed as a value or a
    thunk of one.
    """
    positions: Set[int] = set()
    for name, index in param_order.items():
        expressions = substitution.param_expressions.get(name)
        if expressions is None:
            positions.add(index)
            continue
        spellings = {
            expression.id if isinstance(expression, ast.Name) else None
            for _, expression in expressions
        }
        if len(spellings) == 1 and None not in spellings:
            positions.add(index)
    return frozenset(positions)


def _builtin_values(node: ast.expr, shadowed: FrozenSet[str]) -> Set[str]:
    """The builtin spellings that are ``node``'s value or its literal container's members."""
    if isinstance(node, ast.Lambda):
        return _builtin_values(node.body, shadowed | frozenset(parameter_names(node.args)))
    if isinstance(node, ast.Name):
        return {node.id} if node.id in BUILTIN_NAMES and node.id not in shadowed else set()
    if isinstance(node, ast.Starred):
        return _builtin_values(node.value, shadowed)
    members: List[ast.expr] = []
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        members = list(node.elts)
    elif isinstance(node, ast.Dict):
        members = [*(key for key in node.keys if key is not None), *node.values]
    return set().union(*(_builtin_values(member, shadowed) for member in members))


def own_scope_locals(function: FunctionNode) -> FrozenSet[str]:
    """The names that are locals of ``function``'s own scope, exactly.

    ``locally_bound_names`` over-approximates on purpose and counts a
    comprehension's loop variable, which is a local of the comprehension: a
    read of that name in the function is a global lookup, and reads the same
    from a thunk, unless it is an enclosing function's cell that an inlined
    comprehension rebinds (``thunk_meets_an_inlined_comprehension``). A
    walrus inside a comprehension does bind in the function, and a
    ``global`` or ``nonlocal`` declaration makes a name no local at all.
    Memoized per function node, which analysis never mutates.
    """
    local: FrozenSet[str] = memoized_per_node(_OWN_SCOPE_LOCALS, function, _own_scope_locals_of)
    return local


_OWN_SCOPE_LOCALS: "WeakKeyDictionary[ast.AST, FrozenSet[str]]" = WeakKeyDictionary()


def _own_scope_locals_of(node: ast.AST) -> FrozenSet[str]:
    function = cast(FunctionNode, node)
    names: Set[str] = set(parameter_names(function.args))
    declared: Set[str] = set()
    pending: List[ast.AST] = list(function.body)
    while pending:
        node = pending.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
            # What a definition evaluates where it stands runs in this scope:
            # decorators, defaults, annotations, bases and keywords.
            pending.extend(node.decorator_list)
            if isinstance(node, ast.ClassDef):
                pending.extend([*node.bases, *node.keywords])
            else:
                pending.extend([node.args, *([node.returns] if node.returns else [])])
            continue  # a nested scope binds its own names
        if isinstance(node, ast.Lambda):
            pending.append(node.args)
            continue
        if isinstance(node, ast.comprehension):
            pending.extend([node.iter, *node.ifs])  # the target is the comprehension's own
            continue
        if isinstance(node, (ast.Global, ast.Nonlocal)):
            declared.update(node.names)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            names.add(node.id)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            names.update(import_binding_names(node))
        elif isinstance(node, ast.ExceptHandler) and node.name:
            names.add(node.name)
        elif isinstance(node, ast.match_case):
            names.update(pattern_capture_names(node.pattern))
        pending.extend(ast.iter_child_nodes(node))
    return frozenset(names - declared)


def moves_scope_declaration(function: FunctionNode, nodes: Iterable[ast.AST]) -> bool:
    """Whether the block carries a ``global``/``nonlocal`` declaration the caller still needs.

    A declaration inside the block moves into the helper with it. Any remaining
    use of that name in the caller then silently becomes a local access. Only
    declarations at the block's own scope count; a nested function's own
    declarations move with that function.
    """
    block = tuple(nodes)
    extracted = {child for statement in block for child in ast.walk(statement)}
    declared: Set[str] = set()
    for statement in block:
        for node in walk_own_scope(statement):
            if isinstance(node, (ast.Global, ast.Nonlocal)):
                declared.update(node.names)
    if not declared:
        return False
    for node in ast.walk(function):
        if node in extracted or node is function:
            continue
        if isinstance(node, ast.Name) and node.id in declared:
            return True
        if isinstance(node, (ast.Global, ast.Nonlocal)) and declared & set(node.names):
            return True
    return False


def walk_own_scope(node: ast.AST) -> Iterable[ast.AST]:
    """Yield nodes of ``node`` without entering nested function or class scopes."""
    pending = [node]
    while pending:
        current = pending.pop()
        yield current
        if isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        pending.extend(ast.iter_child_nodes(current))


def walk_own_frame(node: ast.AST) -> Iterable[ast.AST]:
    """Yield the nodes of ``node`` that run in its function's own frame.

    Those of ``walk_own_scope``, and what a nested definition evaluates where
    it stands: its decorators, defaults, annotations, and a class's bases and
    keywords. A comprehension there is inlined into this frame (PEP 709)
    like one in the body.
    """
    pending = [node]
    while pending:
        current = pending.pop()
        yield current
        if isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            pending.extend(evaluated_before_definition(current))
            if not isinstance(current, ast.Lambda):
                pending.extend(annotation_expressions(current))
            continue
        if isinstance(current, ast.ClassDef):
            pending.extend(evaluated_before_definition(current))
            pending.extend([*current.bases, *(keyword.value for keyword in current.keywords)])
            continue
        pending.extend(ast.iter_child_nodes(current))
