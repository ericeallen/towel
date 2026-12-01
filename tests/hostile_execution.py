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

"""How the hostile batteries execute a fixture before and after refactoring.

Both batteries compare the same observation of a program: its exit status,
everything it printed to stdout, and the last line of stderr, which names
the exception when it died. Earlier stderr lines hold the traceback, whose
file paths and line numbers legitimately differ after an extraction. The
program runs in an emptied environment so nothing on the developer's PATH
or in their shell variables can reach it.

Both also compare what every module shows the code that imports it
(:func:`module_faces`), since a program's own output is only the part of
its behaviour the fixture happens to print: a name an extraction adds or
rebinds reaches every consumer, and every module that star-imports it. And
they compare the scope of every name in every function the refactoring kept
(:func:`scope_changes`), by CPython's symbol table: a read that finds another
binding misbehaves only on the path that takes it, which a fixture may not
print.
"""

from __future__ import annotations

import ast
import copy
from dataclasses import dataclass
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import symtable
import sys
from typing import Dict, Iterator, List, Mapping, Optional, Sequence, Tuple, Union, cast

import pytest

ISOLATED_ENV = {"PYTHONDONTWRITEBYTECODE": "1", "PATH": ""}

_FACES = r"""
import builtins, importlib, json, sys, types

BUILTINS = {id(value): name for name, value in vars(builtins).items() if not name.startswith("_")}
SCALARS = (type(None), bool, int, float, complex, str, bytes)


def described(value):
    if id(value) in BUILTINS and getattr(builtins, BUILTINS[id(value)], None) is value:
        return "builtin " + BUILTINS[id(value)]
    if isinstance(value, types.ModuleType):
        return "module " + value.__name__
    if isinstance(value, type) or callable(value) and hasattr(value, "__qualname__"):
        kind = "class" if isinstance(value, type) else "function"
        return f"{kind} {getattr(value, '__module__', None)}.{value.__qualname__}"
    kind = type(value)
    text = f"{kind.__module__}.{kind.__qualname__}"
    if isinstance(value, SCALARS) or kind.__module__ in ("typing", "typing_extensions"):
        text += " " + repr(value)
    return text


faces = {}
for name in sys.argv[1:]:
    try:
        module = importlib.import_module(name)
    except BaseException as error:
        faces[name] = {"import": type(error).__name__}
        continue
    # dir() alone misses what a module's own __dir__ leaves out (packaging.ranges
    # answers with its __all__), so the namespace's own names count too.
    public = {
        attribute: described(getattr(module, attribute))
        for attribute in sorted(set(dir(module)) | set(vars(module)))
        if not attribute.startswith("_")
    }
    namespace = {}
    try:
        exec(f"from {name} import *", namespace)
        star = sorted(key for key in namespace if key != "__builtins__")
    except BaseException as error:
        star = ["<raises " + type(error).__name__ + ">"]
    faces[name] = {"public": public, "star": star}
sys.stdout.write("\n" + json.dumps(faces, sort_keys=True) + "\n")
"""


def module_faces(root: Path, modules: Sequence[str]) -> Mapping[str, object]:
    """What each of ``modules``, imported fresh from ``root``, shows its importers.

    For each module: its public names (``dir()`` and the module's own
    namespace, without leading underscores), each described as the builtin
    or module object it is, the
    class or function by qualified name, or any other value by its type, a
    scalar or ``typing`` object by its value too; and the names ``from
    module import *`` binds in a fresh namespace. A refactoring may add
    private names, its helpers among them; it may not add, drop or rebind a
    public one. Every module is imported in one fresh interpreter, in the
    order given, and one that fails to import is recorded by its exception.
    """
    completed = subprocess.run(
        [sys.executable, "-c", _FACES, *modules],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
        env=ISOLATED_ENV,
    )
    lines = completed.stdout.strip().splitlines()
    assert completed.returncode == 0 and lines, completed.stdout + completed.stderr
    faces: Mapping[str, object] = json.loads(lines[-1])
    return faces


def observe(script: str, cwd: Path) -> tuple[int, str, list[str]]:
    """Run ``script`` (a path relative to ``cwd``) and return what the batteries compare."""
    completed = subprocess.run(
        [sys.executable, script],
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
        env=ISOLATED_ENV,
    )
    return completed.returncode, completed.stdout, completed.stderr.strip().splitlines()[-1:]


NEWER_SYNTAX_SUFFIX = ".pynew"
"""The suffix of a fixture written in syntax some supported Python does not parse.

Towel refuses a program holding a file it cannot parse (``towel.program_files``),
and the suite refactors files inside this repository, so every ``.py`` file here
must parse on every supported Python. A fixture in newer syntax, ``type Alias =
...`` before 3.12 or a Python newer than any Towel supports, is stored under
this suffix instead, which no Python tool reads as source, and a battery gives
it back its ``.py`` name where it runs.
"""


def fixture_sources(directory: Path, *, recursive: bool = False) -> List[Path]:
    """Every Python fixture in ``directory``, sorted: its ``.py`` files and those in newer syntax."""
    found = directory.rglob if recursive else directory.glob
    return sorted([*found("*.py"), *found(f"*{NEWER_SYNTAX_SUFFIX}")])


def fixture_named(directory: Path, stem: str) -> Path:
    """The single-file fixture ``stem`` of ``directory``, whichever suffix it is stored under."""
    plain = directory / f"{stem}.py"
    return plain if plain.exists() else directory / f"{stem}{NEWER_SYNTAX_SUFFIX}"


def copy_fixture_tree(source: Path, destination: Path) -> None:
    """``shutil.copytree``, with each file in newer syntax copied under the ``.py`` name it runs under."""
    shutil.copytree(source, destination)
    for path in sorted(destination.rglob(f"*{NEWER_SYNTAX_SUFFIX}")):
        path.rename(path.with_suffix(".py"))


def parsed_or_skipped(path: Path) -> ast.Module:
    """``path`` parsed, or the calling test skipped where this Python lacks the fixture's syntax.

    A fixture may be written in syntax newer than the oldest supported Python:
    ``type Alias = ...`` and ``class Box[T]:`` need 3.12. Every test that reads
    the fixtures skips such a one there, alike.
    """
    try:
        return ast.parse(path.read_bytes(), filename=str(path))
    except SyntaxError:
        pytest.skip("the fixture is written in syntax this Python does not have")


