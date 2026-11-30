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

"""Keep the frame a moved ``warnings.warn`` names.

A helper puts one frame between a moved ``warnings.warn`` call and the function
it came from. The helper is in that function's file and is called directly by
it, so raising the call's ``stacklevel`` from ``s`` to ``s + 1`` makes the
warnings machinery, which starts at the caller of ``warn`` and steps ``s - 1``
frames up, land on the frame it landed on before: its first step goes from the
helper to the original function, and the rest are the steps it took before
(skipping importlib's internal frames treats both frames alike, since they share
a file). With ``s`` 1, the default, the warning names the original function at
the line of its helper call. The argument holds for ``s >= 1`` only.

So a block is moved only when every ``warnings.warn`` in it can be adjusted
that way (``stacklevel_refusal`` says why not), and the helper's calls are then
adjusted once (``with_kept_warning_frames``). What an expression denotes is
decided by the module's bindings (``WarningBindings``), never by how it is
spelled: the one reference Towel proves is a direct call of ``warnings.warn``,
and any other use of the warnings module, of ``warn`` or ``warn_explicit``, or
of a name that might be one of them, is refused. KNOWN_LIMITATIONS ("Warnings")
states the conditions for users; tests/test_warning_stacklevel.py checks the
argument on the interpreter it runs on.
"""

from __future__ import annotations

import ast
import builtins
import copy
from dataclasses import dataclass, field
import enum
from types import MappingProxyType
from typing import (
    TYPE_CHECKING,
    Dict,
    FrozenSet,
    Iterable,
    Iterator,
    List,
    Mapping,
    Optional,
    Sequence,
    Set,
    Tuple,
    Union,
)
from weakref import WeakKeyDictionary

from .class_private import (
    _TYPE_PARAMETERS,
    is_class_private,
    mangling_prefix,
    rewritten_identifiers,
)
from .exceptions import RefactoringError
from .models import FunctionNode

if TYPE_CHECKING:
    from .scope_analyzer import ScopeAnalyzer

_LARGEST_LEVEL = 2**31 - 2
"""The largest literal that still fits a 32-bit ``Py_ssize_t`` after the added frame."""

_STACKLEVEL_POSITION = 2
"""``warnings.warn(message, category, stacklevel, source)``."""

_FRAME_BOUNDARIES: Tuple[type, ...] = (
    ast.FunctionDef,
    ast.AsyncFunctionDef,
    ast.ClassDef,
    ast.Lambda,
    ast.ListComp,
    ast.SetComp,
    ast.DictComp,
    ast.GeneratorExp,
) + tuple(getattr(ast, kind) for kind in ("TypeAlias",) if hasattr(ast, kind))
"""The nodes whose code may run in a frame other than the code around them.

``TypeAlias`` (``type _T = ...``, Python 3.12+; 3.11's AST has no such class).
"""


def _opens_a_frame(node: ast.AST) -> bool:
    """Whether code inside ``node`` may run in a frame other than the code around it.

    The one frame-boundary test. Functions (generators and coroutines among
    them), lambdas, class bodies and generator expressions run in frames of
    their own, called by whoever calls them; a ``type`` statement's value, type
    parameter bounds and defaults run in frames of their own, when whoever
    reads them reads them (PEP 695); list, set and dict comprehensions
    do too before Python 3.12 and run in the enclosing frame from 3.12 (PEP 709).
    Each counts as a boundary on every version, so the two directions it is used
    in stay conservative: a ``warnings.warn`` past a boundary in a block is not
    in the helper's own frame (refused), and a callee's code past a boundary is
    still the callee's (``frame_counting`` reads it).
    """
    return isinstance(node, _FRAME_BOUNDARIES)


class UnadjustableStacklevel(RefactoringError):
    """Moving the code would change the frame one of its warnings names."""


class Denotation(enum.Enum):
    """What a name or attribute chain may evaluate to, when it is anything warnings-related."""

    MODULE = "the warnings module"
    WARN = "warnings.warn"
    WARN_EXPLICIT = "warnings.warn_explicit"
    UNKNOWN = "possibly the warnings module or one of its functions"


