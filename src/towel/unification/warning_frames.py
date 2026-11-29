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
adjusted once (``with_kept_warning_frames``). KNOWN_LIMITATIONS ("Warnings")
states the conditions for users; tests/test_warning_stacklevel.py checks the
argument on the interpreter it runs on.
"""

from __future__ import annotations

import ast
import copy
from dataclasses import dataclass
from typing import TYPE_CHECKING, FrozenSet, Iterator, List, Optional, Sequence, Set, Union
from weakref import WeakKeyDictionary

from .class_private import _TYPE_PARAMETERS
from .exceptions import RefactoringError
from .models import FunctionNode

if TYPE_CHECKING:
    from .scope_analyzer import ScopeAnalyzer

_LARGEST_LEVEL = 2**31 - 2
"""The largest literal that still fits a 32-bit ``Py_ssize_t`` after the added frame."""

_STACKLEVEL_POSITION = 2
"""``warnings.warn(message, category, stacklevel, source)``."""

_NESTED_SCOPES = (
    ast.FunctionDef,
    ast.AsyncFunctionDef,
    ast.ClassDef,
    ast.Lambda,
    ast.ListComp,
    ast.SetComp,
    ast.DictComp,
    ast.GeneratorExp,
)
"""Code that runs in a frame of its own, whose relation to the helper's frame Towel cannot know."""


class UnadjustableStacklevel(RefactoringError):
    """Moving the code would change the frame one of its warnings names."""


@dataclass(frozen=True)
class WarnSpellings:
    """How one module can reach ``warnings.warn``, and what in it counts frames above itself.

    ``modules`` and ``functions`` are names bound only to the ``warnings``
    module and to ``warnings.warn``; ``ambiguous`` are names bound to one of
    them somewhere and to something else elsewhere. ``frame_counting`` names
    the module's functions whose own code calls ``warnings.warn`` with a
    stacklevel other than 1, so their warning names a frame above them.
    """

    modules: FrozenSet[str] = frozenset()
    functions: FrozenSet[str] = frozenset()
    ambiguous: FrozenSet[str] = frozenset()
    frame_counting: FrozenSet[str] = frozenset()


_SPELLINGS: "WeakKeyDictionary[ast.AST, WarnSpellings]" = WeakKeyDictionary()


def warn_spellings(module: Optional[ast.AST]) -> WarnSpellings:
    """The module's ``WarnSpellings``, computed once per tree."""
    if module is None:
        return WarnSpellings()
    known = _SPELLINGS.get(module)
    if known is None:
        known = _spellings_of(module)
        _SPELLINGS[module] = known
    return known


def _spellings_of(module: ast.AST) -> WarnSpellings:
    to_module: Set[str] = set()
    to_warn: Set[str] = set()
    other: Set[str] = set()
    other_star_import = False
    for node in ast.walk(module):
        if isinstance(node, ast.Import):
            for alias in node.names:
                bound = alias.asname or alias.name.partition(".")[0]
                is_warnings = alias.name == "warnings"
                (to_module if is_warnings else other).add(bound)
        elif isinstance(node, ast.ImportFrom):
            from_warnings = node.level == 0 and node.module == "warnings"
            for alias in node.names:
                if alias.name == "*":
                    if from_warnings:
                        to_warn.add("warn")
                    else:
                        other_star_import = True
                    continue
                bound = alias.asname or alias.name
                (to_warn if from_warnings and alias.name == "warn" else other).add(bound)
        else:
            other.update(_names_bound_by(node))
    if other_star_import:
        other |= to_module | to_warn
    ambiguous = (to_module | to_warn) & other | (to_module & to_warn)
    spellings = WarnSpellings(
        modules=frozenset(to_module - ambiguous),
        functions=frozenset(to_warn - ambiguous),
        ambiguous=frozenset(ambiguous),
    )
    counting = frozenset(
        node.name
        for node in ast.walk(module)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and any(_names_a_frame_above(call, spellings) for call in _own_calls(node.body))
    )
    return WarnSpellings(spellings.modules, spellings.functions, spellings.ambiguous, counting)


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


def _own_calls(statements: Sequence[ast.AST]) -> Iterator[ast.Call]:
    """The calls that run in the frame of the code holding ``statements``."""
    for node in _own_nodes(statements):
        if isinstance(node, ast.Call):
            yield node


def _own_nodes(statements: Sequence[ast.AST]) -> Iterator[ast.AST]:
    pending: List[ast.AST] = list(reversed(statements))
    while pending:
        node = pending.pop()
        yield node
        if not isinstance(node, _NESTED_SCOPES):
            pending.extend(reversed(list(ast.iter_child_nodes(node))))


def _is_warn(callee: ast.AST, names: FrozenSet[str], modules: FrozenSet[str]) -> bool:
    if isinstance(callee, ast.Name):
        return callee.id in names
    return (
        isinstance(callee, ast.Attribute)
        and callee.attr == "warn"
        and isinstance(callee.value, ast.Name)
        and callee.value.id in modules
    )


