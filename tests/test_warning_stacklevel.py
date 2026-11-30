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

"""A ``warnings.warn`` moved into a helper still names the frame it named before.

The helper adds one frame, so Towel raises the call's literal ``stacklevel`` by
one; where it cannot prove that keeps the frame, it leaves the block alone.
Each case runs the module before and after and compares which frame every
warning names, as a test asserting ``w.filename == __file__`` would.
"""

from __future__ import annotations

import ast
import asyncio
import contextlib
from dataclasses import dataclass
import importlib.util
import io
import itertools
import logging
from pathlib import Path
import shutil
import sys
import textwrap
from types import ModuleType
from typing import Callable, Dict, List, Optional, Sequence, Tuple, Union
import warnings

import pytest

from tests.compiler_golden_profiles import lifetime_refusal_profile
from towel.unification.refactor_engine import UnificationRefactorEngine
from towel.unification.warning_frames import (
    Denotation,
    site_refusal,
    stacklevel_refusal,
    warning_bindings,
)

_modules = itertools.count()


def _body(warn_line: str, *, prefix: str = "", returned: str = "total") -> str:
    """A function body long enough to extract, with ``warn_line`` second."""
    return textwrap.indent(
        f"{prefix}total = value + 1\n{warn_line}\ntotal = total * 2\ntotal = total - 3\n"
        f"total = total * 5\nreturn {returned}\n",
        "    ",
    )


def _pair(warn: Callable[[str], str], header: str = "import warnings\n", **body: str) -> str:
    """A module whose ``first`` and ``second`` differ only in their warning's message."""
    return (
        f"{header}\n\n"
        f"def first(value):\n{_body(warn('first is deprecated'), **body)}\n\n"
        f"def second(value):\n{_body(warn('second is deprecated'), **body)}"
    )


@dataclass(frozen=True)
class _Outcome:
    before: str
    after: str
    path: Path
    reasons: Tuple[str, ...]

    @property
    def changed(self) -> bool:
        return self.before != self.after


def _refactored(
    tmp_path: Path,
    source: str,
    caplog: pytest.LogCaptureFixture,
    *,
    strict: bool = False,
    others: Optional[Dict[str, str]] = None,
) -> _Outcome:
    """Refactor ``pkg/lib.py`` holding ``source``, beside ``others`` (with --cross-module if any)."""
    package = tmp_path / "pkg"
    package.mkdir()
    (package / "__init__.py").write_text("")
    path = package / "lib.py"
    path.write_text(source)
    for name, text in (others or {}).items():
        (package / name).write_text(text)
    shutil.copy(path, tmp_path / "original.py")
    engine = UnificationRefactorEngine(
        min_lines=3,
        skip_trivial_helpers=False,
        strict=strict,
        cross_module_helpers=bool(others),
    )
    with (
        caplog.at_level(logging.DEBUG, logger="towel.rejections"),
        contextlib.redirect_stdout(io.StringIO()),
        contextlib.redirect_stderr(io.StringIO()),
    ):
        engine.refactor_directory_to_fixed_point(str(package), str(package), progress="none")
    reasons = tuple(
        record.getMessage()[len("REJECT[") :].split("]")[0]
        for record in caplog.records
        if record.name == "towel.rejections" and record.getMessage().startswith("REJECT[")
    ) + tuple(
        "unadjustable_stacklevel"
        for record in caplog.records
        if record.getMessage().startswith("UNADJUSTABLE STACKLEVEL:")
    )
    return _Outcome(source, path.read_text(), path, reasons)