_FRAME_FREE_ATTRIBUTES = frozenset(
    {
        "catch_warnings",
        "defaultaction",
        "filters",
        "filterwarnings",
        "formatwarning",
        "onceregistry",
        "resetwarnings",
        "showwarning",
        "simplefilter",
        "WarningMessage",
    }
)
"""Attributes of the warnings module that neither issue a warning nor give access to one that does.

Every other attribute (``deprecated`` and ``_deprecated`` count frames, and
``__dict__`` holds ``warn``) is treated as possibly ``warn``.
"""

_BUILTINS = frozenset(dir(builtins))


def _bound_before_the_module_runs(name: str) -> bool:
    """Whether code can read ``name`` though no statement of the module binds it.

    The builtins, and every dunder: import sets ``__file__``, ``__path__`` and
    the rest, and the compiler binds ``__annotate__`` and
    ``__conditional_annotations__`` in an annotated module or class (PEP 649,
    Python 3.14+), ``__class__`` in a method, ``__module__`` and
    ``__qualname__`` in a class body, with more in each new version.

    The resolver joins a name's bindings across every scope, which can only add
    doubt, so it is sound as long as it sees every binding; these are the ones
    the module's code does not show. A name bound locally in one function to
    ``warn`` is still the builtin (or the compiler's binding) in another.
    """
    return name in _BUILTINS or (name.startswith("__") and name.endswith("__"))


_WARN_FUNCTIONS: Mapping[str, Denotation] = MappingProxyType(
    {"warn": Denotation.WARN, "warn_explicit": Denotation.WARN_EXPLICIT}
)


def _attribute_denotation(base: Optional[Denotation], attribute: str) -> Optional[Denotation]:
    """What ``base.attribute`` denotes, for ``base`` denoting ``base``."""
    if base is None:
        return None
    if base is Denotation.MODULE or base is Denotation.UNKNOWN:
        if attribute in _FRAME_FREE_ATTRIBUTES:
            return None
        if base is Denotation.MODULE:
            return _WARN_FUNCTIONS.get(attribute, Denotation.UNKNOWN)
        return Denotation.UNKNOWN
    if base is Denotation.WARN or base is Denotation.WARN_EXPLICIT:
        return Denotation.UNKNOWN
    raise AssertionError(base)


@dataclass(frozen=True)
class WarningBindings:
    """What one module binds to the warnings module and its warning functions.

    ``names`` maps each name the module binds (by import, import-as,
    from-import, or assignment to the name in any scope) to the warnings
    module, ``warn`` or ``warn_explicit`` to what it denotes; a name also bound
    to anything else (a builtin of that name included), or to something
    unknown, is ``UNKNOWN``. ``escapes`` says
    one of them reaches something other than a name (an argument, an attribute,
    a container, a return value), where any code could reach it.
    ``frame_counting`` names the module's functions whose own code may name a
    frame above them.
    """

    names: Mapping[str, Denotation] = field(default_factory=lambda: MappingProxyType({}))
    escapes: bool = False
    frame_counting: FrozenSet[str] = frozenset()

    def denotation(self, expression: ast.AST) -> Optional[Denotation]:
        """What ``expression`` denotes, or None when it is provably none of them."""
        if isinstance(expression, ast.Name):
            return self.names.get(expression.id)
        if isinstance(expression, ast.Attribute):
            return _attribute_denotation(self.denotation(expression.value), expression.attr)
        return None


_BINDINGS: "WeakKeyDictionary[ast.AST, WarningBindings]" = WeakKeyDictionary()


def warning_bindings(module: Optional[ast.AST]) -> WarningBindings:
    """The module's ``WarningBindings``, computed once per tree."""
    if module is None:
        return WarningBindings()
    known = _BINDINGS.get(module)
    if known is None:
        known = _bindings_of(module)
        _BINDINGS[module] = known
    return known


Source = Union[Denotation, None, ast.expr]
"""One binding of a name: what it denotes, or the expression assigned to it."""