_GENERATED_HELPER_PREFIXES = ("__extracted_func", "_extracted_func")
"""How the names of the helpers a refactoring inserts begin (``is_generated_helper_name``)."""

_Key = Tuple[str, ...]


def _kind(table: symtable.SymbolTable) -> str:
    return str(getattr(table.get_type(), "value", table.get_type()))


def _is_definition(table: symtable.SymbolTable) -> bool:
    """Whether ``table`` is a ``def`` or ``class``, not a lambda, comprehension or annotation scope."""
    if _kind(table) == "class":
        return True
    # CPython 3.15 uses the code-object spelling for anonymous symbol tables.
    if _kind(table) != "function" or table.get_name() in {"lambda", "<lambda>"}:
        return False
    assert isinstance(table, symtable.Function)
    return ".0" not in table.get_parameters()  # a comprehension's implicit iterator


def _function_tables(
    table: symtable.SymbolTable, path: _Key = ()
) -> Iterator[Tuple[_Key, symtable.SymbolTable]]:
    """Every ``def`` in ``table``, keyed by the definitions enclosing it and its place among namesakes.

    Lambdas, comprehensions and annotation scopes carry no name to match a
    table by, and a generated helper has no counterpart; they are left out,
    and what they read is judged through the function holding them.
    """
    seen: Dict[str, int] = {}
    for child in table.get_children():
        name = child.get_name()
        if not _is_definition(child) or name.startswith(_GENERATED_HELPER_PREFIXES):
            continue
        index = seen[name] = seen.get(name, -1) + 1
        key = path + (f"{name}#{index}",)
        if _kind(child) == "function":
            yield key, child
        yield from _function_tables(child, key)


def _definitions(body: Sequence[ast.stmt], path: _Key = ()) -> Iterator[Tuple[_Key, ast.AST]]:
    """The ``def`` and ``class`` statements under ``body``, keyed as ``_function_tables`` keys them."""
    seen: Dict[str, int] = {}
    pending: List[ast.AST] = list(reversed(body))
    while pending:
        node = pending.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if node.name.startswith(_GENERATED_HELPER_PREFIXES):
                continue
            index = seen[node.name] = seen.get(node.name, -1) + 1
            key = path + (f"{node.name}#{index}",)
            yield key, node
            yield from _definitions(node.body, key)
        elif not isinstance(node, ast.expr):  # a def stands only among statements
            pending.extend(reversed(list(ast.iter_child_nodes(node))))


def _target_bindings(target: ast.AST) -> frozenset[str]:
    """Names assigned by a target, excluding its receiver and index expressions."""
    if isinstance(target, ast.Name) and isinstance(target.ctx, ast.Store):
        return frozenset({target.id})
    if isinstance(target, ast.Starred):
        return _target_bindings(target.value)
    if isinstance(target, (ast.Tuple, ast.List)):
        return frozenset(name for item in target.elts for name in _target_bindings(item))
    return frozenset()


def _comprehension_targets(function: ast.AST) -> frozenset[str]:
    """The names the comprehensions of ``function``'s own code bind for themselves."""
    names: set[str] = set()
    pending: List[ast.AST] = list(ast.iter_child_nodes(function))
    while pending:
        node = pending.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        if isinstance(node, ast.comprehension):
            names.update(_target_bindings(node.target))
        pending.extend(ast.iter_child_nodes(node))
    return frozenset(names)


def _locals(table: symtable.SymbolTable) -> frozenset[str]:
    return frozenset(symbol.get_name() for symbol in table.get_symbols() if symbol.is_local())


def _reads_through(table: symtable.SymbolTable, name: str, *, nested: bool = False) -> bool:
    """Whether code of ``table``, or of a scope nested in it, looks ``name`` up outside itself.

    A nested scope that binds the name, or declares it ``global``, reads its
    own; a class body's own binding hides the name from its own code only,
    since the functions in it look past it.
    """
    if name in table.get_identifiers():
        symbol = table.lookup(name)
        own = symbol.is_local() or symbol.is_declared_global()
        if nested and own and _kind(table) != "class":
            return False
        if not own and (symbol.is_referenced() or symbol.is_free() or symbol.is_nonlocal()):
            return True
    return any(_reads_through(child, name, nested=True) for child in table.get_children())


