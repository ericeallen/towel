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

"""Extraction preserves bindings that a class scope spells in two ways."""

import ast
from pathlib import Path
from textwrap import indent

import pytest

from tests.test_by_value_arguments import _assert_deferred_sites, _run_isolated
from tests.test_cli_integration import invoke


def _rewrite(tmp_path: Path, source: str, expected: str, strict: bool) -> Path:
    project, output = tmp_path / "sample", tmp_path / "out"
    project.mkdir()
    (project / "program.py").write_text(source)
    (project / "pyproject.toml").write_text('[project]\nname="example"\nversion="0"\n')
    assert _run_isolated(project / "program.py") == (0, expected, "")
    result = invoke(
        [
            "dry",
            str(project),
            str(output),
            "--strict" if strict else "--no-strict",
            "--no-types",
            "--no-format",
            "--no-interactive",
        ]
    )
    assert result.status == 0, result.stderr
    program = output / "program.py"
    assert _run_isolated(program) == (0, expected, "")
    return program


@pytest.mark.parametrize("strict", [False, True], ids=["relaxed", "strict"])
@pytest.mark.parametrize(
    "placement, declaration, declared, target, cluster",
    [
        ("static", "global", "__X", "_C__X", False),
        ("nested", "global", "_C__X", "__X", False),
        ("nested", "nonlocal", "__X", "_C__X", False),
        ("static", "global", "__X", "_C__X", True),
    ],
    ids=["module-helper", "nested-helper-reverse", "enclosing-cell", "joining-site"],
)
def test_a_store_using_the_other_spelling_of_a_declared_name_stays_at_its_site(
    tmp_path: Path,
    strict: bool,
    placement: str,
    declaration: str,
    declared: str,
    target: str,
    cluster: bool,
) -> None:
    sites = (
        {"first": "~2", "second": "~3", "third": "~1.5"}
        if cluster
        else {"first": "~2", "second": "~1.5"}
    )
    defs = []
    alias_sites = set()
    for name, argument in sites.items():
        uses_alias = not cluster or name == "third"
        if uses_alias:
            alias_sites.add(name)
        defs.append(
            ("@staticmethod\n" if placement == "static" else "")
            + f"def {name}():\n"
            + f"    {declaration} {declared if uses_alias else target}\n"
            + f"    {target} = 5\n"
            + f"    result = {argument}\n"
            + '    print(result)\n    print("end")\n    print("done")\n'
        )
    source = "_C__X = 0\nclass C:\n"
    if placement == "nested":
        source += "    @staticmethod\n    def run():\n"
        source += "        " + ("global _C__X" if declaration == "global" else "_C__X = 0") + "\n"
        source += indent("\n".join(defs), "        ")
        prefix, driver_indent = "", "        "
    else:
        source += indent("\n".join(defs), "    ")
        prefix, driver_indent = "C.", ""
    driver = "".join(
        f"_C__X = 0\ntry:\n    {prefix}{name}()\nexcept TypeError:\n    print('caught', _C__X)\n"
        for name in sites
    )
    source += indent(driver, driver_indent)
    if placement == "nested":
        source += "C.run()\n"
    expected = "-3\nend\ndone\n" + ("-4\nend\ndone\n" if cluster else "") + "caught 5\n"
    program = _rewrite(tmp_path, source, expected, strict)
    if cluster:
        _assert_deferred_sites(
            program.parent, {"first": "~2", "second": "~3"}, "result = {thunk}()"
        )
    callers = {
        node.name: node
        for node in ast.walk(ast.parse(program.read_text()))
        if isinstance(node, ast.FunctionDef)
    }
    for name in alias_sites:
        assert any(
            isinstance(node, ast.Name) and node.id == target and isinstance(node.ctx, ast.Store)
            for statement in callers[name].body
            for node in ast.walk(statement)
        ), ast.unparse(callers[name])


@pytest.mark.parametrize("strict", [False, True], ids=["relaxed", "strict"])
@pytest.mark.parametrize("parameter", [False, True], ids=["local", "parameter"])
def test_a_helper_cannot_snapshot_the_slot_its_other_spelling_updates(
    tmp_path: Path, strict: bool, parameter: bool
) -> None:
    source = "class C:\n"
    for name, argument in (("first", "~2"), ("second", "~1.5")):
        source += f"    def {name}(self{', __X=1' if parameter else ''}):\n"
        if not parameter:
            source += "        __X = 1\n"
        source += f"""        _C__X = 5
        result = {argument}
        print(result, __X)
        print('end')
        print('done')
"""
    source += "C().first()\ntry:\n    C().second()\nexcept TypeError:\n    print('caught')\n"
    _rewrite(tmp_path, source, "-3 5\nend\ndone\ncaught\n", strict)