def _import_sources(
    node: Union[ast.Import, ast.ImportFrom],
) -> Iterator[Tuple[str, Source]]:
    if isinstance(node, ast.Import):
        for alias in node.names:
            root = alias.name.partition(".")[0]
            if root != "warnings":
                yield alias.asname or root, None
            elif alias.asname is None or alias.name == "warnings":
                yield alias.asname or root, Denotation.MODULE
            else:
                yield alias.asname, Denotation.UNKNOWN
        return
    from_warnings = node.level == 0 and node.module == "warnings"
    for alias in node.names:
        if alias.name == "*":
            if from_warnings:
                yield "warn", Denotation.WARN
                yield "warn_explicit", Denotation.WARN_EXPLICIT
                yield "deprecated", Denotation.UNKNOWN
                # And simplefilter and the rest: a binding to something other than warn.
                yield from ((name, None) for name in sorted(_FRAME_FREE_ATTRIBUTES))
            continue
        bound = alias.asname or alias.name
        if not from_warnings or alias.name in _FRAME_FREE_ATTRIBUTES:
            yield bound, None
        else:
            yield bound, _WARN_FUNCTIONS.get(alias.name, Denotation.UNKNOWN)


def _assigned_names(node: ast.AST) -> Optional[Tuple[List[ast.Name], ast.expr]]:
    """The names ``node`` assigns one expression to, when it does nothing else."""
    if isinstance(node, ast.Assign) and all(isinstance(t, ast.Name) for t in node.targets):
        return [t for t in node.targets if isinstance(t, ast.Name)], node.value
    if (
        isinstance(node, ast.AnnAssign)
        and isinstance(node.target, ast.Name)
        and node.value is not None
    ):
        return [node.target], node.value
    return None


def _combined(denotations: Sequence[Optional[Denotation]]) -> Optional[Denotation]:
    """What a name denotes, given what each of its bindings denotes."""
    found = set(denotations)
    if found == {None}:
        return None
    if len(found) == 1:
        (only,) = found
        return only
    return Denotation.UNKNOWN


@dataclass(frozen=True)
class _Spellings:
    """Which identifiers of a module may name one variable, under class-private mangling.

    In the body of ``class Widget`` the compiler stores ``__log`` as
    ``_Widget__log`` (``class_private``), so ``__log`` there and
    ``_Widget__log`` anywhere name one variable, and ``__log`` outside the
    class another. The resolver also reads code no class of the module holds
    yet (a helper before it is placed), so a private spelling stands for
    itself and for every mangled form the module's classes give it; two
    spellings are joined when those overlap.
    """

    prefixes: FrozenSet[str]
    spellings_of: Mapping[str, FrozenSet[str]]
    """Each name a spelling may stand for, with the module's spellings that may stand for it."""

    def names(self, spelling: str) -> FrozenSet[str]:
        """The names ``spelling`` may stand for, by where it is written."""
        if not is_class_private(spelling):
            return frozenset({spelling})
        return frozenset({spelling} | {prefix + spelling for prefix in self.prefixes})

    def sharing(self, spelling: str) -> FrozenSet[str]:
        """``spelling`` and every spelling of the module that may name the variable it names."""
        return frozenset({spelling}).union(
            *(self.spellings_of.get(name, frozenset()) for name in self.names(spelling))
        )

    def closed(self, spellings: FrozenSet[str]) -> FrozenSet[str]:
        return frozenset().union(*(self.sharing(spelling) for spelling in spellings))


def _spellings_of(module: ast.AST, also: Iterable[str]) -> _Spellings:
    """The module's ``_Spellings``, counting ``also`` (names bound by a star import) as spelled."""
    nodes = list(ast.walk(module))
    prefixes = frozenset(
        prefix
        for node in nodes
        if isinstance(node, ast.ClassDef) and (prefix := mangling_prefix(node.name)) is not None
    )
    spelled = {name for node in nodes for name in rewritten_identifiers(node)} | set(also)
    unmapped = _Spellings(prefixes, MappingProxyType({}))
    spellings_of: Dict[str, Set[str]] = {}
    for spelling in spelled:
        for name in unmapped.names(spelling):
            spellings_of.setdefault(name, set()).add(spelling)
    return _Spellings(
        prefixes,
        MappingProxyType({name: frozenset(found) for name, found in spellings_of.items()}),
    )