def _load(path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"towel_stacklevel_{next(_modules)}", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


Attribution = Tuple[str, int]


def _through_a_caller(function: Callable[[int], object], value: int) -> object:
    """One more frame of the test's own, so stacklevel=3 also lands in this file."""
    return function(value)


def _attributions(path: Path, names: Sequence[str] = ("first", "second")) -> List[Attribution]:
    """Where each function's warning points, calling every function from one line."""
    module = _load(path)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        for name in names:
            result = _through_a_caller(getattr(module, name), 1)
            if asyncio.iscoroutine(result):
                asyncio.run(result)
    return [(str(Path(w.filename).resolve()), w.lineno) for w in caught]


def _where(path: Path, attribution: Attribution) -> Tuple[str, Optional[str]]:
    """The file a warning names and, in ``path``, the innermost function holding its line."""
    filename, line = attribution
    if Path(filename) != path.resolve():
        return filename, None
    holder = None
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and (
            node.lineno <= line <= (node.end_lineno or node.lineno)
        ):
            if holder is None or node.lineno > holder.lineno:
                holder = node
    return filename, None if holder is None else holder.name


def _assert_same_frames(
    tmp_path: Path, outcome: _Outcome, names: Sequence[str] = ("first", "second")
) -> None:
    """Every warning the functions ``names`` issue names the same frame after as before.

    Above the module the line must match too; inside it, line numbers move
    with any refactoring, so the frame is identified by its function.
    """
    original = tmp_path / "original.py"
    before = [_where(original, a) for a in _attributions(original, names)]
    after = [_where(outcome.path, a) for a in _attributions(outcome.path, names)]
    assert after == [
        (str(outcome.path.resolve()), name) if name is not None else (filename, None)
        for filename, name in before
    ], outcome.after
    outside = [a for a in _attributions(original, names) if Path(a[0]) != original.resolve()]
    assert outside == [
        a for a in _attributions(outcome.path, names) if Path(a[0]) != outcome.path.resolve()
    ]


def _helpers(source: str) -> List[Union[ast.FunctionDef, ast.AsyncFunctionDef]]:
    return [
        node
        for node in ast.walk(ast.parse(source))
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and "extracted_func" in node.name
    ]


def _warn_calls(node: ast.AST) -> List[ast.Call]:
    """The calls of ``warnings.warn``, under the names the cases use, or of a callee that warns."""
    return [
        call
        for call in ast.walk(node)
        if isinstance(call, ast.Call)
        and (
            (isinstance(call.func, ast.Attribute) and call.func.attr == "warn")
            or (
                isinstance(call.func, ast.Name) and call.func.id in {"warn", "alert", "_deprecated"}
            )
        )
    ]


def _stacklevel(call: ast.Call) -> Optional[int]:
    """The literal stacklevel of ``call``, 1 when it gives none."""
    level: Optional[ast.expr] = next(
        (keyword.value for keyword in call.keywords if keyword.arg == "stacklevel"),
        call.args[2] if len(call.args) > 2 else None,
    )
    if level is None:
        return 1
    return level.value if isinstance(level, ast.Constant) and isinstance(level.value, int) else None


def _assert_moved_with_one_added_frame(outcome: _Outcome, original_level: int) -> None:
    helpers = _helpers(outcome.after)
    moved = [call for helper in helpers for call in _warn_calls(helper)]
    assert len(moved) == 1, outcome.after
    assert _stacklevel(moved[0]) == original_level + 1, outcome.after


def _assert_left_in_place(outcome: _Outcome) -> None:
    """No helper holds a warning, and the functions still issue their own."""
    assert not any(_warn_calls(helper) for helper in _helpers(outcome.after)), outcome.after
    tree = ast.parse(outcome.after)
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in {
            "first",
            "second",
        }:
            assert _warn_calls(node), outcome.after
    assert "unadjustable_stacklevel" in outcome.reasons, outcome.reasons


def _keyword(level: str) -> Callable[[str], str]:
    return lambda message: (f"warnings.warn({message!r}, DeprecationWarning, stacklevel={level})")


# --- The argument ---------------------------------------------------------

_PROBE = """
import warnings


def outer(function):
    return function()


def original():
    warnings.warn("w", stacklevel=LEVEL)


def helper():
    warnings.warn("w", stacklevel=LEVEL + 1)


def extracted():
    helper()


async def async_original():
    warnings.warn("w", stacklevel=LEVEL)


async def async_helper():
    warnings.warn("w", stacklevel=LEVEL + 1)


async def async_extracted():
    await async_helper()
"""


@pytest.mark.parametrize("asynchronous", [False, True], ids=["sync", "async"])
@pytest.mark.parametrize(
    "filename",
    ["/project/pkg/module.py", "/project/importlib/_bootstrap_module.py"],
    ids=["ordinary-file", "file-the-warnings-machinery-skips"],
)
@pytest.mark.parametrize("level", range(1, 7))
def test_one_more_level_from_a_helper_the_function_calls_names_the_same_frame(
    level: int, filename: str, asynchronous: bool
) -> None:
    """The argument the adjustment rests on, on this interpreter.

    Above the module the frame is the same at the same line; inside it, at
    level 1, the warning moves from the warn line to the helper call.
    """
    source = _PROBE.replace("LEVEL", str(level))
    namespace: dict[str, object] = {"__name__": "probe"}
    exec(compile(source, filename, "exec"), namespace)  # nosec B102 - a fixed test source
    lines = source.splitlines()
    prefix = "async_" if asynchronous else ""

    def attributions() -> List[Attribution]:
        found = []
        for name in ("original", "extracted"):
            function = namespace[prefix + name]
            assert callable(function)
            call = (lambda: asyncio.run(function())) if asynchronous else function
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always")
                outer = namespace["outer"]
                assert callable(outer)
                outer(call)  # every call from this one line
            [warning] = caught
            found.append((warning.filename, warning.lineno))
        return found

    before, after = attributions()
    if level == 1:
        assert before[0] == after[0] == filename
        assert lines[before[1] - 1].strip().startswith("warnings.warn")
        assert lines[after[1] - 1].strip() in {"helper()", "await async_helper()"}
    else:
        assert after == before


# --- The adjustment -------------------------------------------------------


@pytest.mark.parametrize("strict", [False, True], ids=["relaxed", "strict"])
@pytest.mark.parametrize("level", [2, 3])
def test_a_literal_stacklevel_gains_one_and_names_the_same_frame(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, level: int, strict: bool
) -> None:
    """The jsonschema shape: the warning names the importer's file, before and after."""
    if strict and lifetime_refusal_profile():
        pytest.skip("strict mode cannot certify release order on this runtime and extracts nothing")
    outcome = _refactored(tmp_path, _pair(_keyword(str(level))), caplog, strict=strict)
    _assert_moved_with_one_added_frame(outcome, level)
    _assert_same_frames(tmp_path, outcome)
    assert all(Path(f).name == Path(__file__).name for f, _ in _attributions(outcome.path))


def test_a_positional_stacklevel_gains_one(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    outcome = _refactored(
        tmp_path,
        _pair(lambda m: f"warnings.warn({m!r}, DeprecationWarning, 2)"),
        caplog,
    )
    _assert_moved_with_one_added_frame(outcome, 2)
    _assert_same_frames(tmp_path, outcome)


def test_warn_imported_under_another_name_is_adjusted(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    outcome = _refactored(
        tmp_path,
        _pair(
            lambda m: f"alert({m!r}, stacklevel=2)",
            header="from warnings import warn as alert\n",
        ),
        caplog,
    )
    _assert_moved_with_one_added_frame(outcome, 2)
    _assert_same_frames(tmp_path, outcome)


def test_the_default_stacklevel_names_the_original_function(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """stacklevel=1 named the line in first or second; now it names their call of the helper."""
    outcome = _refactored(tmp_path, _pair(lambda m: f"warnings.warn({m!r})"), caplog)
    _assert_moved_with_one_added_frame(outcome, 1)
    _assert_same_frames(tmp_path, outcome)
    after = _attributions(outcome.path)
    assert len(set(after)) == 2, "each site keeps a location of its own for the registry"


def test_default_level_warnings_are_still_shown_once_per_site(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """The warnings registry deduplicates by location: one helper line must not merge the sites."""
    outcome = _refactored(tmp_path, _pair(lambda m: "warnings.warn('plain')"), caplog)
    _assert_moved_with_one_added_frame(outcome, 1)

    def shown(path: Path) -> int:
        module = _load(path)
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("default")
            for value in range(2):
                module.first(value)
                module.second(value)
        return len(caught)

    assert shown(outcome.path) == shown(tmp_path / "original.py") == 2


def test_an_async_helper_gains_one(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    source = (
        _pair(
            _keyword("2"),
            header="import asyncio\nimport warnings\n",
            prefix="await asyncio.sleep(0)\n",
        )
        .replace("def first", "async def first")
        .replace("def second", "async def second")
    )
    outcome = _refactored(tmp_path, source, caplog)
    helper = _helpers(outcome.after)
    assert helper and isinstance(helper[0], ast.AsyncFunctionDef), outcome.after
    _assert_moved_with_one_added_frame(outcome, 2)
    _assert_same_frames(tmp_path, outcome)


# --- Refusals ---------------------------------------------------------------


REFUSED = {
    "variable": (_keyword("level"), "import warnings\n\nlevel = 2\n"),
    "expression": (_keyword("level + 1"), "import warnings\n\nlevel = 1\n"),
    "counts-its-own-frames": (
        _keyword("_depth()"),
        "import inspect\nimport warnings\n\n\n"
        "def _depth():\n    return len(inspect.stack()) - 1\n",
    ),
    "zero": (_keyword("0"), "import warnings\n"),
    "skip-file-prefixes": (
        lambda m: (f"warnings.warn({m!r}, stacklevel=2, skip_file_prefixes=('/nowhere',))"),
        "import warnings\n",
    ),
    "keyword-arguments": (
        lambda m: f"warnings.warn({m!r}, **options)",
        "import warnings\n\noptions = {'stacklevel': 2}\n",
    ),
    "warn-in-a-lambda": (
        lambda m: f"(lambda: warnings.warn({m!r}, stacklevel=2))()",
        "import warnings\n",
    ),
    "warn-reached-through-a-call": (
        lambda m: f"_deprecated({m!r})",
        "import warnings\n\n\n"
        "def _deprecated(message):\n"
        "    warnings.warn(message, DeprecationWarning, stacklevel=3)\n",
    ),
    "stacklevel-forwarded": (
        lambda m: f"_deprecated({m!r}, stacklevel=2)",
        "import warnings\n\n\n"
        "def _deprecated(message, stacklevel):\n"
        "    warnings.warn(message, DeprecationWarning, stacklevel=stacklevel + 1)\n",
    ),
    "warn-name-bound-twice": (
        _keyword("2"),
        "import warnings\n\n\ndef other(warnings):\n    return warnings\n",
    ),
}


RUNS_FROM_3_12 = frozenset({"skip-file-prefixes"})
"""Cases whose code only runs on Python 3.12+; Towel refuses them on any version."""


@pytest.mark.parametrize("case", sorted(REFUSED))
def test_a_stacklevel_towel_cannot_keep_leaves_the_warning_in_place(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, case: str
) -> None:
    warn, header = REFUSED[case]
    outcome = _refactored(tmp_path, _pair(warn, header=header), caplog)
    _assert_left_in_place(outcome)
    if case not in RUNS_FROM_3_12 or sys.version_info >= (3, 12):
        _assert_same_frames(tmp_path, outcome)


def test_two_default_level_warnings_in_one_block_are_refused(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Both would name the one line of the helper call, and the registry would merge them."""
    outcome = _refactored(
        tmp_path,
        _pair(lambda m: f"warnings.warn({m!r})\nwarnings.warn('again')"),
        caplog,
    )
    _assert_left_in_place(outcome)


@pytest.mark.skipif(sys.version_info < (3, 12), reason="the type statement is Python 3.12+")
def test_a_warning_in_a_type_alias_value_is_refused(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """``type _T = ...`` evaluates its value in a frame of its own, when ``__value__`` is read.

    Whoever reads it is the frame the warning names, not the block, so raising
    the level in a helper would name a frame one higher.
    """
    outcome = _refactored(
        tmp_path,
        _pair(
            lambda m: f"type _T = warnings.warn({m!r}, DeprecationWarning, stacklevel=2)",
            returned="total, _T",
        ),
        caplog,
    )

    def read_aliases(path: Path) -> List[Attribution]:
        module = _load(path)
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            for name in ("first", "second"):
                _through_a_caller(lambda value: getattr(module, name)(value)[1].__value__, 1)
        return [(str(Path(w.filename).resolve()), w.lineno) for w in caught]

    assert read_aliases(outcome.path) == read_aliases(tmp_path / "original.py"), outcome.after
    _assert_left_in_place(outcome)


def test_a_default_level_warning_in_a_callee_does_not_refuse(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A callee warning at its own frame names the callee whoever calls it."""
    outcome = _refactored(
        tmp_path,
        _pair(
            lambda m: f"_note({m!r})",
            header="import warnings\n\n\ndef _note(message):\n    warnings.warn(message)\n",
        ),
        caplog,
    )
    assert _helpers(outcome.after), outcome.after
    _assert_same_frames(tmp_path, outcome)


def test_a_helper_in_another_module_is_refused(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A helper's file could differ from the original's in what the warnings machinery skips.

    Without the warning, the same two functions share a helper across the modules.
    """
    body = _body(_keyword("2")("deprecated"), prefix="print(NAME)\n")
    other = (
        "import warnings\n\nfrom pkg.lib import first\n\n\n"
        f"def third(value):\n{body.replace('NAME', repr('third'))}"
    )
    outcome = _refactored(
        tmp_path,
        f"import warnings\n\n\ndef first(value):\n{body.replace('NAME', repr('first'))}",
        caplog,
        others={"other.py": other},
    )
    assert not outcome.changed, outcome.after
    assert (outcome.path.parent / "other.py").read_text() == other
    assert "unadjustable_stacklevel" in outcome.reasons, outcome.reasons


def test_a_block_holding_a_warning_does_not_reuse_an_existing_function(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """``notify``'s stacklevel serves notify's callers; ``caller`` must keep naming its own."""
    body = _body(_keyword("2")("deprecated"))
    source = (
        f"import warnings\n\n\ndef notify(value):\n{body}\n\n"
        f"def caller(value):\n    print('caller')\n{body}"
    )
    outcome = _refactored(tmp_path, source, caplog)
    original = tmp_path / "original.py"
    names = ("notify", "caller")
    assert _attributions(outcome.path, names) == _attributions(original, names), outcome.after


# --- References to the warnings module other than a direct call -----------------


_QUIET_SINK = (
    "class _Quiet:\n    def warn(self, *args, **kwargs):\n        pass\n\n\n_QUIET = _Quiet()\n"
)


@pytest.mark.parametrize(
    "arguments",
    ["'deprecated', DeprecationWarning, 2", "'deprecated'"],
    ids=["stacklevel-2", "default-stacklevel"],
)
def test_the_warnings_module_unified_with_another_receiver_is_refused(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, arguments: str
) -> None:
    """``warnings.warn`` and ``sink.warn`` unify into ``_param_0.warn``: the site passes ``warnings``.

    The helper's call is not one Towel can see as ``warnings.warn``, so it would
    move unadjusted and ``first``'s warning would name a frame lower.
    """
    body = textwrap.indent(
        "total = value + 1\nRECEIVER.warn(ARGS)\ntotal = total * 2\ntotal = total - 3\n"
        "total = total * 5\nreturn total\n",
        "    ",
    ).replace("ARGS", arguments)
    source = (
        f"import warnings\n\n\n{_QUIET_SINK}\n\n"
        f"def first(value, sink=_QUIET):\n{body.replace('RECEIVER', 'warnings')}\n\n"
        f"def second(value, sink=_QUIET):\n{body.replace('RECEIVER', 'sink')}"
    )
    outcome = _refactored(tmp_path, source, caplog)
    _assert_same_frames(tmp_path, outcome)
    assert "unadjustable_stacklevel" in outcome.reasons, outcome.reasons


REFERENCED = {
    "module-passed-as-a-value": (
        lambda m: f"_emit(warnings, {m!r})",
        "import warnings\n\n\n"
        "def _emit(module, message):\n"
        "    module.warn(message, DeprecationWarning, stacklevel=3)\n",
    ),
    "warn-reached-by-getattr": (
        lambda m: f"getattr(warnings, 'warn')({m!r}, DeprecationWarning, 2)",
        "import warnings\n",
    ),
    "warn-stored-on-an-object": (
        lambda m: f"_HOLDER.warn({m!r}, DeprecationWarning, 2)",
        "import warnings\n\n\nclass _Holder:\n    def __init__(self):\n"
        "        self.warn = warnings.warn\n\n\n_HOLDER = _Holder()\n",
    ),
    "warn-stored-in-a-class-body": (
        lambda m: f"_Notices.warn({m!r}, DeprecationWarning, 2)",
        "import warnings\n\n\nclass _Notices:\n    if True:\n        warn = warnings.warn\n",
    ),
    "warn-bound-in-a-partial": (
        lambda m: f"_deprecate({m!r})",
        "import functools\nimport warnings\n\n"
        "_deprecate = functools.partial(warnings.warn, category=DeprecationWarning, stacklevel=2)\n",
    ),
    # The block makes no call: reading the property runs warn.
    "warn-reached-by-a-property-read": (
        lambda m: f"_ = (_WIDGET.old, {m!r})",
        "import functools\nimport warnings\n\n\nclass _Widget:\n"
        "    old = property(\n"
        "        functools.partial(warnings.warn, category=DeprecationWarning, stacklevel=2)\n"
        "    )\n\n\n_WIDGET = _Widget()\n",
    ),
}
"""Ways of reaching ``warnings.warn`` that Towel's names cannot follow: each is refused."""


@pytest.mark.parametrize("case", sorted(REFERENCED))
def test_warnings_reached_other_than_by_a_direct_call_is_refused(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, case: str
) -> None:
    warn, header = REFERENCED[case]
    outcome = _refactored(tmp_path, _pair(warn, header=header), caplog)
    _assert_same_frames(tmp_path, outcome)
    assert "unadjustable_stacklevel" in outcome.reasons, outcome.reasons


@pytest.mark.parametrize(
    "header, warn",
    [
        ("import warnings\n\n_warn = warnings.warn\n", "_warn"),
        ("import warnings\n\nnotices = warnings\n", "notices.warn"),
        ("from warnings import warn\n\n_warn = warn\n", "_warn"),
    ],
    ids=["function-assigned-to-a-name", "module-assigned-to-a-name", "import-assigned-on"],
)
def test_warn_bound_to_a_name_by_assignment_is_adjusted(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, header: str, warn: str
) -> None:
    """A name the module binds only to ``warnings.warn`` is ``warnings.warn``, by its binding."""
    outcome = _refactored(
        tmp_path, _pair(lambda m: f"{warn}({m!r}, DeprecationWarning, 2)", header=header), caplog
    )
    helpers = _helpers(outcome.after)
    moved = [
        call
        for helper in helpers
        for call in ast.walk(helper)
        if isinstance(call, ast.Call) and ast.unparse(call.func) == warn
    ]
    assert len(moved) == 1, outcome.after
    assert _stacklevel(moved[0]) == 3, outcome.after
    _assert_same_frames(tmp_path, outcome)


# --- Callees whose warning is issued below their own frame -----------------------


def _callee(body: str) -> str:
    return "import warnings\n\n\ndef _deprecated(message):\n" + textwrap.indent(body, "    ")


BELOW_THE_CALLEE = {
    "list-comprehension": _callee(
        "[warnings.warn(m, DeprecationWarning, stacklevel=3) for m in [message]]\n"
    ),
    "set-comprehension": _callee(
        "{warnings.warn(m, DeprecationWarning, stacklevel=3) for m in [message]}\n"
    ),
    "dict-comprehension": _callee(
        "{m: warnings.warn(m, DeprecationWarning, stacklevel=3) for m in [message]}\n"
    ),
    "generator-expression": _callee(
        "list(warnings.warn(m, DeprecationWarning, stacklevel=3) for m in [message])\n"
    ),
    "lambda": _callee("(lambda: warnings.warn(message, DeprecationWarning, stacklevel=3))()\n"),
    "nested-function": _callee(
        "def inner():\n    warnings.warn(message, DeprecationWarning, stacklevel=3)\n\n" "inner()\n"
    ),
    "nested-class": _callee(
        "class _Body:\n    warnings.warn(message, DeprecationWarning, stacklevel=3)\n"
    ),
}
"""A callee whose warning, issued in a frame it opens (or, for a comprehension on 3.12+,
in its own), names the frame that called it: moving that call would name the helper."""


@pytest.mark.parametrize("case", sorted(BELOW_THE_CALLEE))
def test_a_callee_warning_from_a_frame_below_it_is_refused(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, case: str
) -> None:
    outcome = _refactored(
        tmp_path, _pair(lambda m: f"_deprecated({m!r})", header=BELOW_THE_CALLEE[case]), caplog
    )
    _assert_same_frames(tmp_path, outcome)
    _assert_left_in_place(outcome)


def test_a_callee_skipping_frames_by_file_at_the_default_level_is_refused(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """From 3.12 a non-empty ``skip_file_prefixes`` raises the stacklevel to at least 2.

    So ``_deprecated``'s warning names its caller, which the helper would become.
    """
    header = _callee(
        "warnings.warn(message, DeprecationWarning, skip_file_prefixes=('/nowhere',))\n"
    )
    outcome = _refactored(tmp_path, _pair(lambda m: f"_deprecated({m!r})", header=header), caplog)
    if sys.version_info >= (3, 12):
        _assert_same_frames(tmp_path, outcome)
    _assert_left_in_place(outcome)


# --- Names bound outside the module's own code -----------------------------------


def test_a_builtin_shadowed_by_warn_in_one_function_stays_the_builtin_elsewhere(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """``print = warnings.warn`` in one function leaves ``print`` the builtin in the others.

    Taking the local binding for the only one would rewrite ``print('first')``
    to ``print('first', stacklevel=2)``, which raises TypeError.
    """
    header = (
        "import warnings\n\n\ndef unrelated():\n"
        "    print = warnings.warn\n    print('unrelated', stacklevel=2)\n"
    )
    outcome = _refactored(tmp_path, _pair(lambda m: f"print({m!r})", header=header), caplog)
    for path in (tmp_path / "original.py", outcome.path):
        module = _load(path)
        with contextlib.redirect_stdout(io.StringIO()) as printed:
            assert (module.first(1), module.second(1)) == (5, 5), outcome.after
        assert printed.getvalue() == "first is deprecated\nsecond is deprecated\n"
    others = [node for node in ast.parse(outcome.after).body if not _is_function(node, "unrelated")]
    assert not any("stacklevel" in ast.unparse(node) for node in others), outcome.after


def _is_function(node: ast.AST, name: str) -> bool:
    return isinstance(node, ast.FunctionDef) and node.name == name


@pytest.mark.parametrize(
    "name", ["print", "format", "__file__", "__annotate__", "__class__", "__qualname__"]
)
def test_a_name_bound_before_the_module_runs_may_be_that_binding(name: str) -> None:
    """Builtins, the globals import sets and the dunders the compiler binds are bindings no
    statement of the module shows."""
    bindings = warning_bindings(
        ast.parse(f"import warnings\n\n\ndef unrelated():\n    {name} = warnings.warn\n")
    )
    assert bindings.names.get(name) is Denotation.UNKNOWN


@pytest.mark.parametrize(
    "name", ["simplefilter", "filterwarnings", "catch_warnings", "showwarning", "formatwarning"]
)
def test_a_star_import_of_warnings_binds_its_frame_free_names(name: str) -> None:
    """``from warnings import *`` binds ``simplefilter``, so a local ``simplefilter = warn``
    does not make every ``simplefilter`` call ``warn``."""
    bindings = warning_bindings(
        ast.parse(
            "from warnings import *\nimport warnings\n\n\n"
            f"def unrelated():\n    {name} = warnings.warn\n"
        )
    )
    assert bindings.names.get(name) is Denotation.UNKNOWN


@pytest.mark.skipif(sys.version_info < (3, 14), reason="PEP 649 binds __annotate__ from 3.14")
def test_the_compilers_annotate_function_stays_itself_where_warn_shadows_it(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """An annotated module has a global ``__annotate__`` that no statement binds (PEP 649).

    Taking ``__annotate__ = warnings.warn`` in one function for its only binding
    would rewrite ``__annotate__(1)`` to ``__annotate__(1, stacklevel=2)``,
    which raises TypeError; a name with both bindings is refused.
    """
    header = (
        "import warnings\n\nVERSION: int = 1\n\n\ndef unrelated():\n"
        "    __annotate__ = warnings.warn\n    __annotate__('unrelated', stacklevel=2)\n"
    )
    source = _pair(lambda m: "ann = __annotate__(1)", header=header, returned="(total, ann)")
    source = source.replace("return (total, ann)", "return (total + 1, ann)", 1)
    outcome = _refactored(tmp_path, source, caplog)
    results = [
        (module.first(1), module.second(1))
        for module in (_load(tmp_path / "original.py"), _load(outcome.path))
    ]
    assert results[0] == results[1] == ((6, {"VERSION": int}), (5, {"VERSION": int}))
    assert "unadjustable_stacklevel" in outcome.reasons, outcome.reasons


def _in_a_class(header: str, line: Callable[[str], str]) -> str:
    """A module whose ``Widget.first`` and ``Widget.second`` hold ``line``, called by
    ``call_first`` and ``call_second``, so a warning naming its caller names those.

    The methods read ``self``, so their helper is a method of ``Widget`` too.
    """
    methods = "\n".join(
        f"    def {name}(self, value):\n"
        + textwrap.indent(_body(line(f"{name} is deprecated"), returned=returned), "    ")
        for name, returned in (("first", "total + 1"), ("second", "total + 2"))
    ).replace("value + 1", "value + self.base")
    return (
        f"import warnings\n\n\n{header}\n\n\nclass Widget:\n    base = 1\n\n{methods}\n\n"
        "_WIDGET = Widget()\n\n\n"
        "def call_first(value):\n    return _WIDGET.first(value)\n\n\n"
        "def call_second(value):\n    return _WIDGET.second(value)\n"
    )


def test_a_private_name_written_in_a_class_is_the_mangled_name_when_warn_shadows_it(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """In ``class Widget`` the name ``__log`` is ``_Widget__log``, a function of the module.

    Taking ``__log = warnings.warn`` in another function for its only binding
    would rewrite the method's ``__log(...)`` to ``_Widget__log(..., stacklevel=2)``,
    which raises TypeError; a spelling that may name either is refused.
    """
    header = (
        "def _Widget__log(label):\n    return 'logged:' + label\n\n\n"
        "def unrelated():\n    __log = warnings.warn\n    __log('unrelated', stacklevel=2)\n"
    )
    source = _in_a_class(header, lambda m: f"msg = __log({m!r})").replace(
        "return total + 1", "return (total + 1, msg)"
    )
    source = source.replace("return total + 2", "return (total + 2, msg)")
    outcome = _refactored(tmp_path, source, caplog)
    results = [
        (module.call_first(1), module.call_second(1))
        for module in (_load(tmp_path / "original.py"), _load(outcome.path))
    ]
    assert (
        results[0]
        == results[1]
        == (
            (6, "logged:first is deprecated"),
            (7, "logged:second is deprecated"),
        )
    )
    assert "unadjustable_stacklevel" in outcome.reasons, outcome.reasons


def test_warn_bound_to_a_mangled_name_is_adjusted_where_the_class_spells_it_privately(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """``_Widget__warn = warnings.warn`` is what ``__warn`` denotes inside ``class Widget``."""
    source = _in_a_class(
        "_Widget__warn = warnings.warn", lambda m: f"__warn({m!r}, DeprecationWarning, 2)"
    )
    outcome = _refactored(tmp_path, source, caplog)
    _assert_moved_with_one_added_frame_under(outcome, "__warn", 2)
    _assert_same_frames(tmp_path, outcome, ("call_first", "call_second"))


def _assert_moved_with_one_added_frame_under(outcome: _Outcome, name: str, level: int) -> None:
    moved = [
        call
        for helper in _helpers(outcome.after)
        for call in ast.walk(helper)
        if isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and call.func.id == name
    ]
    assert len(moved) == 1, outcome.after
    assert _stacklevel(moved[0]) == level + 1, outcome.after


MANGLED_CALLEES = {
    "module-function-called-from-the-class": (
        "def _Widget__deprecated(message):\n"
        "    warnings.warn(message, DeprecationWarning, stacklevel=3)",
        lambda m: f"__deprecated({m!r})",
    ),
    "private-method-called-by-its-mangled-name": (
        "class _Old:\n    def __deprecated(self, message):\n"
        "        warnings.warn(message, DeprecationWarning, stacklevel=3)\n\n\n_OLD = _Old()",
        lambda m: f"_OLD._Old__deprecated({m!r})",
    ),
}
"""A callee that names its caller's frame, called by a spelling its definition does not use."""


@pytest.mark.parametrize("case", sorted(MANGLED_CALLEES))
def test_a_callee_that_names_its_caller_is_refused_under_its_mangled_name(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, case: str
) -> None:
    header, line = MANGLED_CALLEES[case]
    outcome = _refactored(tmp_path, _in_a_class(header, line), caplog)
    _assert_same_frames(tmp_path, outcome, ("call_first", "call_second"))
    assert "unadjustable_stacklevel" in outcome.reasons, outcome.reasons


# --- Callees reached through another name ---------------------------------------

_RAW = (
    "import functools\nimport warnings\n\n\n"
    "def _raw_deprecated(message):\n"
    "    warnings.warn(message, DeprecationWarning, stacklevel=3)\n\n\n"
)

ALIASED = {
    "alias": (_RAW + "_deprecated = _raw_deprecated\n", "_deprecated"),
    "alias-of-an-alias": (
        _RAW + "_middle = _raw_deprecated\n_deprecated = _middle\n",
        "_deprecated",
    ),
    "in-a-container": (
        _RAW + "_HANDLERS = {'deprecated': _raw_deprecated}\n",
        "_HANDLERS['deprecated']",
    ),
    "in-a-partial": (_RAW + "_deprecated = functools.partial(_raw_deprecated)\n", "_deprecated"),
}
"""A callee that names its caller's frame, called through a name or value other than its own.

``alias`` is also the shape ``merge_module_helpers`` leaves at the end of a run.
"""


@pytest.mark.parametrize("case", sorted(ALIASED))
def test_a_callee_that_names_its_caller_is_refused_under_any_name(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, case: str
) -> None:
    header, callee = ALIASED[case]
    outcome = _refactored(tmp_path, _pair(lambda m: f"{callee}({m!r})", header=header), caplog)
    _assert_same_frames(tmp_path, outcome)
    assert "unadjustable_stacklevel" in outcome.reasons, outcome.reasons


_WARNS_FOR_ITS_CALLER = "warnings.warn(message, DeprecationWarning, stacklevel=STACKLEVEL)"

UNNAMED = {
    "class-constructor": (
        "class OldWidget:\n    def __init__(self, message):\n        WARN\n",
        lambda m: f"_ = OldWidget({m!r})",
        2,
    ),
    "module-lambda": (
        "_deprecated = lambda message: WARN\n",
        lambda m: f"_deprecated({m!r})",
        3,
    ),
    "factory-lambda": (
        "def _make():\n    return lambda message: WARN\n\n\n_deprecated = _make()\n",
        lambda m: f"_deprecated({m!r})",
        3,
    ),
    "registering-decorator": (
        "_HANDLERS = {}\n\n\ndef _register(function):\n"
        "    _HANDLERS['deprecated'] = function\n    return function\n\n\n"
        "@_register\ndef _raw_deprecated(message):\n    WARN\n",
        lambda m: f"_HANDLERS['deprecated']({m!r})",
        3,
    ),
    "property": (
        "class _Widget:\n    @property\n    def old(self):\n"
        "        message = 'old'\n        WARN\n\n\n_WIDGET = _Widget()\n",
        lambda m: f"_ = (_WIDGET.old, {m!r})",
        2,
    ),
    # Read into a name, which escapes nothing: the read itself runs the getter.
    "property-read": (
        "class _Widget:\n    @property\n    def old(self):\n"
        "        message = 'old'\n        WARN\n\n\n_WIDGET = _Widget()\n",
        lambda m: f"_ = _WIDGET.old\n_ = {m!r}",
        2,
    ),
    "classmethod": (
        "class _Old:\n    @classmethod\n    def make(cls, message):\n        WARN\n",
        lambda m: f"_Old.make({m!r})",
        3,
    ),
    "call-hook": (
        "class _Deprecator:\n    def __call__(self, message):\n        WARN\n\n\n"
        "_deprecated = _Deprecator()\n",
        lambda m: f"_deprecated({m!r})",
        3,
    ),
    "attribute-hook": (
        "class _Lazy:\n    def __getattr__(self, message):\n        WARN\n\n\n_LAZY = _Lazy()\n",
        lambda m: f"_ = (_LAZY.missing, {m!r})",
        2,
    ),
}
"""A same-module callee that names its caller's frame, run by code that never calls its name.

Each is the module's header, the block's line, and the callee's stacklevel.
"""


@pytest.mark.parametrize("case", sorted(UNNAMED))
def test_a_callee_that_names_its_caller_is_refused_when_reached_without_its_name(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, case: str
) -> None:
    header, line, level = UNNAMED[case]
    warn = _WARNS_FOR_ITS_CALLER.replace("STACKLEVEL", str(level))
    outcome = _refactored(
        tmp_path, _pair(line, header="import warnings\n\n\n" + header.replace("WARN", warn)), caplog
    )
    _assert_same_frames(tmp_path, outcome)
    assert "unadjustable_stacklevel" in outcome.reasons, outcome.reasons


UNREACHED = {
    # Run through the module object, by code in other modules.
    "module-getattr": "def __getattr__(message):\n    WARN\n",
    # Bases, isinstance and annotations do not call it.
    "class-used-as-a-value": (
        "class OldWidget:\n    def __init__(self, message):\n        WARN\n\n\n"
        "class NewWidget(OldWidget):\n    pass\n\n\n"
        "def is_old(widget: OldWidget) -> bool:\n    return isinstance(widget, OldWidget)\n"
    ),
}
"""Frame-counting code that no block can reach: a block's own warning is still adjusted."""


@pytest.mark.parametrize("case", sorted(UNREACHED))
def test_frame_counting_code_no_block_reaches_does_not_refuse(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, case: str
) -> None:
    warn = _WARNS_FOR_ITS_CALLER.replace("STACKLEVEL", "2")
    outcome = _refactored(
        tmp_path,
        _pair(
            _keyword("2"), header="import warnings\n\n\n" + UNREACHED[case].replace("WARN", warn)
        ),
        caplog,
    )
    _assert_moved_with_one_added_frame(outcome, 2)
    _assert_same_frames(tmp_path, outcome)


# --- Call sites that do not stand on lines of their own -------------------------


def test_a_default_level_warning_whose_call_would_share_a_line_is_refused(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """The only block holding the second warning starts after a ``;``.

    Its helper call would stand on the first warning's line, and the registry,
    keyed by text and line, would show the two warnings once.
    """
    source = "import warnings\n\n\n" + "\n\n".join(
        f"def {name}(value):\n"
        "    warnings.warn('deprecated'); total = value + 1\n"
        "    warnings.warn('deprecated')\n"
        "    return total * 2\n"
        for name in ("first", "second")
    )
    outcome = _refactored(tmp_path, source, caplog)

    def shown(path: Path) -> int:
        module = _load(path)
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("default")
            module.first(1)
        return len(caught)

    assert shown(outcome.path) == shown(tmp_path / "original.py") == 2, outcome.after
    assert "unadjustable_stacklevel" in outcome.reasons, outcome.reasons


def test_a_default_level_warning_in_an_expression_is_refused(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """An expression's helper call stands inside a statement, on lines it may share."""
    expression = "(\n        value\n        + (warnings.warn({m!r}) or 0)\n        + 1\n    )\n"
    source = (
        "import warnings\n\n\n"
        f"def first(value):\n    total = {expression.format(m='first')}    return total\n\n\n"
        f"def second(value):\n    return {expression.format(m='second')}"
    )
    outcome = _refactored(tmp_path, source, caplog)
    assert not outcome.changed, outcome.after
    assert "unadjustable_stacklevel" in outcome.reasons, outcome.reasons


# --- What a call site may pass ---------------------------------------------------

_SITE_MODULE = (
    "import warnings\n\n\n"
    "def _deprecated(message):\n"
    "    warnings.warn(message, DeprecationWarning, stacklevel=3)\n"
)


@pytest.mark.parametrize(
    "call, refused",
    [
        ("helper(value, warnings)", True),
        ("helper(value, warnings.warn)", True),
        ("helper(value, lambda: warnings.warn('w', stacklevel=2))", True),
        ("helper(value, lambda: _deprecated('w'))", True),
        ("helper(value, lambda m: print(m))", False),
        ("helper(value, _deprecated('w'))", False),
        ("helper(value, warnings.simplefilter)", False),
    ],
)
def test_a_call_site_may_not_pass_warnings_or_defer_a_frame_count(call: str, refused: bool) -> None:
    """Arguments run in the original frame before the helper; a lambda runs below the helper.

    Passing the warnings module or ``warn`` is never proved; an eager call of a
    callee that counts frames still runs in the original frame.
    """
    bindings = warning_bindings(ast.parse(_SITE_MODULE))
    found = site_refusal(ast.parse(call, mode="eval").body, bindings)
    assert (found is not None) == refused, found


# --- Fixed-point runs ---------------------------------------------------------


def test_a_helper_extracted_from_an_adjusted_helper_adds_one_more_frame(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """``first`` and ``second`` share a helper (2 becomes 3); its body and ``third`` (3) share another.

    The inner helper's warning then passes 4, and every function's warning
    names the frame it named before.
    """
    source = "import warnings\n\n\n" + "\n\n".join(
        f"def {name}(value):\n    {first_line}\n" + _body(_keyword(str(level))("deprecated"))
        for name, first_line, level in (
            ("first", "print('first')", 2),
            ("second", "print('second')", 2),
            ("third", "log = []", 3),
        )
    )
    outcome = _refactored(tmp_path, source, caplog)
    levels = sorted(
        _stacklevel(call) or 0 for helper in _helpers(outcome.after) for call in _warn_calls(helper)
    )
    assert levels == [4], outcome.after
    names = ("first", "second", "third")
    original = tmp_path / "original.py"
    assert _attributions(outcome.path, names) == _attributions(original, names), outcome.after


def test_a_block_calling_an_adjusted_helper_is_refused() -> None:
    """A helper whose warning passes 2 or more names a frame above it: wrapping its call moves that."""
    module = ast.parse(
        "import warnings\n\n\n"
        "def __extracted_func_0(value):\n"
        "    warnings.warn('deprecated', DeprecationWarning, stacklevel=3)\n"
        "    return value\n\n\n"
        "def first(value):\n"
        "    print('first')\n"
        "    return __extracted_func_0(value)\n"
    )
    first = module.body[-1]
    assert isinstance(first, ast.FunctionDef)
    assert stacklevel_refusal(first.body, warning_bindings(module)) is not None
