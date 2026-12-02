# Copyright 2026 Eric Allen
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

"""Compare Towel's by-value decisions with CPython's compiled frame layout."""

import ast
from itertools import product
from types import CodeType

import pytest

from towel.api import UnificationRefactorEngine
from towel.unification.scope_analyzer import FunctionSymbols, ScopeAnalyzer

_CAPTURE = (
    "read = lambda: {name}",
    "read = ({name} for i in ())",
    "read = [lambda: {name} for i in ()]",
    "class R:\n            {name} = 0\n            def read(self): return {name}",
    "read = lambda {name}={name}: {name}",
    "read = lambda: (lambda: {name})",
    "pass",
)


def test_only_module_reads_at_every_site_are_certain_in_the_helper() -> None:
    source = """\
def stable(): pass
def shadowed(): pass
def first(local): return stable, shadowed, local
def second(local, shadowed): return stable, shadowed, local
"""
    module = ast.parse(source)
    analyzer = ScopeAnalyzer()
    analyzer.analyze(module, source=source)
    available = {"stable", "shadowed", "local"}
    sites = [
        (function, function.body, analyzer, available)
        for function in module.body[-2:]
        if isinstance(function, ast.FunctionDef)
    ]
    policy = UnificationRefactorEngine(strict=False)._value_policy(sites, ({}, {}))
    assert policy.by_value_names == (available, available)
    assert policy.certain_names == {"stable"}


def test_an_ast_without_its_source_supplies_no_compiler_evidence() -> None:
    source = "def read(value): return value\n"
    module = ast.parse(source)
    analyzer = ScopeAnalyzer()
    analyzer.analyze(module, source=source)
    assert analyzer.function_symbols(("read", 1)).plain_locals == {"value"}
    analyzer.analyze(module)
    assert analyzer.function_symbols(("read", 1)) == FunctionSymbols()


@pytest.mark.parametrize("with_source", [True, False], ids=["source", "tree"])
def test_by_value_names_match_the_compiled_frames(with_source: bool) -> None:
    """Closures, generator and comprehension frames may capture any subset of x, y, z."""
    source = "def stable(): pass\nmodule_data = 1\ndef make():\n    outer = 4\n"
    for index, captures in enumerate(product(_CAPTURE, repeat=3)):
        source += f"    def measured_{index}(x, y, z):\n"
        for capture, name in zip(captures, ("x", "y", "z")):
            source += "        " + capture.format(name=name) + "\n"
        source += "        return x, y, z, outer, stable, module_data\n"

    module = ast.parse(source)
    analyzer = ScopeAnalyzer()
    analyzer.analyze(module, source=source if with_source else None)
    functions = {
        node.name: node
        for node in ast.walk(module)
        if isinstance(node, ast.FunctionDef) and node.name.startswith("measured_")
    }
    available = {"x", "y", "z", "outer", "stable", "module_data"}
    engines = [UnificationRefactorEngine(strict=mode) for mode in (False, True)]
    pending = [compile(source, "<compiled-frames>", "exec", dont_inherit=True)]
    measured = set()
    while pending:
        code = pending.pop()
        pending.extend(child for child in code.co_consts if isinstance(child, CodeType))
        if code.co_name in functions:
            measured.add(code.co_name)
            function = functions[code.co_name]
            plain = available.intersection(code.co_varnames).difference(code.co_cellvars)
            for engine in engines:
                expected = plain if engine.strict else plain | {"stable"}
                actual = engine._by_value_names(function, function.body, analyzer, available)
                assert actual == expected, code.co_name
    assert measured == functions.keys()
    assert len(measured) == len(_CAPTURE) ** 3


@pytest.mark.parametrize("with_source", [True, False], ids=["source", "tree"])
def test_decorated_function_slots_for_a_comprehension_are_not_its_own_locals(
    with_source: bool,
) -> None:
    source = """\
def stable(): pass
data = 0

@stable
def measured(value):
    [data for data in ()]
    return value, data, stable
"""
    module = ast.parse(source)
    measured = module.body[-1]
    assert isinstance(measured, ast.FunctionDef)
    analyzer = ScopeAnalyzer()
    analyzer.analyze(module, source=source if with_source else None)
    engine = UnificationRefactorEngine(strict=False)
    assert engine._by_value_names(
        measured, measured.body, analyzer, {"value", "data", "stable"}
    ) == {"value", "stable"}


@pytest.mark.parametrize("declaration", ["global", "nonlocal"])
def test_private_declaration_applies_to_an_explicitly_mangled_target(declaration: str) -> None:
    source = f"""\
_C__value = 0
def outer():
    _C__value = 0
    class C:
        def measured(self):
            {declaration} __value
            _C__value = 3
            [_C__value for _C__value in ()]
            return __value
"""
    module = ast.parse(source)
    function = next(
        node
        for node in ast.walk(module)
        if isinstance(node, ast.FunctionDef) and node.name == "measured"
    )
    analyzer = ScopeAnalyzer()
    analyzer.analyze(module)
    assert analyzer.function_symbols(("measured", function.lineno)).plain_locals == {"self"}