def _bindings_of(module: ast.AST) -> WarningBindings:
    sources: Dict[str, List[Source]] = {}
    tracked_targets: Set[int] = set()
    other_star_import = False
    for node in ast.walk(module):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            other_star_import |= (
                isinstance(node, ast.ImportFrom)
                and any(alias.name == "*" for alias in node.names)
                and not (node.level == 0 and node.module == "warnings")
            )
            for name, source in _import_sources(node):
                sources.setdefault(name, []).append(source)
            continue
        assigned = _assigned_names(node)
        if assigned is not None:
            targets, value = assigned
            for target in targets:
                tracked_targets.add(id(target))
                sources.setdefault(target.id, []).append(value)
        if id(node) not in tracked_targets:
            for name in _names_bound_by(node):
                sources.setdefault(name, []).append(None)
    for name, found in sources.items():
        if other_star_import or _bound_before_the_module_runs(name):
            # A star import may rebind any name; a builtin is bound before any statement runs.
            found.append(None)
    spellings = _spellings_of(module, sources)
    joined: Dict[str, List[Source]] = {
        spelling: [
            source for other in spellings.sharing(spelling) for source in sources.get(other, ())
        ]
        for spelling in spellings.closed(frozenset(sources))
    }
    names: Dict[str, Denotation] = {}
    while True:
        bindings = WarningBindings(MappingProxyType(dict(names)))
        resolved = {
            name: denotation
            for name, found in joined.items()
            if (
                denotation := _combined(
                    [
                        bindings.denotation(source) if isinstance(source, ast.expr) else source
                        for source in found
                    ]
                )
            )
            is not None
        }
        if resolved == names:
            break
        names = resolved
    bindings = WarningBindings(MappingProxyType(names))
    escapes = any(
        _escapes(reference, parent, in_class, bindings)
        for reference, parent, in_class in _references([module], bindings, into_frames=True)
    )
    reached = _frame_counting_definitions(module, bindings)
    functions, constructors, counting_escapes = _with_aliases(
        module, reached.functions, reached.constructors, spellings
    )
    return WarningBindings(
        bindings.names,
        escapes or reached.unnamed or counting_escapes,
        functions | constructors,
    )


def _counts_frames(body: Sequence[ast.AST], bindings: WarningBindings) -> bool:
    """Whether code in ``body`` may warn about a frame above the one that runs it.

    Through every frame boundary: a warning issued in a comprehension, lambda,
    nested function or class of the callee may name the callee's caller.
    """
    return any(
        not _proved_in_a_callee(reference, parent, bindings)
        for reference, parent, _ in _references(body, bindings, into_frames=True)
    )


_NAMED_DECORATORS = frozenset({"classmethod", "property", "staticmethod"})
"""Builtin decorators whose function is still run only where its name is read."""


@dataclass(frozen=True)
class _FrameCounting:
    """How code reaches the module's frame-counting functions.

    ``functions`` are reached where their name is read (a call, or an
    attribute read of a method or property); ``constructors`` where they are
    called (a class whose ``__init__`` or ``__new__`` counts frames, and those
    names, for ``super().__init__()``). ``unnamed`` says one is reached by code
    no name shows.
    """

    functions: FrozenSet[str]
    constructors: FrozenSet[str]
    unnamed: bool