def _recognized(callee: ast.AST, spellings: WarnSpellings) -> bool:
    return _is_warn(callee, spellings.functions, spellings.modules)


def _maybe_warn(callee: ast.AST, spellings: WarnSpellings) -> bool:
    return _is_warn(callee, spellings.ambiguous, spellings.ambiguous)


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


def _names_a_frame_above(call: ast.Call, spellings: WarnSpellings) -> bool:
    """Whether ``call`` is a ``warnings.warn`` whose warning may name a frame above its caller."""
    if not (_recognized(call.func, spellings) or _maybe_warn(call.func, spellings)):
        return False
    return _level(call) != 1 or _unseen_arguments(call)


def _unseen_arguments(call: ast.Call) -> bool:
    return any(isinstance(a, ast.Starred) for a in call.args) or any(
        k.arg is None for k in call.keywords
    )


def _call_refusal(call: ast.Call) -> Optional[str]:
    """Why a recognized ``warnings.warn`` call in the helper's own frame cannot be adjusted."""
    if _unseen_arguments(call):
        return "warnings.warn takes *args or **kwargs"
    if len(call.args) > _STACKLEVEL_POSITION + 2 or (
        len(call.args) > _STACKLEVEL_POSITION and any(k.arg == "stacklevel" for k in call.keywords)
    ):
        return "warnings.warn is called with arguments it does not accept"
    if any(k.arg == "skip_file_prefixes" for k in call.keywords):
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


def stacklevel_refusal(statements: Sequence[ast.AST], spellings: WarnSpellings) -> Optional[str]:
    """Why moving ``statements`` into a helper could change the frame a warning names, or None.

    ``statements`` are a block, or a helper's body, in the module ``spellings``
    describes. Every way of reaching ``warnings.warn`` in them must be a call in
    their own frame with a literal stacklevel Towel can raise by one; no other
    call may pass a ``stacklevel`` or reach a function of the module that counts
    frames above itself; and at most one call may use stacklevel 1, which after
    the move names the line of the helper call.
    """
    own = {id(node) for node in _own_nodes(statements)}
    adjusted_callees: Set[int] = set()
    at_level_one = 0
    for node in _all_nodes(statements):
        if not isinstance(node, ast.Call):
            continue
        if _maybe_warn(node.func, spellings):
            return "a name that may be warnings.warn is also bound to something else"
        if _recognized(node.func, spellings):
            if id(node) not in own:
                return "warnings.warn is called in a nested function, lambda or comprehension"
            refusal = _call_refusal(node)
            if refusal is not None:
                return refusal
            adjusted_callees.add(id(node.func))
            at_level_one += _level(node) == 1
            continue
        if any(k.arg == "stacklevel" for k in node.keywords):
            return "a call passes a stacklevel Towel cannot adjust"
        if _callee_name(node.func) in spellings.frame_counting:
            return "a function the code calls warns about a frame above it"
    for node in _all_nodes(statements):
        if (_recognized(node, spellings) or _maybe_warn(node, spellings)) and id(
            node
        ) not in adjusted_callees:
            return "warnings.warn is used other than by calling it"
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
    return stacklevel_refusal(nodes, warn_spellings(analyzer.analyzed_tree)) is not None


def holds_warnings(statements: Sequence[ast.AST], spellings: WarnSpellings) -> bool:
    """Whether ``statements`` reach ``warnings.warn`` by any name the module may bind to it."""
    return any(
        _recognized(node, spellings) or _maybe_warn(node, spellings)
        for node in _all_nodes(statements)
    )


def at_level_one(statements: Sequence[ast.AST], spellings: WarnSpellings) -> bool:
    """Whether ``statements`` call ``warnings.warn`` at stacklevel 1 in their own frame."""
    return any(
        _recognized(call.func, spellings) and _level(call) == 1 for call in _own_calls(statements)
    )


def site_refusal(call_site: ast.AST, spellings: WarnSpellings) -> Optional[str]:
    """Why the code written at a call site could change the frame a warning names, or None.

    Its arguments run before the helper, in the original frame, except a
    lambda the helper calls, which runs below the helper's frame.
    """
    if holds_warnings([call_site], spellings):
        return "warnings.warn would be passed to the helper"
    deferred = [node.body for node in ast.walk(call_site) if isinstance(node, ast.Lambda)]
    return stacklevel_refusal(deferred, spellings)


def with_kept_warning_frames(helper: ast.FunctionDef, spellings: WarnSpellings) -> ast.FunctionDef:
    """A copy of ``helper`` whose own ``warnings.warn`` calls each pass one more stacklevel.

    Refuses (``UnadjustableStacklevel``) a helper ``stacklevel_refusal`` refuses.
    """
    refusal = stacklevel_refusal(helper.body, spellings)
    if refusal is not None:
        raise UnadjustableStacklevel(refusal)
    adjusted = copy.deepcopy(helper)
    for call in list(_own_calls(adjusted.body)):
        if _recognized(call.func, spellings):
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