def _spelled_names(tree: ast.AST, *, excluding: Optional[ast.AST] = None) -> set[str]:
    """Lexical hygiene oracle independent of Towel's identifier collector."""
    found: set[str] = set()
    pending = [tree]
    while pending:
        node = pending.pop()
        if node is excluding:
            continue
        pending.extend(ast.iter_child_nodes(node))
        if isinstance(node, ast.Name):
            found.add(node.id)
        elif isinstance(node, ast.arg):
            found.add(node.arg)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            found.add(node.name)
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            found.update(node.names)
        elif isinstance(node, ast.Import):
            found.update(alias.asname or alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            found.update(alias.asname or alias.name for alias in node.names)
        elif isinstance(node, (ast.ExceptHandler, ast.MatchAs, ast.MatchStar)) and node.name:
            found.add(node.name)
        elif isinstance(node, ast.MatchMapping) and node.rest:
            found.add(node.rest)
        parameters: object = getattr(node, "type_params", ())
        if isinstance(parameters, list):
            for parameter in parameters:
                name: object = getattr(parameter, "name", None)
                if isinstance(name, str):
                    found.add(name)
    return found


def _ownership_box(old: ast.AST, new: ast.AST, original: ast.Module) -> frozenset[str]:
    """Recognize a complete, hygienic caller-side transfer, never a name prefix.

    The helper's behavior is checked by the execution battery. This scope
    oracle independently proves that the one gained local owns exactly all
    original parameters until the terminal call consumes its sole tuple.
    """
    if not isinstance(old, ast.FunctionDef) or not isinstance(new, ast.FunctionDef):
        return frozenset()
    if ast.dump(old.args) != ast.dump(new.args):
        return frozenset()
    parameters = [arg.arg for arg in old.args.posonlyargs + old.args.args + old.args.kwonlyargs]
    parameters += [arg.arg for arg in (old.args.vararg, old.args.kwarg) if arg is not None]
    if not parameters:
        return frozenset()
    body = new.body
    if (
        body
        and isinstance(body[0], ast.Expr)
        and isinstance(body[0].value, ast.Constant)
        and isinstance(body[0].value.value, str)
    ):
        body = body[1:]
    if len(body) < 3 or not isinstance(body[0], ast.Assign):
        return frozenset()
    assigned = body[0]
    if len(assigned.targets) != 1 or not isinstance(assigned.targets[0], ast.Name):
        return frozenset()
    box = assigned.targets[0].id
    if box in _spelled_names(original):
        return frozenset()
    expected = ast.List(
        elts=[
            ast.Tuple(
                elts=[ast.Name(id=n, ctx=ast.Load()) for n in reversed(parameters)], ctx=ast.Load()
            )
        ],
        ctx=ast.Load(),
    )
    if ast.dump(assigned.value) != ast.dump(expected):
        return frozenset()
    deleted: List[str] = []
    for statement in body[1:-1]:
        if not isinstance(statement, ast.Delete) or any(
            not isinstance(target, ast.Name) for target in statement.targets
        ):
            return frozenset()
        deleted.extend(target.id for target in statement.targets if isinstance(target, ast.Name))
    if deleted != parameters:
        return frozenset()
    last = body[-1]
    call = (
        last.value if isinstance(last, (ast.Return, ast.Expr, ast.Assign, ast.AnnAssign)) else None
    )
    if not isinstance(call, ast.Call) or not call.args or call.keywords:
        return frozenset()
    callee = (
        call.func.id
        if isinstance(call.func, ast.Name)
        else call.func.attr if isinstance(call.func, ast.Attribute) else ""
    )
    if not callee.startswith(_GENERATED_HELPER_PREFIXES):
        return frozenset()
    consumed = ast.Call(
        func=ast.Attribute(value=ast.Name(id=box, ctx=ast.Load()), attr="pop", ctx=ast.Load()),
        args=[],
        keywords=[],
    )
    if ast.dump(call.args[-1]) != ast.dump(consumed):
        return frozenset()
    for value in ast.walk(last):
        if isinstance(value, (ast.Lambda, ast.GeneratorExp)) and any(
            isinstance(n, ast.Name) and n.id == box for n in ast.walk(value)
        ):
            return frozenset()
    parents = {child: parent for parent in ast.walk(last) for child in ast.iter_child_nodes(parent)}
    pop = call.args[-1]
    assert isinstance(pop, ast.Call) and isinstance(pop.func, ast.Attribute)
    pop_name = pop.func.value
    for name in ast.walk(last):
        if not isinstance(name, ast.Name):
            continue
        if name.id in parameters:
            return frozenset()  # no original parameter read after its explicit deletion
        if name.id != box or name is pop_name:
            continue
        parent = parents.get(name)
        outer = parents.get(parent) if parent is not None else None
        if not (
            isinstance(name.ctx, ast.Load)
            and isinstance(parent, ast.Subscript)
            and parent.value is name
            and isinstance(parent.slice, ast.Constant)
            and parent.slice.value == 0
            and isinstance(outer, ast.Subscript)
            and outer.value is parent
            and isinstance(outer.slice, ast.Constant)
            and type(outer.slice.value) is int
            and 0 <= outer.slice.value < len(parameters)
        ):
            return frozenset()
    return frozenset((box,))


def _bind_pair(old: str, new: str, names: Dict[str, str]) -> bool:
    """Extend an injective binder correspondence, never equate unrelated names."""
    if old in names:
        return names[old] == new
    if new in names.values():
        return False
    names[old] = new
    return True


@dataclass(frozen=True)
class _RetainedThunk:
    """A zero-argument supplier evaluated only at corresponding helper expressions."""

    expression: ast.expr


_RetainedInput = Union[ast.Constant, _RetainedThunk]


def _retained_thunk(argument: ast.expr) -> Union[_RetainedThunk, None]:
    """Certify only binding-free supplier bodies, with no defaults or parameters."""
    if not isinstance(argument, ast.Lambda):
        return None
    args = argument.args
    if (
        args.posonlyargs
        or args.args
        or args.kwonlyargs
        or args.vararg
        or args.kwarg
        or args.defaults
        or args.kw_defaults
    ):
        return None
    if any(
        isinstance(node, ast.Name)
        and node.id == "super"
        or isinstance(node, ast.Attribute)
        and node.attr == "super"
        or isinstance(
            node,
            (
                ast.Lambda,
                ast.ListComp,
                ast.SetComp,
                ast.DictComp,
                ast.GeneratorExp,
                ast.NamedExpr,
                ast.Yield,
                ast.YieldFrom,
                ast.Await,
            ),
        )
        for node in ast.walk(argument.body)
    ):
        return None  # implicit class/receiver cells and child binders remain unproved
    return _RetainedThunk(argument.body)


def _immediate_thunk_calls(helper: ast.FunctionDef, names: frozenset[str]) -> bool:
    """Every supplier use is a direct zero-argument call in the helper's own frame."""
    parents = {
        child: node
        for statement in helper.body
        for node in ast.walk(statement)
        for child in ast.iter_child_nodes(node)
    }
    observed: set[str] = set()
    for statement in helper.body:
        for node in ast.walk(statement):
            if not isinstance(node, ast.Name) or node.id not in names:
                continue
            parent = parents.get(node)
            if not (
                isinstance(node.ctx, ast.Load)
                and isinstance(parent, ast.Call)
                and parent.func is node
                and not parent.args
                and not parent.keywords
            ):
                return False
            child: ast.AST = parent
            while (ancestor := parents.get(child)) is not None:
                if isinstance(ancestor, ast.Lambda):
                    # Its defaults run in the defining frame. Its body runs on call.
                    if child is ancestor.body:
                        return False
                elif isinstance(
                    ancestor,
                    (
                        ast.ListComp,
                        ast.SetComp,
                        ast.DictComp,
                        ast.GeneratorExp,
                        ast.FunctionDef,
                        ast.AsyncFunctionDef,
                        ast.ClassDef,
                    ),
                ):
                    return False
                child = ancestor
            observed.add(node.id)
    return observed == names


def _supplied_thunk(
    expression: object, substitutions: Mapping[str, _RetainedInput]
) -> Union[ast.expr, None]:
    if not (
        isinstance(expression, ast.Call)
        and isinstance(expression.func, ast.Name)
        and not expression.args
        and not expression.keywords
    ):
        return None
    supplied = substitutions.get(expression.func.id)
    return supplied.expression if isinstance(supplied, _RetainedThunk) else None


def _paired_bindings(
    old: object,
    new: object,
    names: Dict[str, str],
    old_locals: frozenset[str],
    substitutions: Mapping[str, _RetainedInput],
) -> bool:
    """Register own-frame binders before reads, including reads preceding a store."""
    thunk = _supplied_thunk(new, substitutions)
    if thunk is not None:
        # The supplier body lives in the caller's namespace, rather than the
        # helper's alpha-renamed namespace. Its complete syntax must correspond.
        return _paired_syntax(old, thunk, {}, old_locals, {})
    if isinstance(old, ast.Constant) and isinstance(new, ast.Name):
        provided = substitutions.get(new.id)
        return (
            isinstance(new.ctx, ast.Load)
            and isinstance(provided, ast.Constant)
            and type(old.value) is type(provided.value)
            and old.value == provided.value
        )
    if type(old) is not type(new):
        return False
    if isinstance(old, ast.Name) and isinstance(new, ast.Name):
        if isinstance(new.ctx, (ast.Store, ast.Del)) and new.id in substitutions:
            return False
        return not isinstance(old.ctx, ast.Store) or (
            old.id in old_locals and _bind_pair(old.id, new.id, names)
        )
    if isinstance(old, (ast.Lambda, ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
        return True  # child scope binders are registered in _paired_syntax
    if isinstance(old, ast.alias) and isinstance(new, ast.alias):
        left, right = old.asname or old.name.split(".")[0], new.asname or new.name.split(".")[0]
        return left in old_locals and _bind_pair(left, right, names)
    if isinstance(old, ast.ExceptHandler) and isinstance(new, ast.ExceptHandler):
        if (old.name is None) != (new.name is None):
            return False
        if (
            old.name is not None
            and new.name is not None
            and not (old.name in old_locals and _bind_pair(old.name, new.name, names))
        ):
            return False
    if isinstance(old, ast.AST) and isinstance(new, ast.AST):
        return all(
            _paired_bindings(
                getattr(old, field), getattr(new, field), names, old_locals, substitutions
            )
            for field in old._fields
        )
    if isinstance(old, list) and isinstance(new, list):
        return len(old) == len(new) and all(
            _paired_bindings(a, b, names, old_locals, substitutions) for a, b in zip(old, new)
        )
    return True  # scalar values are checked by the full syntax correspondence


def _paired_syntax(
    old: object,
    new: object,
    names: Dict[str, str],
    old_locals: frozenset[str],
    substitutions: Mapping[str, _RetainedInput],
) -> bool:
    """Independent alpha correspondence for a bounded, lexical AST subset.

    Parameter defaults and first comprehension iterables run in their outer
    scope. Child binders shadow both sides of the enclosing correspondence.
    Unproved definitions, declarations and assignment expressions stay visible
    to the scope oracle rather than gaining an exemption.
    """
    thunk = _supplied_thunk(new, substitutions)
    if thunk is not None:
        return _paired_syntax(old, thunk, {}, old_locals, {})
    if isinstance(old, ast.Constant) and isinstance(new, ast.Name):
        provided = substitutions.get(new.id)
        return (
            isinstance(new.ctx, ast.Load)
            and isinstance(provided, ast.Constant)
            and type(old.value) is type(provided.value)
            and old.value == provided.value
        )
    if type(old) is not type(new):
        return False
    if isinstance(old, ast.ExceptHandler) and isinstance(new, ast.ExceptHandler):
        if old.name != new.name:
            # The binding pass paired the targets. The caller also checks that
            # the renamed target is confined to this handler in both frames.
            return (
                old.name is not None
                and new.name is not None
                and names.get(old.name) == new.name
                and _paired_syntax(old.type, new.type, names, old_locals, substitutions)
                and _paired_syntax(old.body, new.body, names, old_locals, substitutions)
            )
    if isinstance(old, ast.Name) and isinstance(new, ast.Name):
        if isinstance(new.ctx, (ast.Store, ast.Del)) and new.id in substitutions:
            return False
        if type(old.ctx) is not type(new.ctx):
            return False
        if isinstance(old.ctx, ast.Store):
            return old.id in old_locals and _bind_pair(old.id, new.id, names)
        if old.id in names:
            return names[old.id] == new.id
        return (
            old.id == new.id
            and old.id not in old_locals
            and new.id not in names.values()
            and new.id not in substitutions
        )
    if isinstance(old, ast.Lambda) and isinstance(new, ast.Lambda):
        left, right = old.args, new.args
        for kind in ("posonlyargs", "args", "kwonlyargs"):
            if len(getattr(left, kind)) != len(getattr(right, kind)):
                return False
        if (left.vararg is None) != (right.vararg is None) or (left.kwarg is None) != (
            right.kwarg is None
        ):
            return False
        if not _paired_syntax(
            left.defaults, right.defaults, names, old_locals, substitutions
        ) or not (
            _paired_syntax(left.kw_defaults, right.kw_defaults, names, old_locals, substitutions)
        ):
            return False

        def parameters(args: ast.arguments) -> List[str]:
            return [arg.arg for arg in args.posonlyargs + args.args + args.kwonlyargs] + [
                arg.arg for arg in (args.vararg, args.kwarg) if arg is not None
            ]

        old_parameters, new_parameters = parameters(left), parameters(right)
        child = {key: value for key, value in names.items() if key not in old_parameters}
        child_substitutions = {
            key: value for key, value in substitutions.items() if key not in new_parameters
        }
        if not all(_bind_pair(a, b, child) for a, b in zip(old_parameters, new_parameters)):
            return False
        return _paired_syntax(
            old.body, new.body, child, old_locals | frozenset(old_parameters), child_substitutions
        )
    comprehensions = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
    if isinstance(old, comprehensions) and isinstance(new, comprehensions):
        if len(old.generators) != len(new.generators) or not old.generators:
            return False
        old_targets = {name for g in old.generators for name in _target_bindings(g.target)}
        new_targets = {name for g in new.generators for name in _target_bindings(g.target)}
        child = {key: value for key, value in names.items() if key not in old_targets}
        child_substitutions = {
            key: value for key, value in substitutions.items() if key not in new_targets
        }
        for first, second in zip(old.generators, new.generators):
            if first.is_async != second.is_async or not _paired_syntax(
                first.target,
                second.target,
                child,
                old_locals | frozenset(old_targets),
                child_substitutions,
            ):
                return False
        for index, (first, second) in enumerate(zip(old.generators, new.generators)):
            scope = names if index == 0 else child
            scope_substitutions = substitutions if index == 0 else child_substitutions
            if not _paired_syntax(
                first.iter, second.iter, scope, old_locals, scope_substitutions
            ) or not (
                _paired_syntax(
                    first.ifs,
                    second.ifs,
                    child,
                    old_locals | frozenset(old_targets),
                    child_substitutions,
                )
            ):
                return False
        if isinstance(old, ast.DictComp) and isinstance(new, ast.DictComp):
            return _paired_syntax(
                old.key, new.key, child, old_locals, child_substitutions
            ) and _paired_syntax(old.value, new.value, child, old_locals, child_substitutions)
        if isinstance(old, (ast.ListComp, ast.SetComp, ast.GeneratorExp)) and isinstance(
            new, (ast.ListComp, ast.SetComp, ast.GeneratorExp)
        ):
            return _paired_syntax(old.elt, new.elt, child, old_locals, child_substitutions)
        return False
    if isinstance(
        old,
        (
            ast.FunctionDef,
            ast.AsyncFunctionDef,
            ast.ClassDef,
            ast.Global,
            ast.Nonlocal,
            ast.NamedExpr,
            ast.Yield,
            ast.YieldFrom,
            ast.Await,
        ),
    ):
        return False
    if isinstance(old, ast.AST) and isinstance(new, ast.AST):
        return all(
            _paired_syntax(
                getattr(old, field), getattr(new, field), names, old_locals, substitutions
            )
            for field in old._fields
        )
    if isinstance(old, list) and isinstance(new, list):
        return len(old) == len(new) and all(
            _paired_syntax(a, b, names, old_locals, substitutions) for a, b in zip(old, new)
        )
    return old == new


def _reported_exception(function: ast.AST, handler: ast.ExceptHandler) -> bool:
    """The handler alone uses the target, to print its type and value before cleanup."""
    name = handler.name
    if name is None or handler.type is None:
        return False
    if name in _spelled_names(handler.type) or name in _spelled_names(function, excluding=handler):
        return False
    match handler.body:
        case [ast.Expr(value=ast.Call() as report)]:
            if any(not isinstance(label, ast.Constant) for label in report.args[:-2]):
                return False
            call = ast.Call(func=report.func, args=report.args[-2:], keywords=report.keywords)
            expected = ast.parse(f"print(type({name}).__name__, {name})", mode="eval").body
            return ast.dump(call) == ast.dump(expected)
    return False


def _stable_handler_inputs(
    module: ast.Module, caller: ast.FunctionDef, call: ast.Call, free: frozenset[str]
) -> bool:
    """Prove each input names an existing binding that stays fixed throughout the block.

    The generated closure takes no arguments. Its outer function binds its parameters
    on entry, assigns literals unconditionally, defines the closure and calls it.
    With no nonlocal writer, those names resolve alike by value and through
    a supplier whose calls have already been checked against the original reads.
    """
    if _spelled_names(caller.args) or caller.decorator_list:
        return False
    if caller in module.body:
        return not call.args
    for outer in module.body:
        if not isinstance(outer, ast.FunctionDef) or caller not in outer.body:
            continue
        if len(outer.body) < 2 or outer.body[-2] is not caller:
            return False
        match outer.body[-1]:
            case ast.Return(value=ast.Call(func=ast.Name(id=name), args=[], keywords=[])):
                if name != caller.name:
                    return False
            case _:
                return False
        available = {
            arg.arg for arg in outer.args.posonlyargs + outer.args.args + outer.args.kwonlyargs
        }
        for statement in outer.body[:-2]:
            match statement:
                case ast.Assign(targets=[ast.Name(id=name)], value=ast.Constant()):
                    available.add(name)
                case _:
                    return False
        stable = (free & available) - {caller.name}
        for argument in call.args:
            supplier = _retained_thunk(argument)
            value = supplier.expression if supplier is not None else argument
            if not (isinstance(value, ast.Name) and value.id in stable):
                return False
        return not any(isinstance(node, ast.Nonlocal) for node in ast.walk(caller))
    return False


def _retains_local_across_handler(
    caller: ast.AST,
    block: Sequence[ast.stmt],
    assignment: ast.Assign,
    helper: ast.FunctionDef,
    helper_locals: frozenset[str],
    *,
    loop: bool,
) -> bool:
    """Prove the lifetime slot for the two release shapes.

    The direct assignment binds the returned local before entering the try.
    The only other moved local is the exception target. Each paired handler
    binds it on entry, reports it, then implicitly clears it on exit. The name
    is private to that handler on each side, so clearing a renamed target
    cannot leave a caller binding alive. Only the scalar producer can survive
    the block. On normal exit the helper returns it into the unread caller slot.
    In the single-pass loop the call executes at most once, so the slot holds
    that reference through the caller's return without overwriting an earlier one.
    """
    returned = helper.body[-1]
    if not (
        isinstance(assignment.targets[0], ast.Name)
        and isinstance(returned, ast.Return)
        and isinstance(returned.value, ast.Name)
    ):
        return False
    name = returned.value.id
    for index, statement in enumerate(helper.body[:-1]):
        if isinstance(statement, ast.Try):
            break
    else:
        return False
    if index == 0 or not all(
        isinstance(prefix, ast.Expr) and name not in _spelled_names(prefix)
        for prefix in helper.body[: index - 1]
    ):
        return False
    match helper.body[index - 1]:
        case ast.Assign(targets=[ast.Name(id=target)], value=value) | ast.AnnAssign(
            target=ast.Name(id=target), value=ast.expr() as value
        ) if target == name and name not in _spelled_names(value):
            pass
        case _:
            return False
    original = block[index]
    if not (
        isinstance(original, ast.Try)
        and len(original.handlers) == len(statement.handlers) == 1
        and bool(statement.orelse) == loop
        and bool(statement.finalbody) != loop
    ):
        return False
    if _spelled_names(caller) & {"locals", "vars", "dir", "eval", "exec", "super"}:
        return False
    before, after = original.handlers[0], statement.handlers[0]
    if loop and not (len(block) == 2 and index == 1 and before.name == after.name):
        return False
    if after.name is None or helper_locals != {name, after.name}:
        return False
    if not (_reported_exception(caller, before) and _reported_exception(helper, after)):
        return False
    for moved in helper.body[:-1]:
        for node in ast.walk(moved):
            match node:
                case ast.Return() | ast.TryStar():
                    return False
                case ast.Try() if node is not statement:
                    return False
                case ast.Name(id=target, ctx=ast.Del()) if target == name:
                    return False
                # Pattern captures are string binders outside the Name/Store pairing.
                case (
                    ast.MatchAs(name=str())
                    | ast.MatchStar(name=str())
                    | ast.MatchMapping(rest=str())
                ):
                    return False
    return True


def _retained_correspondence(
    old: Union[ast.FunctionDef, ast.AsyncFunctionDef],
    new: Union[ast.FunctionDef, ast.AsyncFunctionDef],
    assignment: ast.Assign,
    helper: ast.FunctionDef,
    old_locals: frozenset[str],
    old_free: frozenset[str],
    *,
    caller: Union[ast.FunctionDef, ast.AsyncFunctionDef],
    module: ast.Module,
) -> Dict[str, str]:
    """Match the actual removed block and helper body, preserving all surrounding syntax."""
    call = assignment.value
    old_type_parameters: object = getattr(old, "type_params", None)
    helper_type_parameters: object = getattr(helper, "type_params", None)
    if (
        ast.dump(old.args) != ast.dump(new.args)
        or bool(old_type_parameters)
        or bool(helper_type_parameters)
        or isinstance(old, ast.AsyncFunctionDef)
    ):
        return {}
    if not isinstance(call, ast.Call) or call.keywords or assignment not in new.body:
        return {}
    args = helper.args
    parameters = args.posonlyargs + args.args
    if (
        helper.decorator_list
        or args.defaults
        or args.kw_defaults
        or args.vararg
        or args.kwarg
        or args.kwonlyargs
        or len(parameters) != len(call.args)
    ):
        return {}
    if not all(
        isinstance(argument, (ast.Name, ast.Constant)) or _retained_thunk(argument) is not None
        for argument in call.args
    ):
        return {}
    parameter_names = {parameter.arg for parameter in parameters}
    if any(
        isinstance(node, ast.Name)
        and isinstance(node.ctx, (ast.Store, ast.Del))
        and node.id in parameter_names
        or isinstance(node, ast.arg)
        and node.arg in parameter_names
        or isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        and node.name in parameter_names
        or isinstance(node, ast.alias)
        and (node.asname or node.name.split(".")[0]) in parameter_names
        or isinstance(node, (ast.ExceptHandler, ast.MatchAs, ast.MatchStar))
        and node.name in parameter_names
        or isinstance(node, ast.MatchMapping)
        and node.rest in parameter_names
        for statement in helper.body
        for node in ast.walk(statement)
    ):
        return {}  # readonly inputs; nested masking of an input is conservatively unproved
    index = new.body.index(assignment)
    moved = helper.body[:-1]
    if not moved or len(old.body) != len(new.body) + len(moved) - 1:
        return {}
    if ast.dump(ast.Module(body=old.body[:index], type_ignores=[])) != ast.dump(
        ast.Module(body=new.body[:index], type_ignores=[])
    ) or ast.dump(ast.Module(body=old.body[index + len(moved) :], type_ignores=[])) != ast.dump(
        ast.Module(body=new.body[index + 1 :], type_ignores=[])
    ):
        return {}
    names: Dict[str, str] = {}
    substitutions: Dict[str, _RetainedInput] = {}
    captured: set[str] = set()
    for argument, parameter in zip(call.args, parameters):
        if isinstance(argument, ast.Constant):
            if type(argument.value) not in (
                str,
                bytes,
                int,
                float,
                complex,
                bool,
                type(None),
                type(Ellipsis),
            ):
                return {}
            substitutions[parameter.arg] = argument
        elif (thunk := _retained_thunk(argument)) is not None:
            substitutions[parameter.arg] = thunk
            captured.update(_spelled_names(thunk.expression))
        elif not isinstance(argument, ast.Name) or not _bind_pair(
            argument.id, parameter.arg, names
        ):
            return {}
    thunk_names = frozenset(
        name for name, value in substitutions.items() if isinstance(value, _RetainedThunk)
    )
    if not _immediate_thunk_calls(helper, thunk_names):
        return {}
    inputs = frozenset(names) | captured
    bindable = (
        old_locals - inputs
    )  # reading caller locals/parameters is safe; rebinding them is not
    block = old.body[index : index + len(moved)]
    caller_only = (old_free | (captured & old_locals)) - frozenset(names)
    if not _paired_bindings(block, moved, names, bindable, substitutions) or not _paired_syntax(
        block, moved, names, bindable, substitutions
    ):
        return {}
    moved_loop_handler = isinstance(old.body[-1], ast.Break) and any(
        isinstance(stmt, ast.Try) for stmt in block
    )
    renamed_handler = any(
        isinstance(node, ast.ExceptHandler)
        and node.name is not None
        and names.get(node.name) != node.name
        for stmt in block
        for node in ast.walk(stmt)
    )
    if caller_only or moved_loop_handler or renamed_handler:
        try:
            helper_table = symtable.symtable(ast.unparse(helper), "<retained-helper>", "exec")
        except (SyntaxError, ValueError):
            return {}  # a standalone helper scope could not be certified
        function_table = next(
            (child for child in helper_table.get_children() if child.get_name() == helper.name),
            None,
        )
        if function_table is None:
            return {}
        if any(_reads_through(function_table, name) for name in caller_only):
            # A supplier certifies only its substituted expression, not a
            # separate helper lookup of the caller binding it captures.
            return {}
        if moved_loop_handler or renamed_handler:
            if not (
                isinstance(caller, ast.FunctionDef)
                and (moved_loop_handler or old.body is caller.body)
                and _stable_handler_inputs(module, caller, call, old_free)
                and _retains_local_across_handler(
                    caller,
                    block,
                    assignment,
                    helper,
                    _locals(function_table) - parameter_names,
                    loop=moved_loop_handler,
                )
            ):
                return {}
    return {key: value for key, value in names.items() if key in bindable}


def _unique_helper_binding(helper: ast.FunctionDef, module: ast.Module) -> bool:
    """No second definition, import, argument or explicit write redirects this fresh helper."""
    helper_index = module.body.index(helper)
    for index, statement in enumerate(module.body):
        for node in ast.walk(statement):
            if isinstance(node, ast.ImportFrom) and any(alias.name == "*" for alias in node.names):
                if node is not statement or index > helper_index:
                    return False  # conditional or later wildcard lookup is unproved
    for node in ast.walk(module):
        if node is helper:
            continue
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if node.name == helper.name:
                return False
        elif isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            if node.id == helper.name:
                return False
        elif isinstance(node, ast.arg) and node.arg == helper.name:
            return False
        elif isinstance(node, ast.alias):
            if (node.asname or node.name.split(".")[0]) == helper.name:
                return False
        elif isinstance(node, (ast.ExceptHandler, ast.MatchAs, ast.MatchStar)):
            if node.name == helper.name:
                return False
        elif isinstance(node, ast.MatchMapping) and node.rest == helper.name:
            return False
    return True


_SuitePath = Tuple[Tuple[str, int], ...]


def _single_pass_loop(node: ast.AST, *, original: bool = False) -> bool:
    """Certify only a literal-true loop with one unconditional terminal break.

    A try/except/else immediately before the caller's final return may move
    with the block. The rewritten loop must be handler-free, and every arm
    of the original try is still inspected for control transfers.
    """
    if not (
        isinstance(node, ast.While)
        and isinstance(node.test, ast.Constant)
        and node.test.value is True
        and not node.orelse
        and bool(node.body)
        and isinstance(node.body[-1], ast.Break)
    ):
        return False
    moved = node.body[-3] if original and len(node.body) >= 3 else None
    if not (
        isinstance(moved, ast.Try)
        and len(moved.handlers) == 1
        and moved.handlers[0].name is not None
        and moved.orelse
        and not moved.finalbody
        and isinstance(node.body[-2], ast.Return)
    ):
        moved = None
    return not any(
        isinstance(
            child,
            (
                ast.Break,
                ast.Continue,
                ast.While,
                ast.For,
                ast.AsyncFor,
                ast.Try,
                ast.TryStar,
                ast.With,
                ast.AsyncWith,
            ),
        )
        and child is not moved
        for statement in node.body[:-1]
        for child in ast.walk(statement)
    )


def _retained_suite_paths(
    node: ast.AST, path: _SuitePath = (), *, original: bool = False
) -> Iterator[_SuitePath]:
    """Suites in one function's if/match branches and certified single-pass loops."""
    fields = ("body", "orelse") if isinstance(node, ast.If) else ("body",)
    for field in fields:
        suite: object = getattr(node, field, None)
        if not isinstance(suite, list) or not all(isinstance(item, ast.stmt) for item in suite):
            continue
        yield path + ((field, -1),)
        for index, statement in enumerate(suite):
            child_path = path + ((field, index),)
            if isinstance(statement, ast.If) or _single_pass_loop(statement, original=original):
                yield from _retained_suite_paths(statement, child_path, original=original)
            elif isinstance(statement, ast.Match):
                for case_index, case in enumerate(statement.cases):
                    yield from _retained_suite_paths(
                        case, child_path + (("cases", case_index),), original=original
                    )


def _retained_suite(node: ast.AST, path: _SuitePath) -> Optional[List[ast.stmt]]:
    """Resolve a checked branch path; its final step denotes an entire suite."""
    current: object = node
    for position, (field, index) in enumerate(path):
        if not isinstance(current, ast.AST):
            return None
        value: object = getattr(current, field, None)
        if not isinstance(value, list):
            return None
        if index == -1:
            if position != len(path) - 1 or not all(isinstance(item, ast.stmt) for item in value):
                return None
            return cast(List[ast.stmt], value)
        if not 0 <= index < len(value):
            return None
        current = value[index]
    return None


def _retained_branch_contexts(
    old: Union[ast.FunctionDef, ast.AsyncFunctionDef],
    new: Union[ast.FunctionDef, ast.AsyncFunctionDef],
) -> Iterator[
    Tuple[
        Union[ast.FunctionDef, ast.AsyncFunctionDef],
        Union[ast.FunctionDef, ast.AsyncFunctionDef],
        ast.Assign,
        ast.Module,
    ]
]:
    """One changed suite with every enclosing field and other suite identical.

    The existing block/input/producer proof still checks the selected suite.
    No unproved loop, handler, manager, nested definition or unrelated change is hidden.
    """
    original_paths = frozenset(_retained_suite_paths(old, original=True))
    for path in _retained_suite_paths(new):
        if path not in original_paths:
            continue
        original = _retained_suite(old, path)
        rewritten = _retained_suite(new, path)
        if original is None or rewritten is None:
            continue
        candidates = [node for node in rewritten if isinstance(node, ast.Assign)]
        if not candidates:
            continue
        old_skeleton, new_skeleton = copy.deepcopy(old), copy.deepcopy(new)
        old_suite = _retained_suite(old_skeleton, path)
        new_suite = _retained_suite(new_skeleton, path)
        if old_suite is None or new_suite is None:
            continue
        old_suite.clear()
        new_suite.clear()
        if ast.dump(old_skeleton) != ast.dump(new_skeleton):
            continue
        old_view, new_view = copy.copy(old), copy.copy(new)
        old_view.body, new_view.body = original, rewritten
        for assignment in candidates:
            remainder = copy.deepcopy(new)
            suite = _retained_suite(remainder, path)
            assert suite is not None
            suite[rewritten.index(assignment)] = ast.Pass()
            yield old_view, new_view, assignment, ast.Module(body=remainder.body, type_ignores=[])


def _retained_locals(
    old: ast.AST,
    new: ast.AST,
    original: ast.Module,
    rewritten: ast.Module,
    old_locals: frozenset[str],
    old_free: frozenset[str],
) -> frozenset[str]:
    """Recognize fresh, unread tuple slots that keep a moved original local alive.

    Each slot must return the original local from a generated helper. An
    arbitrary new binding, a wrong slot, or any further use is not exempt.
    """
    if not isinstance(old, (ast.FunctionDef, ast.AsyncFunctionDef)) or not isinstance(
        new, (ast.FunctionDef, ast.AsyncFunctionDef)
    ):
        return frozenset()
    original_names = _spelled_names(original)
    candidates = [
        node
        for node in rewritten.body
        if isinstance(node, ast.FunctionDef)
        and node.name.startswith(_GENERATED_HELPER_PREFIXES)
        and node.name not in original_names
    ]
    helpers = {
        node.name: node
        for node in candidates
        if sum(candidate.name == node.name for candidate in candidates) == 1
        and _unique_helper_binding(node, rewritten)
    }
    accepted: set[str] = set()
    for old_view, new_view, assignment, remainder in _retained_branch_contexts(old, new):
        if not (
            isinstance(assignment, ast.Assign)
            and len(assignment.targets) == 1
            and isinstance(assignment.targets[0], (ast.Name, ast.Tuple))
            and isinstance(assignment.value, ast.Call)
            and isinstance(assignment.value.func, ast.Name)
        ):
            continue
        helper = helpers.get(assignment.value.func.id)
        if helper is None or not helper.body or not isinstance(helper.body[-1], ast.Return):
            continue
        correspondence = _retained_correspondence(
            old_view,
            new_view,
            assignment,
            helper,
            old_locals,
            old_free,
            caller=old,
            module=original,
        )
        returned = helper.body[-1].value
        target_root = assignment.targets[0]
        targets = target_root.elts if isinstance(target_root, ast.Tuple) else [target_root]
        values = returned.elts if isinstance(returned, ast.Tuple) else [returned]
        if len(values) != len(targets):
            continue
        original_slots = {mapped: name for name, mapped in correspondence.items()}
        paired_slots = True
        for target, value in zip(targets, values):
            if not isinstance(target, ast.Name) or not isinstance(value, ast.Name):
                paired_slots = False
                break
            original_name = original_slots.get(value.id)
            if original_name is None:
                paired_slots = False
                break
            if target.id in original_names:
                if target.id != original_name:
                    paired_slots = False
                    break
            else:
                stem = "_towel_keep_" + original_name
                if target.id != stem and not (
                    target.id.startswith(stem + "_") and target.id[len(stem) + 1 :].isdigit()
                ):
                    paired_slots = False
                    break
        if not paired_slots:
            continue
        for target, value in zip(targets, values):
            assert isinstance(target, ast.Name) and isinstance(value, ast.Name)
            if target.id in original_names:
                continue
            original_name = original_slots[value.id]
            # Exactly one Store and no Load, nested capture, or string binder.
            occurrences = [
                node
                for node in ast.walk(new)
                if isinstance(node, ast.Name) and node.id == target.id
            ]
            if occurrences != [target]:
                continue
            if {original_name, target.id} & _spelled_names(remainder):
                continue
            accepted.add(target.id)
    return frozenset(accepted)


def scope_changes(before: Union[bytes, str], after: Union[bytes, str]) -> Dict[str, List[str]]:
    """How ``after`` changes the scope of names in the functions ``before`` defines, per function.

    A kept function may gain only a structurally certified ownership box or
    an unread slot retaining an original moved local. It may lose a local only with every read of
    it: the code that used the name went into the helper. A local it loses
    and still reads, or that a scope nested in it still reads, now finds an
    enclosing function's variable, a module name or a builtin (the round-4
    audit's P1-04). Python 3.12 and later fold a list, set or dict
    comprehension into its function's symbol table, so the names a
    comprehension binds for itself are set aside, as the CPython-match test
    sets them aside. Empty when every kept function keeps its scopes.
    """
    tables: List[Dict[_Key, symtable.SymbolTable]] = []
    definitions: List[Dict[_Key, ast.AST]] = []
    trees: List[ast.Module] = []
    for source in (before, after):
        text = source if isinstance(source, str) else importlib.util.decode_source(source)
        tables.append(dict(_function_tables(symtable.symtable(text, "<m>", "exec"))))
        tree = ast.parse(text)
        trees.append(tree)
        definitions.append(dict(_definitions(tree.body)))
    changes: Dict[str, List[str]] = {}
    for key, old in tables[0].items():
        new = tables[1].get(key)
        if new is None:
            continue
        set_aside = _comprehension_targets(definitions[0][key]) | _comprehension_targets(
            definitions[1][key]
        )
        old_locals, new_locals = _locals(old) - set_aside, _locals(new) - set_aside
        handoff = _ownership_box(definitions[0][key], definitions[1][key], trees[0])
        retained = _retained_locals(
            definitions[0][key],
            definitions[1][key],
            trees[0],
            trees[1],
            old_locals,
            frozenset(s.get_name() for s in old.get_symbols() if s.is_free() or s.is_nonlocal()),
        )
        found = [
            f"gains local {name}"
            for name in sorted(new_locals - old_locals)
            if not name.startswith(_GENERATED_HELPER_PREFIXES) and name not in handoff | retained
        ]
        found += [
            f"loses local {name}, which it still reads"
            for name in sorted(old_locals - new_locals)
            if _reads_through(new, name)
        ]
        if found:
            changes[".".join(key)] = found
    return changes


class ScopeWatch:
    """A ``file_finisher`` that holds every change Towel renders to ``scope_changes``.

    Towel hands the finisher each file it would write, while the file on disk
    still holds the text the change was made from, so each change is judged
    against its own starting point: a later pass cannot hide a scope an
    earlier one changed by moving the reading code into a helper too. The
    text is returned as it came; ``found`` holds what each change did, by the
    order the changes came in.
    """

    def __init__(self) -> None:
        self.found: List[Tuple[str, Dict[str, List[str]]]] = []

    def __call__(self, path: str, text: str) -> str:
        try:
            ast.parse(text)
        except SyntaxError:
            return text  # declined as it is rendered
        changes = scope_changes(Path(path).read_bytes(), text)
        if changes:
            self.found.append((Path(path).name, changes))
        return text