def _frame_counting_definitions(module: ast.AST, bindings: WarningBindings) -> _FrameCounting:
    """Where calls reach the module's frame-counting functions, by the names that do.

    Followed: a plain ``def``, one decorated only by ``classmethod``,
    ``staticmethod`` or ``property`` (run where its name is read), a module's
    own dunder such as ``__getattr__`` (run only through the module object,
    from outside), a constructor, and a lambda assigned to a name. Any other
    decorator (a setter, a registering decorator), any other dunder method
    (``__call__``, ``__iter__``: run by an operation, not a read of its name)
    and a lambda used as a value are reached by code no name shows.
    """
    bound = {name for node in ast.walk(module) for name in _all_names_bound_by(node)}
    functions: Set[str] = set()
    constructors: Set[str] = set()
    unnamed = False
    for node, parent, in_class in _walk([module], into_frames=True):
        if isinstance(node, ast.Lambda):
            if _counts_frames([node.body], bindings):
                use = _use(node, parent, in_class)
                functions.update(_targets(parent) if use is _Use.NAMED else ())
                # Called where written, it runs below its writer, which is refused or counted.
                unnamed |= use is _Use.OTHER
            continue
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if not _counts_frames(node.body, bindings):
            continue
        dunder = node.name.startswith("__") and node.name.endswith("__")
        named_decorators = all(
            isinstance(d, ast.Name) and d.id in _NAMED_DECORATORS and d.id not in bound
            for d in node.decorator_list
        )
        if not named_decorators:
            unnamed = True
        elif not dunder or isinstance(parent, ast.Module):
            functions.add(node.name)
        elif node.name in ("__init__", "__new__") and isinstance(parent, ast.ClassDef):
            constructors.update((node.name, parent.name))
        else:
            unnamed = True
    return _FrameCounting(frozenset(functions), frozenset(constructors), unnamed)


def _all_names_bound_by(node: ast.AST) -> Iterator[str]:
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        yield from (name for name, _ in _import_sources(node))
    else:
        yield from _names_bound_by(node)


def _with_aliases(
    module: ast.AST,
    functions: FrozenSet[str],
    constructors: FrozenSet[str],
    spellings: _Spellings,
) -> Tuple[FrozenSet[str], FrozenSet[str], bool]:
    """Both sets with every name assigned one of them, and whether a function reaches anything else.

    Calls are matched by name, every spelling of it included (``__old`` in
    ``class Widget`` is ``_Widget__old``), so ``_deprecated = _raw_deprecated``
    (the shape ``merge_module_helpers`` leaves) makes ``_deprecated`` count too; a
    function passed as an argument, stored in a container or attribute, or
    wrapped (a ``functools.partial``) reaches calls no name shows, as ``warn``
    does. A class used as a value (a base, ``isinstance``, an annotation) is
    not counted so: code that constructs it without calling its name is
    outside the promise (KNOWN_LIMITATIONS, "Warnings").
    """
    walked = list(_walk([module], into_frames=True))
    functions, constructors = spellings.closed(functions), spellings.closed(constructors)
    while True:
        uses = [
            (_read_name(node), _use(node, parent, in_class), parent)
            for node, parent, in_class in walked
            if _names_one_of(node, functions | constructors)
        ]

        def assigned(names: FrozenSet[str]) -> FrozenSet[str]:
            return names | spellings.closed(
                frozenset(
                    target
                    for name, use, parent in uses
                    if name in names and use is _Use.NAMED
                    for target in _targets(parent)
                )
            )

        widened = (assigned(functions), assigned(constructors))
        if widened == (functions, constructors):
            escapes = any(use is _Use.OTHER and name in functions for name, use, _ in uses)
            return functions, constructors, escapes
        functions, constructors = widened


def _read_name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    raise AssertionError(node)


def _names_one_of(node: ast.AST, names: FrozenSet[str]) -> bool:
    """Whether ``node`` reads one of ``names``, as a name or, as calls are matched, an attribute."""
    if isinstance(node, ast.Name):
        return isinstance(node.ctx, ast.Load) and node.id in names
    return isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load) and node.attr in names


def _targets(statement: Optional[ast.AST]) -> List[str]:
    assigned = _assigned_names(statement) if statement is not None else None
    return [] if assigned is None else [target.id for target in assigned[0]]


def _names_bound_by(node: ast.AST) -> Iterator[str]:
    """The names ``node`` itself binds, other than by import."""
    if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
        yield node.id
    elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        yield node.name
    elif isinstance(node, ast.arg):
        yield node.arg
    elif isinstance(node, ast.ExceptHandler) and node.name is not None:
        yield node.name
    elif isinstance(node, (ast.MatchAs, ast.MatchStar)) and node.name is not None:
        yield node.name
    elif isinstance(node, ast.MatchMapping) and node.rest is not None:
        yield node.rest
    elif isinstance(node, _TYPE_PARAMETERS):
        # Read by attribute: Python 3.11's AST has no type-parameter classes.
        name: object = getattr(node, "name", None)
        if isinstance(name, str):
            yield name


class _Use(enum.Enum):
    """How the code around a reference uses it."""

    CALLED = "called"
    NAMED = "assigned to a name"
    OTHER = "used as a value"


def _use(reference: ast.AST, parent: Optional[ast.AST], in_class: bool) -> _Use:
    if isinstance(parent, ast.Call) and parent.func is reference:
        return _Use.CALLED
    assigned = _assigned_names(parent) if parent is not None else None
    if assigned is not None and assigned[1] is reference and not in_class:
        # In a class body the assignment binds an attribute, which names cannot follow.
        return _Use.NAMED
    return _Use.OTHER


Reference = Tuple[ast.AST, Optional[ast.AST], bool]
"""A node, its parent (None for a root), and whether it is in a class body's own code."""


def _walk(roots: Sequence[ast.AST], *, into_frames: bool) -> Iterator[Reference]:
    """Every node under ``roots`` with its parent and whether it is in a class body's own code.

    Without ``into_frames`` the walk stays in the roots' own frame.
    """
    pending: List[Reference] = [(root, None, False) for root in reversed(roots)]
    while pending:
        node, parent, in_class = pending.pop()
        yield node, parent, in_class
        if into_frames or not _opens_a_frame(node):
            inner = isinstance(node, ast.ClassDef) or (
                in_class
                and not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda))
            )
            children = reversed(list(ast.iter_child_nodes(node)))
            pending.extend((child, node, inner) for child in children)


def _references(
    roots: Sequence[ast.AST], bindings: WarningBindings, *, into_frames: bool
) -> Iterator[Reference]:
    """The largest expressions under ``roots`` that denote anything warnings-related.

    ``warnings.simplefilter`` denotes nothing warnings-related, so it hides the
    ``warnings`` inside it; ``warnings.warn`` is one reference, not two.
    """
    for node, parent, in_class in _walk(roots, into_frames=into_frames):
        if (
            isinstance(node, (ast.Name, ast.Attribute))
            and not (isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load))
            and not (isinstance(parent, ast.Attribute) and parent.value is node)
            and bindings.denotation(node) is not None
        ):
            yield node, parent, in_class


def _own_nodes(statements: Sequence[ast.AST]) -> Iterator[ast.AST]:
    pending: List[ast.AST] = list(reversed(statements))
    while pending:
        node = pending.pop()
        yield node
        if not _opens_a_frame(node):
            pending.extend(reversed(list(ast.iter_child_nodes(node))))


LevelArgument = Union[ast.keyword, int, None]
"""Where a call gives its stacklevel: a keyword, a positional index, or nowhere."""


def _level_argument(call: ast.Call) -> LevelArgument:
    keyword = next((k for k in call.keywords if k.arg == "stacklevel"), None)
    if keyword is not None:
        return keyword
    return _STACKLEVEL_POSITION if len(call.args) > _STACKLEVEL_POSITION else None


def _level(call: ast.Call) -> Optional[int]:
    """The literal stacklevel ``call`` passes, 1 when it passes none, None when it is not a literal."""
    where = _level_argument(call)
    if where is None:
        return 1
    value = where.value if isinstance(where, ast.keyword) else call.args[where]
    sign = 1
    if isinstance(value, ast.UnaryOp) and isinstance(value.op, (ast.USub, ast.UAdd)):
        sign = -1 if isinstance(value.op, ast.USub) else 1
        value = value.operand
    if isinstance(value, ast.Constant) and isinstance(value.value, int):
        return sign * int(value.value)
    return None


def _warn_call(
    reference: ast.AST, parent: Optional[ast.AST], bindings: WarningBindings
) -> Optional[ast.Call]:
    """The call ``reference`` makes when it is a direct call of ``warnings.warn``."""
    if (
        bindings.denotation(reference) is Denotation.WARN
        and isinstance(parent, ast.Call)
        and parent.func is reference
    ):
        return parent
    return None


def _escapes(
    reference: ast.AST, parent: Optional[ast.AST], in_class: bool, bindings: WarningBindings
) -> bool:
    """Whether a reference may hand ``warnings.warn`` to code that names cannot follow."""
    use = _use(reference, parent, in_class)
    if use is _Use.NAMED:
        return False
    if use is _Use.CALLED:
        # Calling warn or warn_explicit returns None; calling anything else may return anything.
        return bindings.denotation(reference) not in (
            Denotation.WARN,
            Denotation.WARN_EXPLICIT,
        )
    if use is _Use.OTHER:
        return True
    raise AssertionError(use)


def _proved_in_a_callee(
    reference: ast.AST, parent: Optional[ast.AST], bindings: WarningBindings
) -> bool:
    """Whether a reference in a function's own code names that function's frame, whoever calls it.

    ``skip_file_prefixes`` raises a stacklevel of 1 to 2 (Python 3.12+).
    """
    call = _warn_call(reference, parent, bindings)
    return (
        call is not None
        and _level(call) == 1
        and not _unseen_arguments(call)
        and not _skips_files(call)
    )


def _skips_files(call: ast.Call) -> bool:
    return any(k.arg == "skip_file_prefixes" for k in call.keywords)


def _unseen_arguments(call: ast.Call) -> bool:
    return any(isinstance(a, ast.Starred) for a in call.args) or any(
        k.arg is None for k in call.keywords
    )


def _call_refusal(call: ast.Call) -> Optional[str]:
    """Why a ``warnings.warn`` call in the helper's own frame cannot be adjusted."""
    if _unseen_arguments(call):
        return "warnings.warn takes *args or **kwargs"
    if len(call.args) > _STACKLEVEL_POSITION + 2 or (
        len(call.args) > _STACKLEVEL_POSITION and any(k.arg == "stacklevel" for k in call.keywords)
    ):
        return "warnings.warn is called with arguments it does not accept"
    if _skips_files(call):
        return "warnings.warn skips frames by file"
    level = _level(call)
    if level is None:
        return "the stacklevel is not an integer literal"
    if not 1 <= level <= _LARGEST_LEVEL:
        return f"the stacklevel {level} is not one Towel can adjust"
    return None


def _callee_name(callee: ast.AST) -> Optional[str]:
    if isinstance(callee, ast.Name):
        return callee.id
    if isinstance(callee, ast.Attribute):
        return callee.attr
    return None


def _reference_refusal(denotation: Optional[Denotation]) -> str:
    if denotation is Denotation.UNKNOWN or denotation is None:
        return "a name that may be the warnings module or warnings.warn is also bound to something else"
    return f"{denotation.value} is used other than by calling warnings.warn"


def stacklevel_refusal(statements: Sequence[ast.AST], bindings: WarningBindings) -> Optional[str]:
    """Why moving ``statements`` into a helper could change the frame a warning names, or None.

    ``statements`` are a block, or a helper's body, in the module ``bindings``
    describes. Every reference to the warnings module, ``warn``,
    ``warn_explicit`` or a name that may be one of them must be a direct call
    of ``warnings.warn`` in their own frame with a literal stacklevel Towel can
    raise by one; no other call may pass a ``stacklevel`` or reach a function of
    the module that counts frames above itself, nor may an attribute read of
    one's name (a property runs where it is read); nothing is moved from a module
    where ``warn`` escapes into values; and at most one call may use stacklevel
    1, which after the move names the line of the helper call.
    """
    own = {id(node) for node in _own_nodes(statements)}
    adjusted: Set[int] = set()
    at_level_one = 0
    for reference, parent, _ in _references(statements, bindings, into_frames=True):
        call = _warn_call(reference, parent, bindings)
        if call is None:
            return _reference_refusal(bindings.denotation(reference))
        if id(call) not in own:
            return (
                "warnings.warn is called in a nested function, lambda, comprehension or type alias"
            )
        refusal = _call_refusal(call)
        if refusal is not None:
            return refusal
        adjusted.add(id(call))
        at_level_one += _level(call) == 1
    if statements and bindings.escapes:
        # Not only a call: reading a property, an operator or iteration may run it.
        return "warnings.warn reaches a value elsewhere in the module, and any code may reach it"
    adjusted_callees = {
        id(node.func)
        for node in _all_nodes(statements)
        if isinstance(node, ast.Call) and id(node) in adjusted
    }
    for node in _all_nodes(statements):
        if (
            isinstance(node, ast.Attribute)
            and isinstance(node.ctx, ast.Load)
            and node.attr in bindings.frame_counting
            and id(node) not in adjusted_callees
        ):
            # A method's name read, called or not: a property's getter runs on the read.
            return "a function or property the code reads warns about a frame above it"
        if not isinstance(node, ast.Call) or id(node) in adjusted:
            continue
        if any(k.arg == "stacklevel" for k in node.keywords):
            return "a call passes a stacklevel Towel cannot adjust"
        if _callee_name(node.func) in bindings.frame_counting:
            return "a function the code calls warns about a frame above it"
    if at_level_one > 1:
        return "two warnings at stacklevel 1 would name the same line"
    return None


def _all_nodes(statements: Sequence[ast.AST]) -> Iterator[ast.AST]:
    for statement in statements:
        yield from ast.walk(statement)


def moves_unadjustable_stacklevel(
    analyzer: "ScopeAnalyzer", function: FunctionNode, nodes: Sequence[ast.stmt]
) -> bool:
    """The block guard: whether a block's warnings could not keep their frames in a helper."""
    return stacklevel_refusal(nodes, warning_bindings(analyzer.analyzed_tree)) is not None


def holds_warnings(statements: Sequence[ast.AST], bindings: WarningBindings) -> bool:
    """Whether ``statements`` refer to the warnings module or its functions, or may."""
    return any(True for _ in _references(statements, bindings, into_frames=True))


def _own_warn_calls(statements: Sequence[ast.AST], bindings: WarningBindings) -> Iterator[ast.Call]:
    for reference, parent, _ in _references(statements, bindings, into_frames=False):
        call = _warn_call(reference, parent, bindings)
        if call is not None:
            yield call


def at_level_one(statements: Sequence[ast.AST], bindings: WarningBindings) -> bool:
    """Whether ``statements`` call ``warnings.warn`` at stacklevel 1 in their own frame."""
    return any(_level(call) == 1 for call in _own_warn_calls(statements, bindings))


def site_refusal(call_site: ast.AST, bindings: WarningBindings) -> Optional[str]:
    """Why the code written at a call site could change the frame a warning names, or None.

    Its arguments run before the helper, in the original frame, except a
    lambda the helper calls, which runs below the helper's frame. Passing the
    warnings module or one of its functions to the helper is never proved.
    """
    if holds_warnings([call_site], bindings):
        return "the warnings module or one of its functions would be passed to the helper"
    deferred = [node.body for node in ast.walk(call_site) if isinstance(node, ast.Lambda)]
    return stacklevel_refusal(deferred, bindings)


def with_kept_warning_frames(helper: ast.FunctionDef, bindings: WarningBindings) -> ast.FunctionDef:
    """A copy of ``helper`` whose own ``warnings.warn`` calls each pass one more stacklevel.

    Refuses (``UnadjustableStacklevel``) a helper ``stacklevel_refusal`` refuses.
    """
    refusal = stacklevel_refusal(helper.body, bindings)
    if refusal is not None:
        raise UnadjustableStacklevel(refusal)
    adjusted = copy.deepcopy(helper)
    for call in list(_own_warn_calls(adjusted.body, bindings)):
        _add_a_frame(call)
    return adjusted


def _add_a_frame(call: ast.Call) -> None:
    """Raise the literal stacklevel of ``call``, a node of a copy this module owns, by one."""
    level = _level(call)
    if level is None:
        raise UnadjustableStacklevel("the stacklevel is not an integer literal")
    raised = ast.copy_location(ast.Constant(value=level + 1), call)
    where = _level_argument(call)
    if where is None:
        call.keywords.append(ast.copy_location(ast.keyword(arg="stacklevel", value=raised), call))
    elif isinstance(where, ast.keyword):
        where.value = raised
    else:
        call.args[where] = raised
