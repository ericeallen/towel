#!/usr/bin/env python3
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

"""Run public projects' own test suites before and after Towel refactors them.

For every project in the manifest: clone at its requested revision, build its
own environment, run its suite as a baseline, copy it, refactor the package out
of place with the requested typing mode, adopt the cleaned copy back over the
package (the documented workflow, which exercises import paths that survive
relocation), run the suite again, and compare. A project qualifies when both
runs have recognized, nonempty pytest or unittest outcomes that agree in exit
status and normalized summary. Matching pre-existing test failures are allowed;
failed-test ids are compared with each tree's own path written as ``{tree}``,
since pytest builds some ids from absolute paths.
Progress is printed as each phase completes; only PASS, NO_CHANGE, and the
explicitly matched BROKEN_KNOWN, REFUSED and RELAXED_ASSUMPTION verdicts
satisfy the gate. Setup
failures, incomplete test runs, crashes, refusals the manifest does not expect
and unknown verdicts make it fail. An isolated retest match requires matching
full-suite confirmations with the original test count before it can qualify.

Towel runs the way a user runs it: inside the project's own environment, after
``pip install "code-towel[format,types]"``. That environment holds the
project's test dependencies, the project itself installed editable from the
tree under test, the tools of Towel's two extras (mypy and pyright; Black, isort
and ruff), each left as the project's own requirements installed it or installed
at the version the project pins -- in its lock file, else as the revision of its
pre-commit hook, else in a requirements file -- unless that version fails the
extra's requirement. Otherwise a checker uses the first applicable version-bearing
typing context declared by the project, constrained by the candidate's extra.
Distinct typing contexts remain alternatives, and their provenance is recorded.
The candidate is one wheel, built from ``--towel-src`` or
named by ``--towel-wheel``, verified to be that source, and verified again in
every environment it is installed into. Towel still picks the formatter from
the project's configuration. Beside them go the requirements the project
declares for its own type check -- dependency groups and extras named for
typing, what its tox environments and nox sessions that run mypy or pyright
install, its pre-commit mypy and pyright hooks' additional dependencies, and
requirements files named for typing, explicit uv default groups containing a
checker, and literal workflow checker installs -- at its lock file's pins, adding to the
environment without changing anything in it. The type checkers therefore see
the declared dependencies that can be installed beside the selected tools; the
record identifies incompatible or alternative requirements. Towel's import model sees the
project installed from the tree it refactors, not an installed copy elsewhere.
The editable install follows the tree each test run exercises -- the clone for
the baseline, the refactored copy for Towel and the run after it, the original
package again whenever a retest runs the original -- so a test that imports the
project other than through ``PYTHONPATH`` tests the same code as the rest of its
run. Each report records the interpreter, the candidate, each checker and
formatter that was there, at what version and who chose it, and each typing
requirement the project declares, where it declares it, and what the installer
added for it or why it did not.

Every refactor extracts across modules, where the corpus finds the most bugs:
the harness passes ``--cross-module`` wherever the Towel under test has that
option, and leaves it out where it does not, since such a Towel extracts across
modules by default. A manifest entry may turn it off only by giving its reason,
and the report names each project that ran without it.

Types stay enabled unless the caller explicitly requests ``--no-types``. A
project whose own check, as Towel runs it, already reports errors is refactored
with types all the same: Towel compares each change's check with those errors
and rejects the change only for one it adds. For each such project the report
records how many errors there were, and how many files and proposals Towel
declined because an error there leaves a name the checker cannot type, and the
code the checker does not look at, which Towel does not change. Only a
project whose checker cannot run at all is declined by Towel, and the answer it
gives such a user is to rerun without types. The corpus does exactly that: it
holds the refusal to its promised wording -- the reason and the way forward --
and then reruns that project with ``--no-types`` so its behaviour is still
covered. The report says which projects that was, and their verdicts are
evidence about the untyped path only.

Refactors run in relaxed mode, Towel's default, unless ``--strict`` asks for
strict mode; the mode is passed explicitly both ways, so a project's
``[tool.towel]`` cannot choose it. Relaxed mode assumes things a few programs
do not satisfy (docs/RELAXED_AND_STRICT.md), so a relaxed run that changes a
test also refactors the same tree in strict mode and runs the suite on that,
for the review. A manifest ``relaxed_assumption`` entry records a review that
traced the change to one named assumption; with it, a change confined to the
tests it names, with the test count unchanged and the strict suite as before,
is RELAXED_ASSUMPTION: a project for strict mode, which satisfies the gate
(Eric's ruling of 2026-11-15). Without it, or when the strict suite also
changes, the project stays BROKEN.

A refactor that exits with an error is a crash, unless the manifest expects
that refusal: an ``expected_refusal`` entry gives the reviewed reason and the
problems the refusal lists, with this run's paths written as placeholders.
The refusal is then REFUSED, which satisfies the gate, but only while it
lists exactly those problems, exits as a reported error and prints no
traceback. A new refusal, one that lists another problem, and a real crash
all stay red.

Trust boundary: this script executes code it does not review. It clones
public repositories, runs each manifest entry's ``prepare`` command, installs
the projects' test dependencies, and runs their test suites, all with the
invoking user's privileges. That is remote code execution by design, so the
script refuses to run unless the caller opts in with ``--run-untrusted-code``
or ``TOWEL_ECOSYSTEM_RUN_UNTRUSTED=1``, and it belongs on a disposable
machine, a container, or an ephemeral CI runner, never on a workstation
holding credentials. The manifest pins every project to a reviewed commit,
and ``load_manifest`` refuses a ``rev`` that is not a full commit SHA;
``--print-pins`` lists the commits the last run tested so the pins can be
refreshed after review.

    python scripts/ecosystem_check.py --run-untrusted-code --work /tmp/towel-ecosystem --workers 1
"""

from __future__ import annotations

import argparse
import ast
import concurrent.futures
import configparser
import contextlib
import dataclasses
import email.message
import email.parser
import fcntl
import hashlib
import itertools
import json
import functools
import os
import platform
import tempfile
import signal
import threading
import re
import shlex
import shutil
import subprocess
import sys
import time
import tomllib
import traceback
import urllib.parse
import zipfile
from pathlib import Path, PurePosixPath
from typing import (
    Callable,
    ContextManager,
    Dict,
    FrozenSet,
    Iterator,
    List,
    Literal,
    Mapping,
    NewType,
    Optional,
    Sequence,
    Set,
    Tuple,
    Union,
)

REPO = Path(__file__).resolve().parents[1]
DEFAULT_TEST = ("{python}", "-m", "pytest", "-q")
SUMMARY_PATTERNS = (
    re.compile(r"^=+ .*(passed|failed|error|skipped|no tests ran).* =+$"),
    re.compile(r"^\d+ (passed|failed|error).*$"),
    re.compile(r"^(OK|FAILED)( \(.*\))?$"),
    re.compile(r"^Ran \d+ tests? in .*$"),
)
TypingMode = Literal["default", "no-types"]
LockFile = Literal["uv.lock", "poetry.lock", "pdm.lock"]
PreCommitConfig = Literal[".pre-commit-config.yaml"]
RequirementsFile = NewType("RequirementsFile", str)
"""A requirements file of the project's, by its path in the tree: ``requirements/lint.txt``."""
PinSource = Union[LockFile, PreCommitConfig, RequirementsFile]
"""A file of the project's that pins the version of one of Towel's tools."""
TypingContext = NewType("TypingContext", str)
"""A selected typing environment, prefixed by ``typing context: `` in provenance."""
ToolSource = Union[Literal["project", "towel[types]", "towel[format]"], PinSource, TypingContext]
LOCK_FILES: Tuple[LockFile, ...] = ("uv.lock", "poetry.lock", "pdm.lock")
"""The lock files whose pins describe a project's own environment, in the order they are read."""
PRE_COMMIT_CONFIG: PreCommitConfig = ".pre-commit-config.yaml"
TOWEL_PACKAGE = "towel"
"""The import package the candidate wheel provides."""
ENVIRONMENT_LAYOUT = 7
"""What a project environment holds; raised when that changes, so an older one is rebuilt."""
CROSS_MODULE_FLAG = "--cross-module"
"""The option that turns on extraction across modules, where the Towel under test has it."""
STRICT_FLAG = "--strict"
"""The option that selects strict mode, which Towel 2.0 added; relaxed mode is its default."""
TowelMode = Literal["relaxed", "strict"]
"""Which of Towel's modes the corpus refactors in. A Towel before 2.0 has only strict."""
RELAXED_ASSUMPTIONS: FrozenSet[str] = frozenset(
    {
        "object_lifetimes",
        "side_effect_free_reads",
        "stable_module_names",
        "lambda_qualname",
    }
)
"""The assumptions of relaxed mode a reviewed ``relaxed_assumption`` may name.

They are the three that docs/RELAXED_AND_STRICT.md lists (a program does not depend
on when objects are freed; reading, indexing, comparing and arithmetic have no side
effects; module names are not rebound while a helper runs) and the one it adds (a
lambda moved into a helper has another ``__qualname__``)."""
RELAXED_NOTICE = re.compile(r"^Note: relaxed mode assumes .*$", re.M)
"""The notice a relaxed run prints first when it sees code that may lean on what it assumes."""


SITE_PACKAGES = "{site-packages}"
"""How an expected refusal writes the site-packages of the project's environment."""
WORK = "{work}"
"""How an expected refusal writes the work directory."""
TREE = "{tree}"
"""How a failed-test id compared between trees writes the tree its suite ran in.

pytest builds some ids from absolute paths (gunicorn parametrizes a test with
each request file's path), so the same failure in the original and in the
refactored copy otherwise reads as two different ones."""


@dataclasses.dataclass(frozen=True)
class ExpectedRefusal:
    """A refusal reviewed as Towel's right answer for a project, and exactly what it lists.

    ``problems`` are the lines a refusal lists under its ``Error:`` line, with
    :data:`SITE_PACKAGES` and :data:`WORK` standing for this run's paths, so
    that one entry holds on any runner and interpreter. Only the problems are
    compared: the refusal's other lines count problems that would not stop the
    run, which change with the project's unrelated code.
    """

    reason: str
    problems: Tuple[str, ...]

    def __post_init__(self) -> None:
        if type(self.reason) is not str or not self.reason.strip():
            raise ValueError("expected_refusal needs a reason saying why the refusal is right")
        if (
            type(self.problems) is not tuple
            or not self.problems
            or any(type(problem) is not str or not problem.strip() for problem in self.problems)
            or len(set(self.problems)) != len(self.problems)
        ):
            raise ValueError("expected_refusal needs problems: distinct, nonempty lines")


@dataclasses.dataclass(frozen=True)
class RelaxedAssumption:
    """A project whose tests relaxed mode changes, traced in review to one of its assumptions.

    The project is then one for strict mode, not a Towel defect (Eric's ruling of
    2026-11-15), but only while the same run shows it: every test whose outcome
    differs is one ``tests`` names, the test count is unchanged, and the project's
    suite passes after a strict refactor of the same tree.
    """

    assumption: str
    """One of :data:`RELAXED_ASSUMPTIONS`."""
    reason: str
    """How the project's code leans on that assumption, with where."""
    tests: Tuple[str, ...]
    """Substrings of the failed-test ids relaxed mode may change, as ``known_failures``."""

    def __post_init__(self) -> None:
        if self.assumption not in RELAXED_ASSUMPTIONS:
            raise ValueError(
                f"relaxed_assumption names {self.assumption!r}, not one of "
                f"{', '.join(sorted(RELAXED_ASSUMPTIONS))}"
            )
        if type(self.reason) is not str or not self.reason.strip():
            raise ValueError("relaxed_assumption needs a reason tracing the change to it")
        if (
            type(self.tests) is not tuple
            or not self.tests
            or any(type(test) is not str or not test.strip() for test in self.tests)
            or len(set(self.tests)) != len(self.tests)
        ):
            raise ValueError("relaxed_assumption needs tests: distinct, nonempty test ids")


@dataclasses.dataclass(frozen=True)
class Project:
    name: str
    url: str
    rev: str
    package: str
    pythonpath: str = "."
    deps: Tuple[str, ...] = ()
    test: Tuple[str, ...] = tuple(DEFAULT_TEST)
    prepare: str = ""
    install: bool = True
    """Install the project editable from the tree under test, as its developers have it."""
    expect_broken: str = ""
    known_failures: Tuple[str, ...] = ()
    timeout: Optional[int] = None
    exclude: Tuple[str, ...] = ()
    failure_exit_codes: Tuple[int, ...] = (1,)
    cross_module: bool = True
    """Refactor with extraction across modules, which the corpus exists to exercise."""
    cross_module_reason: str = ""
    """Why this project turns ``cross_module`` off; required exactly when it does."""
    post_install: Tuple[str, ...] = ()
    """Literal argv run after installation and before baseline; {python} names that interpreter."""
    expected_refusal: Optional[ExpectedRefusal] = None
    """The refusal the refactor gives, reviewed as right; it is then REFUSED, not a crash."""
    relaxed_assumption: Optional[RelaxedAssumption] = None
    """The relaxed-mode assumption reviewed as the cause of a change; RELAXED_ASSUMPTION then."""

    def __post_init__(self) -> None:
        if type(self.post_install) is not tuple or any(
            type(part) is not str or not part for part in self.post_install
        ):
            raise ValueError(f"{self.name}: post_install must be an argv array of nonempty strings")
        if not self.failure_exit_codes or any(
            type(code) is not int or not 1 <= code <= 255 for code in self.failure_exit_codes
        ):
            raise ValueError("failure_exit_codes must contain positive process exit codes (1-255)")
        if type(self.cross_module) is not bool or type(self.cross_module_reason) is not str:
            raise ValueError(f"{self.name}: cross_module must be a boolean and its reason a string")
        # Every project runs with cross-module extraction, because that is where the
        # bugs are; one that does not is a recorded decision, not a silent default.
        if not self.cross_module and not self.cross_module_reason.strip():
            raise ValueError(
                f"{self.name}: cross_module = false needs a cross_module_reason saying why"
            )
        if self.cross_module and self.cross_module_reason:
            raise ValueError(
                f"{self.name}: cross_module_reason is given, but cross_module is not turned off"
            )


@dataclasses.dataclass(frozen=True)
class Phase:
    returncode: int
    seconds: float
    summary: str
    log: str
    timed_out: bool = False
    cwd: str = ""
    """The tree the phase ran in, written as :data:`TREE` in its failed-test ids."""


@dataclasses.dataclass(frozen=True)
class Preparation:
    command: Tuple[str, ...]
    phase: Phase


@dataclasses.dataclass(frozen=True)
class FullRetestEvidence:
    command: Tuple[str, ...]
    initial_before: Phase
    initial_after: Phase
    before: Phase
    after: Phase


@dataclasses.dataclass(frozen=True)
class RetestEvidence:
    command: Tuple[str, ...]
    """The narrowed command run in the original tree."""
    test_ids: Tuple[str, ...]
    """The ids as compared, with :data:`TREE` for the tree's path."""
    failure_exit_codes: Tuple[int, ...]
    before: Phase
    after: Phase
    full: Optional[FullRetestEvidence] = None
    after_command: Tuple[str, ...] = ()
    """The narrowed command run in the refactored tree: ``command`` with its path."""


@dataclasses.dataclass(frozen=True)
class Tool:
    """A checker or formatter of Towel's in a project's environment, and who chose it."""

    name: str
    version: str
    source: ToolSource
    """``project`` when the project's own requirements installed it; the file whose pin it
    was installed at (a lock file, ``.pre-commit-config.yaml``, or a requirements file by its
    path, as ``tool_pins`` chooses); or the candidate's extra that named it (``towel[types]``
    for mypy and pyright, ``towel[format]`` for Black, isort and ruff)."""
    overridden: str = ""
    """A version the project had chosen that fails its extra's requirement, as
    ``poetry.lock 22.12.0``; the extra's own was installed instead, as installing it does."""


@dataclasses.dataclass(frozen=True)
class TypingRequirement:
    """One requirement a project declares for its own type check, and what became of it."""

    declared: str
    """As the project wrote it."""
    source: str
    """Where: ``pyproject.toml [dependency-groups] typing``, ``tox.ini [testenv:mypy]``..."""
    installed_as: str = ""
    """What the installer was asked for, at the project's lock pin where it has one."""
    pinned_by: str = ""
    """The lock file whose pin that is."""
    skipped: str = ""
    """Why the installer was not asked for it, or why it refused."""


@dataclasses.dataclass(frozen=True)
class TypingDependencies:
    """The project's own typing dependencies, found where it declares them, and installed."""

    requirements: Tuple[TypingRequirement, ...] = ()
    added: Tuple[str, ...] = ()
    """``name==version`` of each distribution the installer reported adding."""
    removed: Tuple[str, ...] = ()
    """And of each it reported removing; nothing already there may change, so none should."""


@dataclasses.dataclass(frozen=True)
class Environment:
    """The environment Towel ran in for one project, as the report records it."""

    python: str
    towel: str
    checkers: Tuple[Tool, ...]
    formatters: Tuple[Tool, ...]
    installed_from: str = ""
    """The tree the project was installed from, editable, when Towel ran; empty if it was not."""
    typing: TypingDependencies = TypingDependencies()
    """What the project declares its own type check needs, and what of it was installed."""


@dataclasses.dataclass(frozen=True)
class CrossModule:
    """Whether a refactor extracted across modules, and on what authority."""

    requested: bool
    """What the manifest asked for: on, unless the entry gives a reason for off."""
    enabled: bool
    reason: str
    """The option passed, the default of a Towel without it, or the manifest's reason for off."""


@dataclasses.dataclass(frozen=True)
class PreExistingErrors:
    """The original check's reported errors and names it cannot type.

    Towel leaves them as they are and rejects a change only for an error they
    do not account for; the counts come from its report on standard error.
    """

    errors: int
    files: int
    names_any: int = 0
    """Untyped names found in imports or errors, including checks with no reported errors."""
    declined_files: int = 0
    """Files of the refactored code holding one, which Towel declined to change."""
    declined_proposals: int = 0
    """Proposals declined for touching such a file, from the run's closing count."""


@dataclasses.dataclass(frozen=True)
class UncheckedCode:
    """What a typed refactor said about code the type checker does not look at.

    Code the checker takes to be unreachable where it runs (another platform,
    another Python) is reported nowhere, so Towel changes none of it.
    """

    regions: int
    """Regions of the refactored code the checker does not look at, named before the run."""
    declined_proposals: int = 0
    """Proposals declined because they would change such code, from the run's closing count."""


@dataclasses.dataclass(frozen=True)
class StrictCheck:
    """The same tree refactored in strict mode and tested, after relaxed mode changed a test.

    ``verdict`` is ``PASS`` when the suite after the strict refactor has the
    baseline's outcome and failed tests, ``NO_CHANGE`` when strict mode changed
    nothing, and otherwise says what went wrong: ``REFACTOR_FAILED``,
    ``AFTER_ERROR`` or ``BROKEN``. No retest is attempted.
    """

    verdict: str
    refactor: Phase
    after: Optional[Phase] = None
    changed_files: int = 0
    detail: str = ""


@dataclasses.dataclass
class Result:
    name: str
    verdict: str
    commit: str = ""
    baseline: Optional[Phase] = None
    refactor: Optional[Phase] = None
    after: Optional[Phase] = None
    changed_files: int = 0
    diff_stat: str = ""
    detail: str = ""
    typing_mode: TypingMode = "default"
    fallback: str = ""
    """Why the typed attempt was declined, when the verdict came from a retry without types."""
    pre_existing: Optional[PreExistingErrors] = None
    """The original check's errors or untyped-name warnings, absent when neither was reported."""
    unchecked: Optional[UncheckedCode] = None
    """Code the checker does not look at, when the typed refactor found any."""
    environment: Optional[Environment] = None
    """What Towel ran with; absent only when the environment could not be built."""
    cross_module: Optional[CrossModule] = None
    """Whether the refactor extracted across modules; absent when no refactor ran."""
    post_install: Optional[Preparation] = None
    towel_mode: TowelMode = "relaxed"
    """The mode every refactor of this project ran in."""
    relaxed_notice: str = ""
    """The notice the relaxed refactor printed about code that may lean on its assumptions."""
    strict_check: Optional[StrictCheck] = None
    """A strict refactor and suite, run when relaxed mode changed a test's outcome."""


_COMMIT_SHA = re.compile(r"[0-9a-f]{40}")


def pinned_commit(name: str, rev: object) -> str:
    """``rev`` when it names one commit for good: a full, lowercase 40-character SHA.

    A branch, a tag or ``HEAD`` moves, so a row that names one tests whatever
    upstream holds on the day it runs, and a reused clone tests whatever it held
    when it was made. Neither result can be reproduced, and both execute code
    nobody reviewed. An abbreviated SHA can grow ambiguous as the repository does.
    """
    if not isinstance(rev, str) or not _COMMIT_SHA.fullmatch(rev):
        raise ValueError(
            f"{name}: rev must be a full 40-character commit SHA, not {rev!r}; "
            "a branch, tag or HEAD moves, so the row could not be reproduced"
        )
    return rev


def load_manifest(path: Path, only: Sequence[str]) -> List[Project]:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    projects = []
    for entry in data["project"]:
        post_install = entry.get("post_install", [])
        if type(post_install) is not list:
            raise ValueError(f"{entry['name']}: post_install must be an argv array")
        project = Project(
            name=entry["name"],
            url=entry["url"],
            rev=pinned_commit(entry["name"], entry.get("rev")),
            package=entry["package"],
            pythonpath=entry.get("pythonpath", "."),
            deps=tuple(entry.get("deps", ())),
            test=tuple(entry.get("test", DEFAULT_TEST)),
            prepare=entry.get("prepare", ""),
            post_install=tuple(post_install),
            install=bool(entry.get("install", True)),
            expect_broken=entry.get("expect_broken", ""),
            known_failures=tuple(entry.get("known_failures", [])),
            timeout=entry.get("timeout"),
            exclude=tuple(entry.get("exclude", [])),
            failure_exit_codes=tuple(entry.get("failure_exit_codes", (1,))),
            cross_module=entry.get("cross_module", True),
            cross_module_reason=entry.get("cross_module_reason", ""),
            expected_refusal=_expected_refusal(entry["name"], entry.get("expected_refusal")),
            relaxed_assumption=_relaxed_assumption(entry["name"], entry.get("relaxed_assumption")),
        )
        if not only or project.name in only:
            projects.append(project)
    return projects


def _expected_refusal(name: str, entry: object) -> Optional[ExpectedRefusal]:
    """The manifest's ``expected_refusal`` table for project ``name``, checked; ``None`` if absent."""
    if entry is None:
        return None
    if not isinstance(entry, dict) or set(entry) != {"reason", "problems"}:
        raise ValueError(f"{name}: expected_refusal must be a table of exactly reason and problems")
    problems = entry["problems"]
    if type(problems) is not list:
        raise ValueError(f"{name}: expected_refusal problems must be a list of lines")
    try:
        return ExpectedRefusal(entry["reason"], tuple(problems))
    except ValueError as error:
        raise ValueError(f"{name}: {error}") from error


def _relaxed_assumption(name: str, entry: object) -> Optional[RelaxedAssumption]:
    """The manifest's ``relaxed_assumption`` table for project ``name``, checked; ``None`` if absent."""
    if entry is None:
        return None
    if not isinstance(entry, dict) or set(entry) != {"assumption", "reason", "tests"}:
        raise ValueError(
            f"{name}: relaxed_assumption must be a table of exactly assumption, reason and tests"
        )
    tests = entry["tests"]
    if type(tests) is not list:
        raise ValueError(f"{name}: relaxed_assumption tests must be a list of test ids")
    try:
        return RelaxedAssumption(entry["assumption"], entry["reason"], tuple(tests))
    except ValueError as error:
        raise ValueError(f"{name}: {error}") from error


_PHASE_GROUPS: Set[int] = set()
"""Process groups of the phases this worker is running, for the watchdog to end."""
_PHASE_GROUPS_LOCK = threading.Lock()


def _end_group(pgid: int) -> None:
    """Terminate every process in ``pgid``, then make sure of it."""
    for signal_number in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(pgid, signal_number)
        except (ProcessLookupError, PermissionError):
            return
        if signal_number is signal.SIGTERM:
            time.sleep(0.2)


def run(
    command: Sequence[str],
    cwd: Path,
    env: Dict[str, str],
    timeout: int,
    log: Path,
    *,
    header: str = "",
) -> Phase:
    """Run one phase, streaming its output to ``log`` so progress is visible while it runs.

    The phase leads its own process group, and the group is ended when the
    phase is. Killing the immediate process alone left its descendants running:
    a test suite's own workers, a server it started, a build it spawned. They
    survived a timeout and went on consuming the machine and writing into the
    scratch tree while later phases of the same project read it. The worker's
    watchdog ends these groups too, so a killed harness still takes them with
    it (see ``_isolate_worker``).
    """
    start = time.monotonic()
    timed_out = False
    with log.open("w", encoding="utf-8") as handle:
        handle.write(header)
        handle.flush()
        process = subprocess.Popen(
            list(command),
            cwd=cwd,
            env=env,
            stdout=handle,
            stderr=subprocess.STDOUT,
            text=True,
            start_new_session=True,
        )
        with _PHASE_GROUPS_LOCK:
            _PHASE_GROUPS.add(process.pid)
        try:
            returncode = process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            handle.write("\nTIMEOUT\n")
            returncode = -9
        finally:
            # On a timeout this is the kill; otherwise it reaps whatever the
            # phase left behind, which is equally not allowed to outlive it.
            _end_group(process.pid)
            process.wait()
            with _PHASE_GROUPS_LOCK:
                _PHASE_GROUPS.discard(process.pid)
    output = log.read_text(encoding="utf-8", errors="replace")
    return Phase(
        returncode, time.monotonic() - start, summarize(output), str(log), timed_out, str(cwd)
    )


ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
PYTEST_TALLY = re.compile(
    r"(\d+) (passed|failed|errors?|skipped|xfailed|xpassed|deselected|warnings?|"
    r"subtests passed|subtests failed)"
)
UNITTEST_COUNT = re.compile(r"^Ran (\d+) tests? in .+$")
UNITTEST_RESULT = re.compile(r"^(OK|FAILED)( \(.*\))?$")


@dataclasses.dataclass(frozen=True)
class TestOutcome:
    """A recognized completed suite and the exit status its result requires."""

    summary: str
    returncode: int
    collected: int


def _plain_lines(output: str) -> List[str]:
    plain = ANSI.sub("", output.replace("\r", "\n"))
    return [line.strip() for line in plain.splitlines() if line.strip()]


def _normalize_summary(line: str) -> str:
    without_time = re.sub(r" in [\d.]+s(?: \(\d+:\d+:\d+\))?", "", line).strip("= ")
    # Moving a warning changes pytest's grouping but not the test outcome.
    return re.sub(r",? \d+ warnings?\b", "", without_time).strip(", ")


def _pytest_outcome(lines: Sequence[str]) -> Optional[TestOutcome]:
    """The final pytest tally, including all-skipped or expected-failure suites."""
    for line in reversed(lines):
        summary = _normalize_summary(line)
        counts: Dict[str, int] = {}
        for item in summary.split(", "):
            match = PYTEST_TALLY.fullmatch(item)
            if match is None:
                break
            counts[match[2]] = counts.get(match[2], 0) + int(match[1])
        else:
            tests = sum(
                count
                for label, count in counts.items()
                if label in {"passed", "failed", "error", "errors", "skipped", "xfailed", "xpassed"}
            )
            if tests:
                failed = any(
                    counts.get(label, 0)
                    for label in ("failed", "error", "errors", "subtests failed")
                )
                return TestOutcome(summary, int(failed), tests)
    return None


def _unittest_outcome(lines: Sequence[str]) -> Optional[TestOutcome]:
    """Require positive counts and closing records for every chained unittest run."""
    pending: Optional[int] = None
    completed: List[str] = []
    failed = False
    collected = 0
    for line in lines:
        count = UNITTEST_COUNT.fullmatch(line)
        if count is not None:
            if pending is not None or int(count[1]) == 0:
                return None
            pending = int(count[1])
        elif UNITTEST_RESULT.fullmatch(line):
            if pending is None:
                return None
            completed.append(f"Ran {pending} tests; {line}")
            collected += pending
            failed = failed or line.startswith("FAILED")
            pending = None
    if completed and pending is None:
        return TestOutcome(" | ".join(completed), int(failed), collected)
    return None


def _test_outcome(output: str) -> Optional[TestOutcome]:
    """Recognize a completed suite with an unambiguous runner protocol.

    A suite can print another runner's output. Buffered stdout and stderr can
    even reverse their completion order, so mixed protocols cannot establish
    the outer suite's completion. An unfinished unittest count or result also
    prevents a nested pytest tally from certifying a completed command.
    """
    lines = _plain_lines(output)
    pytest_outcome = _pytest_outcome(lines)
    unittest_context = any(
        UNITTEST_COUNT.fullmatch(line) or UNITTEST_RESULT.fullmatch(line) for line in lines
    )
    if unittest_context:
        return _unittest_outcome(lines) if pytest_outcome is None else None
    return pytest_outcome


def _completed_test_run(
    phase: Phase, failure_exit_codes: Tuple[int, ...] = (1,)
) -> Optional[TestOutcome]:
    """An outcome only if the log and process status both describe a completed suite."""
    try:
        output = Path(phase.log).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    outcome = _test_outcome(output)
    if outcome is None:
        return None
    if outcome.returncode == 0 and phase.returncode != 0:
        return None
    if outcome.returncode != 0 and (
        phase.returncode <= 0 or phase.returncode not in failure_exit_codes
    ):
        return None
    # Equal red tallies are not evidence of equal failures without identities.
    if outcome.returncode != 0 and not _failed_test_ids(output):
        return None
    # Keep the runner's actual status so a changed failure convention cannot
    # be mistaken for an identical before/after result.
    return dataclasses.replace(outcome, returncode=phase.returncode)


def summarize(output: str) -> str:
    """The suite's final tally, without color codes or elapsed time."""
    outcome = _test_outcome(output)
    if outcome is not None:
        return outcome.summary
    lines = _plain_lines(output)
    for line in reversed(lines):
        if any(pattern.match(line) for pattern in SUMMARY_PATTERNS):
            return _normalize_summary(line)
    return lines[-1] if lines else ""


@functools.lru_cache(maxsize=None)
def _scratch_home() -> str:
    """A HOME for the subjects' processes, so none reads or writes the caller's."""
    return tempfile.mkdtemp(prefix="towel-ecosystem-home-")


def base_env(pythonpath: str, python_bin: Path) -> Dict[str, str]:
    env = {
        "PATH": f"{python_bin}:{os.environ.get('PATH', '')}",
        "HOME": _scratch_home(),
        "PYTHONPATH": pythonpath,
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONHASHSEED": "0",
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
    }
    return env


def clone(project: Project, source: Path, log_dir: Path) -> str:
    if not source.exists():
        subprocess.run(
            ["git", "clone", "-q", "--filter=blob:none", project.url, str(source)],
            check=True,
            capture_output=True,
        )
    subprocess.run(
        ["git", "-C", str(source), "checkout", "-q", project.rev],
        check=True,
        capture_output=True,
    )
    if project.prepare:
        # The command is split into an argument vector and run without a shell.
        # The manifest's only ``prepare`` is ``git submodule update --init
        # --quiet``; no entry needs pipes, globs, or variable expansion, and
        # going through a shell would let a manifest edit smuggle in more than
        # one command. A future entry that needs shell features should be
        # rewritten as a small script the manifest names instead.
        subprocess.run(shlex.split(project.prepare), cwd=source, check=True, capture_output=True)
    return subprocess.run(
        ["git", "-C", str(source), "rev-parse", "HEAD"], check=True, capture_output=True, text=True
    ).stdout.strip()


class EnvironmentFailure(Exception):
    """A project environment that is not what the harness built it to hold."""


@dataclasses.dataclass(frozen=True)
class Candidate:
    """The Towel under test: one wheel, installed into every project's own environment."""

    wheel: Path
    distribution: str
    version: str
    sha256: str
    types_requirements: Tuple[str, ...]
    """What the wheel's ``types`` extra installs (mypy and pyright), as the wheel declares it."""
    format_requirements: Tuple[str, ...]
    """What its ``format`` extra installs (Black, isort and ruff)."""
    files: Tuple[Tuple[str, str], ...]
    """Each file of the ``towel`` package in the wheel, relative to the package, and its SHA-256."""


_EXTRA = re.compile(r"""^\s*extra\s*==\s*["']([\w.-]+)["']\s*$""")
_REQUIREMENT_NAME = re.compile(r"^\s*([A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?)")


def _canonical(name: str) -> str:
    """A distribution name as installers compare them (PEP 503)."""
    return re.sub(r"[-_.]+", "-", name).lower()


def requirement_name(requirement: str) -> str:
    """The distribution a requirement names, canonically: ``mypy`` for ``mypy>=1.0.0``."""
    match = _REQUIREMENT_NAME.match(requirement)
    if match is None:
        raise ValueError(f"not a requirement: {requirement!r}")
    return _canonical(match[1])


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _header(metadata: email.message.Message, name: str) -> str:
    value = metadata.get(name)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"package metadata has no {name}")
    return value.strip()


def load_candidate(path: Path) -> Candidate:
    """The candidate in the wheel ``path``, or in the only wheel in the directory ``path``."""
    wheels = sorted(path.glob("*.whl")) if path.is_dir() else [path]
    if len(wheels) != 1:
        raise ValueError(f"{path} holds {len(wheels)} wheels; name the candidate itself")
    wheel = wheels[0].resolve(strict=True)
    prefix = f"{TOWEL_PACKAGE}/"
    with zipfile.ZipFile(wheel) as archive:
        members = archive.namelist()
        records = [name for name in members if re.fullmatch(r"[^/]+\.dist-info/METADATA", name)]
        if len(records) != 1:
            raise ValueError(f"{wheel.name} holds {len(records)} METADATA files, not one")
        metadata = email.parser.Parser().parsestr(archive.read(records[0]).decode("utf-8"))
        files = tuple(
            sorted(
                (name[len(prefix) :], _digest(archive.read(name)))
                for name in members
                if name.startswith(prefix) and not name.endswith("/")
            )
        )
    extras: Dict[str, List[str]] = {}
    for value in metadata.get_all("Requires-Dist", []):
        requirement, _, marker = str(value).partition(";")
        named = _EXTRA.match(marker)
        if named is not None:
            extras.setdefault(named[1], []).append(requirement.strip())
    if not files:
        raise ValueError(f"{wheel.name} holds no {TOWEL_PACKAGE} package")
    # The corpus installs what `pip install "code-towel[format,types]"` does, so a
    # wheel that no longer says what that is cannot be run the way a user runs it.
    for extra, tools in (("types", "checkers"), ("format", "formatters")):
        if not extras.get(extra):
            raise ValueError(
                f"{wheel.name} declares no {extra} extra, so nothing names its {tools}"
            )
    return Candidate(
        wheel,
        _header(metadata, "Name"),
        _header(metadata, "Version"),
        _digest(wheel.read_bytes()),
        tuple(extras["types"]),
        tuple(extras["format"]),
        files,
    )


def candidate_differences(candidate: Candidate, towel_src: Path) -> List[str]:
    """How the candidate's Python files differ from those under ``towel_src``; empty if none do.

    The report names the commit of ``--towel-src`` as the Towel that ran, so the wheel has to
    be that source: one built from another checkout, from a stale ``build`` directory, or
    before a later edit is evidence about code that no commit describes.
    """
    package = towel_src / TOWEL_PACKAGE
    source = {
        path.relative_to(package).as_posix(): _digest(path.read_bytes())
        for path in package.rglob("*.py")
        if path.is_file()
    }
    wheel = {path: digest for path, digest in candidate.files if path.endswith(".py")}
    only_source = sorted(source.keys() - wheel.keys())
    only_wheel = sorted(wheel.keys() - source.keys())
    changed = sorted(path for path in source.keys() & wheel.keys() if source[path] != wheel[path])
    return [
        *(f"{TOWEL_PACKAGE}/{path} is in the source but not in the wheel" for path in only_source),
        *(f"{TOWEL_PACKAGE}/{path} is in the wheel but not in the source" for path in only_wheel),
        *(f"{TOWEL_PACKAGE}/{path} differs" for path in changed),
    ]


def build_candidate(towel_src: Path, out: Path, log: Path) -> Path:
    """Build the candidate wheel from the checkout that holds ``towel_src``, into ``out``."""
    root = towel_src.resolve().parent
    if not (root / "pyproject.toml").is_file():
        raise ValueError(f"{root} has no pyproject.toml to build a candidate from")
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    command = ["uv", "build", "--wheel", "--out-dir", str(out), str(root)]
    completed = subprocess.run(command, capture_output=True, text=True, check=False)
    log.write_text(f"$ {shlex.join(command)}\n{completed.stdout}{completed.stderr}", "utf-8")
    if completed.returncode != 0:
        raise ValueError(
            f"building a candidate from {root} failed (exit {completed.returncode}, see {log})"
        )
    return out


def _uv(command: Sequence[str], log: Path) -> str:
    """Run one ``uv`` command, keeping what it said in ``log``, and fail loudly."""
    completed = subprocess.run(list(command), capture_output=True, text=True, check=False)
    with log.open("a", encoding="utf-8") as handle:
        handle.write(f"$ {shlex.join(command)}\n{completed.stdout}{completed.stderr}\n")
    completed.check_returncode()
    return completed.stdout + completed.stderr


def _install(python: Path, log: Path, *arguments: str) -> str:
    return _uv(["uv", "pip", "install", "-p", str(python), *arguments], log)


def _site_packages(python: Path) -> Path:
    found = sorted((python.parent.parent / "lib").glob("python*/site-packages"))
    if len(found) != 1:
        raise EnvironmentFailure(f"{python.parent.parent} has {len(found)} site-packages, not one")
    return found[0]


def editable_installs(python: Path) -> Dict[str, Path]:
    """Each distribution installed editable in ``python``'s environment, and its tree.

    An editable install records its tree in ``direct_url.json`` whatever its build
    backend does to make it importable -- a ``.pth`` path, a finder, a redirect.
    """
    installs: Dict[str, Path] = {}
    for record in sorted(_site_packages(python).glob("*.dist-info/direct_url.json")):
        data = json.loads(record.read_text(encoding="utf-8"))
        url = urllib.parse.urlparse(str(data.get("url", "")))
        editable = isinstance(data.get("dir_info"), dict) and data["dir_info"].get("editable")
        if url.scheme == "file" and editable:
            metadata = email.parser.Parser().parsestr(
                (record.parent / "METADATA").read_text(encoding="utf-8"), headersonly=True
            )
            installs[_canonical(_header(metadata, "Name"))] = Path(urllib.parse.unquote(url.path))
    return installs


def _install_editable(python: Path, tree: Path, log: Path, *, dependencies: bool) -> str:
    """Install the project editable from ``tree``; the distribution it was installed as."""
    _install(python, log, *([] if dependencies else ["--no-deps"]), "-e", str(tree))
    names = [
        name
        for name, location in editable_installs(python).items()
        if location.resolve() == tree.resolve()
    ]
    if len(names) != 1:
        raise EnvironmentFailure(
            f"installing {tree} left {len(names)} distributions installed from it"
        )
    return names[0]


_ENVIRONMENT_PROBE = """\
import hashlib, importlib.metadata, importlib.util, json, os, sys

package, *names = sys.argv[1:]
versions = {}
for name in names:
    try:
        versions[name] = importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        versions[name] = None
spec = importlib.util.find_spec(package)
files = {}
for root in (spec.submodule_search_locations or []) if spec is not None else []:
    for directory, subdirectories, found in os.walk(root):
        subdirectories[:] = [name for name in subdirectories if name != "__pycache__"]
        for file in found:
            path = os.path.join(directory, file)
            with open(path, "rb") as handle:
                digest = hashlib.sha256(handle.read()).hexdigest()
            files[os.path.relpath(path, root).replace(os.sep, "/")] = digest
print(json.dumps({"python": sys.version.split()[0], "versions": versions, "files": files}))
"""
"""Run by an environment's own interpreter: what it would import, without importing any of it."""


@dataclasses.dataclass(frozen=True)
class EnvironmentProbe:
    """What one environment's interpreter sees."""

    python: str
    versions: Mapping[str, Optional[str]]
    """The installed version of each distribution asked about, or ``None``."""
    files: Tuple[Tuple[str, str], ...]
    """Each file of the ``towel`` package it would import, with its SHA-256."""


def probe_environment(python: Path, names: Sequence[str]) -> EnvironmentProbe:
    """Ask ``python`` what it sees, isolated as Towel isolates the checkers it starts."""
    completed = subprocess.run(
        [str(python), "-I", "-c", _ENVIRONMENT_PROBE, TOWEL_PACKAGE, *names],
        capture_output=True,
        text=True,
        check=True,
        timeout=120,
        cwd=python.parent,
    )
    data = json.loads(completed.stdout)
    return EnvironmentProbe(
        str(data["python"]),
        {
            str(name): None if value is None else str(value)
            for name, value in data["versions"].items()
        },
        tuple(sorted((str(path), str(digest)) for path, digest in data["files"].items())),
    )


def _verified(python: Path, candidate: Candidate, names: Sequence[str]) -> EnvironmentProbe:
    """What ``python`` sees, once it is confirmed that the Towel it runs is the candidate."""
    distribution = _canonical(candidate.distribution)
    probe = probe_environment(python, [distribution, *names])
    installed = probe.versions.get(distribution)
    if installed != candidate.version or probe.files != candidate.files:
        differing = len(set(probe.files) ^ set(candidate.files))
        raise EnvironmentFailure(
            f"the Towel that {python} runs is not the candidate {candidate.wheel.name}: "
            f"{candidate.distribution} is {installed or 'not installed'}, "
            f"and {differing} of its files differ from the wheel's"
        )
    return probe


@dataclasses.dataclass(frozen=True)
class LockedVersion:
    """One version of a package that a project's lock file pins."""

    version: str
    markers: Tuple[str, ...] = ()
    """The environments it is locked for (uv's resolution markers); empty for every one."""


def lock_pins(
    tree: Path, names: Sequence[str]
) -> Tuple[Optional[LockFile], Dict[str, Tuple[LockedVersion, ...]]]:
    """The first lock file at the root of ``tree`` pinning any of ``names``, and its pins.

    A lock file is the project's own environment written down: what its developers get
    from ``uv sync`` or ``poetry install``, and what its own type check runs with.
    """
    wanted = {_canonical(name) for name in names}
    for lock in LOCK_FILES:
        path = tree / lock
        if not path.is_file():
            continue
        try:
            packages = tomllib.loads(path.read_text(encoding="utf-8")).get("package", [])
        except (OSError, UnicodeError, tomllib.TOMLDecodeError) as error:
            raise EnvironmentFailure(f"cannot read the pins in {path}: {error}") from error
        pins: Dict[str, List[LockedVersion]] = {}
        for package in packages if isinstance(packages, list) else []:
            if not isinstance(package, dict) or not isinstance(package.get("version"), str):
                continue
            name = _canonical(str(package.get("name", "")))
            if name in wanted:
                markers = package.get("resolution-markers") or []
                pins.setdefault(name, []).append(
                    LockedVersion(package["version"], tuple(str(marker) for marker in markers))
                )
        if pins:
            return lock, {name: tuple(versions) for name, versions in pins.items()}
    return None, {}


_PACKAGING_PROBE = """\
import json, sys
from packaging.markers import Marker
from packaging.requirements import Requirement

question = json.loads(sys.argv[1])
applies = [
    not markers or any(Marker(marker).evaluate() for marker in markers)
    for markers in question["markers"]
]
satisfies = [
    Requirement(requirement).specifier.contains(version, prereleases=True)
    for requirement, version in question["requirements"]
]
parsed = []
for text in question["parse"]:
    try:
        requirement = Requirement(text)
    except Exception:
        parsed.append(None)
        continue
    marker = requirement.marker
    parsed.append({
        "name": requirement.name,
        "extras": sorted(requirement.extras),
        "specifier": str(requirement.specifier),
        "marker": "" if marker is None else str(marker),
        "url": requirement.url or "",
        "applies": marker is None or marker.evaluate({"extra": ""}),
    })
print(json.dumps({"applies": applies, "satisfies": satisfies, "parsed": parsed}))
"""
"""Asked of an environment's own ``packaging``, which pytest brings: which marker sets
describe its interpreter, which versions satisfy which requirements, and what each
requirement a project declares says."""


@dataclasses.dataclass(frozen=True)
class ParsedRequirement:
    """A PEP 508 requirement as an environment's ``packaging`` reads it."""

    name: str
    extras: Tuple[str, ...]
    specifier: str
    marker: str
    url: str
    applies: bool
    """Whether its marker holds for the environment's interpreter."""

    def pinned(self, version: str) -> str:
        """This requirement at exactly ``version``, extras and marker kept."""
        extras = f"[{','.join(self.extras)}]" if self.extras else ""
        marker = f"; {self.marker}" if self.marker else ""
        return f"{self.name}{extras}=={version}{marker}"


@dataclasses.dataclass(frozen=True)
class PackagingAnswer:
    applies: Tuple[bool, ...]
    satisfies: Tuple[bool, ...]
    parsed: Tuple[Optional[ParsedRequirement], ...]


def _ask_packaging(
    python: Path,
    markers: Sequence[Sequence[str]] = (),
    requirements: Sequence[Tuple[str, str]] = (),
    parse: Sequence[str] = (),
) -> PackagingAnswer:
    question = {
        "markers": [list(marker_set) for marker_set in markers],
        "requirements": [list(pair) for pair in requirements],
        "parse": list(parse),
    }
    completed = subprocess.run(
        [str(python), "-I", "-c", _PACKAGING_PROBE, json.dumps(question)],
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
        cwd=python.parent,
    )
    answer = json.loads(completed.stdout)
    return PackagingAnswer(
        tuple(bool(item) for item in answer["applies"]),
        tuple(bool(item) for item in answer["satisfies"]),
        tuple(
            (
                None
                if item is None
                else ParsedRequirement(
                    _canonical(str(item["name"])),
                    tuple(str(extra) for extra in item["extras"]),
                    str(item["specifier"]),
                    str(item["marker"]),
                    str(item["url"]),
                    bool(item["applies"]),
                )
            )
            for item in answer["parsed"]
        ),
    )


def applicable_version(
    python: Path, lock: str, name: str, versions: Sequence[LockedVersion]
) -> Optional[str]:
    """The one locked version of ``name`` meant for ``python``, or ``None`` if none is."""
    if len(versions) == 1 and not versions[0].markers:
        return versions[0].version
    applies = _ask_packaging(python, markers=[version.markers for version in versions]).applies
    matches = [version.version for version, match in zip(versions, applies) if match]
    if len(matches) > 1:
        raise EnvironmentFailure(f"{lock} locks {name} at {', '.join(matches)} for {python}")
    return matches[0] if matches else None


PRE_COMMIT_TOOL_REPOSITORIES: Mapping[str, str] = {
    "pre-commit/mirrors-mypy": "mypy",
    "robertcraigie/pyright-python": "pyright",
    "psf/black": "black",
    "psf/black-pre-commit-mirror": "black",
    "pycqa/isort": "isort",
    "astral-sh/ruff-pre-commit": "ruff",
    "charliermarsh/ruff-pre-commit": "ruff",
}
"""The hook repositories that run one of Towel's tools at the version their revision names,
by the ``owner/name`` their URL ends with, compared without case."""

_VERSION_TAG = re.compile(r"v?(\d+(?:\.\d+)+(?:(?:a|b|rc)\d+)?(?:\.post\d+)?)")
"""A tag that is a version, ``v1.17.1`` or ``23.11.0``, and the version it names."""


def _repository_key(url: str) -> str:
    """The ``owner/name`` a repository URL ends with, in lower case."""
    parts = re.split(r"[/:]", url.strip().lower().removesuffix("/").removesuffix(".git"))
    return "/".join(parts[-2:])


def pre_commit_versions(text: str) -> List[Tuple[str, str]]:
    """Each repository of a pre-commit configuration pinned at a version, and that version.

    A revision is a tag (``rev: v1.17.1``) or a commit, which ``pre-commit autoupdate
    --freeze`` writes with the tag it stands for in a comment,
    ``rev: 7ff8d35...  # frozen: v1.17.1``, read as that tag. A revision that is
    neither -- a bare commit, a branch -- pins no version, and its repository is left
    out. The configuration is read in the part of YAML ``pre_commit_dependencies``
    reads: a repository is an item of a block sequence whose ``repo`` and ``rev`` keys
    stand in one column, in either order, and whatever is indented further belongs to
    its hooks.
    """
    found: List[Tuple[str, str]] = []
    column = -1
    item: Dict[str, str] = {}

    def finish() -> None:
        if item.get("repo") and item.get("rev"):
            found.append((item["repo"], item["rev"]))
        item.clear()

    for raw in text.splitlines():
        line = _without_comment(raw)
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip())
        stripped = line.strip()
        dashed = re.match(r"^(-\s+)([\w-]+):\s*(.*)$", stripped)
        if dashed is not None and dashed[2] in ("repo", "rev"):
            finish()
            column = indent + len(dashed[1])
            key, value = dashed[2], dashed[3]
        elif indent == column and not stripped.startswith("-"):
            key, _, value = (part.strip() for part in stripped.partition(":"))
        else:
            if indent < column:
                finish()
                column = -1
            continue
        value = _yaml_scalar(value)
        if key == "rev":
            tag = _VERSION_TAG.fullmatch(value)
            frozen = re.fullmatch(r"#\s*frozen:\s*(\S+)", raw[len(line) :].strip())
            if tag is None and frozen is not None:
                tag = _VERSION_TAG.fullmatch(frozen[1])
            value = tag[1] if tag is not None else ""
        item[key] = value
    finish()
    return found


def pre_commit_pins(tree: Path, names: Sequence[str]) -> Dict[str, str]:
    """The version ``.pre-commit-config.yaml`` runs each of ``names`` at, where it runs one.

    A repository of ``PRE_COMMIT_TOOL_REPOSITORIES`` runs its tool at the version
    its revision names; the first such repository of a tool decides.
    """
    try:
        text = (tree / PRE_COMMIT_CONFIG).read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return {}
    wanted = {_canonical(name) for name in names}
    pins: Dict[str, str] = {}
    for repository, version in pre_commit_versions(text):
        tool = PRE_COMMIT_TOOL_REPOSITORIES.get(_repository_key(repository))
        if tool is not None and tool in wanted:
            pins.setdefault(tool, version)
    return pins


def requirement_pins(
    python: Path, tree: Path, names: Sequence[str]
) -> Dict[str, Tuple[RequirementsFile, str]]:
    """The version a requirements file pins each of ``names`` at for ``python``, and the file.

    Only an exact pin (``mypy==1.17.1``) chooses a version, and only where its marker
    holds for the interpreter. Files named for typing are read first and then the
    project's others (see ``_requirements_files``), each group in path order, and a
    tool's first pin decides. A file is read with every ``-r`` it includes, so a pin
    that only an included file holds is recorded under the file that includes it.
    """
    wanted = {_canonical(name) for name in names}
    files = sorted(
        _requirements_files(tree),
        key=lambda path: not _named_for_typing(path.relative_to(tree).with_suffix("").as_posix()),
    )
    lines = [
        (path, requirement)
        for path in files
        for requirement in _requirements_file(path, tree, frozenset())
        if (named := _REQUIREMENT_NAME.match(requirement)) is not None
        and _canonical(named[1]) in wanted
    ]
    if not lines:
        return {}
    parsed = _ask_packaging(python, parse=[requirement for _, requirement in lines]).parsed
    pins: Dict[str, Tuple[RequirementsFile, str]] = {}
    for (path, _), requirement in zip(lines, parsed):
        if requirement is None or not requirement.applies or requirement.url:
            continue
        exact = re.fullmatch(r"===?([^\s,*]+)", requirement.specifier)
        if exact is not None and requirement.name in wanted:
            source = RequirementsFile(path.relative_to(tree).as_posix())
            pins.setdefault(requirement.name, (source, exact[1]))
    return pins


def tool_pins(python: Path, tree: Path, names: Sequence[str]) -> Dict[str, Tuple[PinSource, str]]:
    """The version the project pins each of ``names`` at for ``python``, and the file that does.

    The first of these to pin a tool decides: the lock file (see ``lock_pins``), which
    is the project's environment written down; then the revision of the tool's
    pre-commit hook (see ``pre_commit_pins``), the version the project's own checks
    run it at; then an exact pin in a requirements file (see ``requirement_pins``).
    A tool none of them pins is left out, for a typing context or the candidate's
    extra to supply (see ``_install_tools``).
    """
    pins: Dict[str, Tuple[PinSource, str]] = {}
    lock, locked = lock_pins(tree, names)
    for name in names:
        if lock is not None and name in locked:
            version = applicable_version(python, lock, name, locked[name])
            if version is not None:
                pins[name] = (lock, version)
    for name, version in pre_commit_pins(tree, [n for n in names if n not in pins]).items():
        pins[name] = (PRE_COMMIT_CONFIG, version)
    for name, pin in requirement_pins(python, tree, [n for n in names if n not in pins]).items():
        pins[name] = pin
    return pins


@dataclasses.dataclass(frozen=True)
class Choice:
    """Who chose one tool's version, and a choice of the project's that was overruled."""

    source: ToolSource
    overridden: str = ""
    requirements: Tuple[str, ...] = ()
    """The selected context and candidate extra, which the installed version must satisfy."""
    version: str = ""
    """The verified version, retained so reuse cannot silently change tool selection."""


def _typing_tool_choices(python: Path, tree: Path, names: Sequence[str]) -> Dict[str, Choice]:
    """The first applicable version-bearing typing context for each otherwise unselected tool.

    Contexts follow ``typing_declarations`` order. Requirements reached through a
    context's groups, extras and includes belong to it; independent environments
    are alternatives, not constraints on each other.
    """
    declarations = [
        declaration
        for declaration in typing_declarations(tree, None)
        if (match := _REQUIREMENT_NAME.match(declaration.requirement)) is not None
        and _canonical(match[1]) in names
    ]
    if not declarations:
        return {}
    parsed = _parsed_declarations(python, declarations)
    contexts: Dict[str, str] = {}
    for declaration, requirement in zip(declarations, parsed):
        if requirement is not None and requirement.applies and requirement.specifier:
            contexts.setdefault(requirement.name, declaration.context)
    return {
        name: Choice(
            TypingContext(f"typing context: {context}"),
            requirements=tuple(
                declaration.requirement
                for declaration, requirement in zip(declarations, parsed)
                if requirement is not None
                and requirement.applies
                and requirement.name == name
                and declaration.context == context
            ),
        )
        for name, context in contexts.items()
    }


def _choice_versions(
    python: Path, choices: Mapping[str, Choice], versions: Mapping[str, Optional[str]]
) -> Dict[str, Choice]:
    """Verify every installed tool against its selected requirements before recording success."""
    judged = [
        (name, requirement, versions.get(name))
        for name, choice in choices.items()
        for requirement in choice.requirements
    ]
    for name, choice in choices.items():
        if not choice.requirements or not versions.get(name):
            raise EnvironmentFailure(f"{name} has no verified tool selection in {python}")
    satisfies = _ask_packaging(
        python, requirements=[(requirement, version or "") for _, requirement, version in judged]
    ).satisfies
    for (name, requirement, version), fits in zip(judged, satisfies):
        if not fits:
            raise EnvironmentFailure(
                f"{name} {version} fails {requirement}, selected by {choices[name].source}"
            )
    return {
        name: dataclasses.replace(choice, version=versions[name] or "")
        for name, choice in choices.items()
    }


def _install_tools(python: Path, candidate: Candidate, tree: Path, log: Path) -> Dict[str, Choice]:
    """Install the checkers and formatters of Towel's extras as installing them would.

    A tool the project's own requirements installed stays, and one the project pins
    (see ``tool_pins``) is installed at that version, so the project is checked and
    formatted by that selected context's tools. An otherwise unselected tool
    uses its first version-bearing typing context, resolved together with the
    candidate's extra; conflicting requirements fail the build. One the project
    leaves to Towel comes from the extra at the version that resolves today, and so does one
    whose chosen version fails the extra's requirement: ``pip install
    "code-towel[format,types]"`` would replace that version too, and the record says
    which it replaced.
    """
    requested: List[Tuple[str, str, ToolSource]] = []
    for requirement in candidate.types_requirements:
        requested.append((requirement_name(requirement), requirement, "towel[types]"))
    for requirement in candidate.format_requirements:
        requested.append((requirement_name(requirement), requirement, "towel[format]"))
    names = [name for name, _, _ in requested]
    present = probe_environment(python, names).versions
    pinned = tool_pins(python, tree, [name for name in names if present.get(name) is None])
    offered: Dict[str, Tuple[ToolSource, str]] = {}
    for name in names:
        installed = present.get(name)
        if installed is not None:
            offered[name] = ("project", installed)
        elif name in pinned:
            offered[name] = pinned[name]
    contexts = _typing_tool_choices(
        python,
        tree,
        [name for name in names if name not in offered],
    )
    judged = [(name, requirement) for name, requirement, _ in requested if name in offered]
    satisfied = (
        _ask_packaging(
            python, requirements=[(requirement, offered[name][1]) for name, requirement in judged]
        ).satisfies
        if judged
        else ()
    )
    acceptable = {name for (name, _), fits in zip(judged, satisfied) if fits}
    choices: Dict[str, Choice] = {}
    installs: List[str] = []
    for name, requirement, extra in requested:
        if name in acceptable:
            source, version = offered[name]
            choices[name] = Choice(source, requirements=(requirement, f"{name}=={version}"))
            if source != "project":
                installs.append(f"{name}=={version}")
            continue
        if name in contexts:
            choice = contexts[name]
            choices[name] = dataclasses.replace(
                choice, requirements=(requirement, *choice.requirements)
            )
            installs.extend(choices[name].requirements)
            continue
        overruled = offered.get(name)
        choices[name] = Choice(
            extra,
            f"{overruled[0]} {overruled[1]}" if overruled else "",
            requirements=(requirement,),
        )
        installs.append(requirement)
    if installs:
        with log.open("a", encoding="utf-8") as handle:
            for name, choice in choices.items():
                handle.write(
                    f"# {name}: {choice.source}; requires {', '.join(choice.requirements)}\n"
                )
        _install(python, log, *installs)
    return _choice_versions(python, choices, probe_environment(python, names).versions)


_TOOL_SOURCES: Mapping[str, ToolSource] = {
    "project": "project",
    "uv.lock": "uv.lock",
    "poetry.lock": "poetry.lock",
    "pdm.lock": "pdm.lock",
    PRE_COMMIT_CONFIG: PRE_COMMIT_CONFIG,
    "towel[types]": "towel[types]",
    "towel[format]": "towel[format]",
}


def _recorded_source(recorded: str) -> Optional[ToolSource]:
    """The source a provenance record names: one of ``_TOOL_SOURCES``, or a requirements file."""
    if recorded in _TOOL_SOURCES:
        return _TOOL_SOURCES[recorded]
    if recorded.startswith("typing context: "):
        context = recorded.removeprefix("typing context: ")
        if context and not any(char in context for char in "\r\n"):
            return TypingContext(recorded)
        return None
    path = PurePosixPath(recorded)
    if path.is_absolute() or ".." in path.parts or path.suffix not in (".txt", ".in"):
        return None
    return RequirementsFile(recorded)


def _read_provenance(path: Path) -> Optional[Dict[str, Choice]]:
    """The recorded choice behind each tool in an environment, or ``None`` if unreadable."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    choices: Dict[str, Choice] = {}
    for name, entry in data.items():
        if not isinstance(entry, dict):
            return None
        source = _recorded_source(str(entry.get("source")))
        overridden = entry.get("overridden", "")
        requirements = entry.get("requirements", [])
        version = entry.get("version", "")
        if (
            source is None
            or not isinstance(overridden, str)
            or not isinstance(requirements, list)
            or not all(isinstance(item, str) for item in requirements)
            or not isinstance(version, str)
        ):
            return None
        choices[str(name)] = Choice(source, overridden, tuple(requirements), version)
    return choices


# -- The project's own typing dependencies ---------------------------------------

TYPING_WORDS = frozenset(
    {
        "typing",
        "types",
        "type",
        "typecheck",
        "typechecking",
        "mypy",
        "pyright",
        "lint",
        "linting",
        "check",
        "checks",
    }
)
"""Words that name a dependency group, extra or requirements file for type checking."""

CHECKER_COMMANDS = frozenset({"mypy", "dmypy", "pyright"})
"""The commands whose running makes a tox environment or nox session a type check."""

PYTHON_FACTORS = frozenset(
    {
        "py",
        "py3",
        f"py3{sys.version_info.minor}",
        f"3.{sys.version_info.minor}",
        f"py3.{sys.version_info.minor}",
    }
)
"""The tox factors of the interpreter every project environment is built with."""


@dataclasses.dataclass(frozen=True)
class Declaration:
    """A requirement a project declares for its own type check, and where it declares it."""

    requirement: str
    source: str
    context: str
    """The containing typing environment, before group/include provenance is appended."""
    prerequisites: Tuple[str, ...] = ()
    """Requirements reaching the project's extras, whose markers must also hold."""


def _parsed_declarations(
    python: Path, declarations: Sequence[Declaration]
) -> Tuple[Optional[ParsedRequirement], ...]:
    """Read requirements with the markers of every extra expansion that reached them."""
    texts = tuple(
        dict.fromkeys(
            text
            for declaration in declarations
            for text in (declaration.requirement, *declaration.prerequisites)
        )
    )
    parsed = dict(zip(texts, _ask_packaging(python, parse=texts).parsed))
    result: List[Optional[ParsedRequirement]] = []
    for declaration in declarations:
        requirement = parsed[declaration.requirement]
        prerequisites = [parsed[text] for text in declaration.prerequisites]
        if requirement is None or any(item is None for item in prerequisites):
            result.append(None)
        else:
            result.append(
                dataclasses.replace(
                    requirement,
                    applies=requirement.applies
                    and all(item is not None and item.applies for item in prerequisites),
                )
            )
    return tuple(result)


def _named_for_typing(name: str) -> bool:
    return any(word in TYPING_WORDS for word in re.split(r"[^a-z0-9]+", name.lower()))


def _runs_checker(command: str) -> bool:
    try:
        tokens = shlex.split(command)
    except ValueError:
        tokens = command.split()
    return any(token.rsplit("/", 1)[-1] in CHECKER_COMMANDS for token in tokens)


_LEADING_NAME = re.compile(r"^\s*([A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?)\s*(?:\[([^\]]*)\])?")


def _read_toml(path: Path) -> Mapping[str, object]:
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, tomllib.TOMLDecodeError):
        return {}


def _table(value: object) -> Mapping[str, object]:
    return value if isinstance(value, dict) else {}


def _strings(value: object) -> List[str]:
    return [item for item in value if isinstance(item, str)] if isinstance(value, list) else []


@dataclasses.dataclass(frozen=True)
class _Declarer:
    """A project tree, read for what it declares its own type check needs."""

    tree: Path
    name: Optional[str]
    """The project's own distribution, which it can name only to reach its extras."""
    pyproject: Mapping[str, object]

    def _groups(self) -> Dict[str, object]:
        declared = _table(self.pyproject.get("dependency-groups"))
        return {_canonical(name): value for name, value in declared.items()}

    def group(self, name: str, seen: FrozenSet[str] = frozenset()) -> List[str]:
        """A dependency group's requirements, its included groups' among them (PEP 735)."""
        key = _canonical(name)
        entries = self._groups().get(key)
        if key in seen or not isinstance(entries, list):
            return []
        requirements: List[str] = []
        for entry in entries:
            if isinstance(entry, str):
                requirements.append(entry)
            elif isinstance(entry, dict) and isinstance(entry.get("include-group"), str):
                requirements += self.group(entry["include-group"], seen | {key})
        return requirements

    def _extras(self) -> Dict[str, List[str]]:
        project = _table(self.pyproject.get("project"))
        declared = _table(project.get("optional-dependencies"))
        return {_canonical(name): _strings(value) for name, value in declared.items()}

    def optional_dependencies(self, name: str) -> List[str]:
        return self._extras().get(_canonical(name), [])

    def declared(
        self,
        source: str,
        requirements: Sequence[str] = (),
        groups: Sequence[str] = (),
        extras: Sequence[str] = (),
        files: Sequence[Path] = (),
    ) -> List[Declaration]:
        """Everything one source declares, its groups, extras and files resolved."""
        found: List[Declaration] = []
        for requirement in requirements:
            found += self._expanded(requirement, source, source, frozenset())
        for group in groups:
            for requirement in self.group(group):
                found += self._expanded(
                    requirement, f"{source}, group {group}", source, frozenset()
                )
        for extra in extras:
            for requirement in self.optional_dependencies(extra):
                found += self._expanded(
                    requirement, f"{source}, through {self.name}[{extra}]", source, frozenset()
                )
        for path in files:
            label = f"{source}, {path.relative_to(self.tree).as_posix()}"
            for requirement in _requirements_file(path, self.tree, frozenset()):
                found += self._expanded(requirement, label, source, frozenset())
        return found

    def _expanded(
        self,
        requirement: str,
        source: str,
        context: str,
        seen: FrozenSet[str],
        prerequisites: Tuple[str, ...] = (),
    ) -> List[Declaration]:
        """The requirement, and, when it names the project with extras, what they hold."""
        found = [Declaration(requirement, source, context, prerequisites)]
        match = _LEADING_NAME.match(requirement)
        if self.name is None or match is None or _canonical(match[1]) != self.name:
            return found
        for extra in (part.strip() for part in (match[2] or "").split(",")):
            if extra and _canonical(extra) not in seen:
                for inner in self.optional_dependencies(extra):
                    found += self._expanded(
                        inner,
                        f"{source}, through {self.name}[{extra}]",
                        context,
                        seen | {_canonical(extra)},
                        (*prerequisites, requirement),
                    )
        return found

    def pip_arguments(self, source: str, arguments: Sequence[str]) -> List[Declaration]:
        """What a command line of pip-style arguments installs: requirements, ``-r``
        files, ``--group`` groups and the project's own ``.[extras]``."""
        requirements: List[str] = []
        groups: List[str] = []
        extras: List[str] = []
        files: List[Path] = []
        values = list(arguments)
        index = 0
        while index < len(values):
            argument = values[index]
            following = values[index + 1] if index + 1 < len(values) else ""
            if argument in (
                "-r",
                "--requirement",
                "--group",
                "-e",
                "--editable",
                "-c",
                "--constraint",
            ):
                index += 2
            else:
                index += 1
            if argument in ("-r", "--requirement"):
                files.append((self.tree / following).resolve())
            elif argument.startswith("--requirement=") or (
                argument.startswith("-r") and len(argument) > 2
            ):
                files.append((self.tree / argument.split("=", 1)[-1].removeprefix("-r")).resolve())
            elif argument == "--group" or argument.startswith("--group="):
                name = following if argument == "--group" else argument.split("=", 1)[1]
                groups.append(name.rsplit(":", 1)[-1])
            elif argument in ("-e", "--editable") or argument.startswith(("-e", ".")):
                target = following if argument in ("-e", "--editable") else argument
                target = target.removeprefix("-e").strip()
                if target.startswith("."):
                    extras += [
                        part for part in target.partition("[")[2].rstrip("]").split(",") if part
                    ]
            elif not argument.startswith("-"):
                requirements.append(argument)
        existing = [path for path in files if path.is_file() and path.is_relative_to(self.tree)]
        return self.declared(source, requirements, groups, extras, existing)


def _requirements_file(path: Path, root: Path, seen: FrozenSet[Path]) -> List[str]:
    """The requirements a pip requirements file names, with those of every ``-r`` it includes."""
    if path in seen or not path.is_file():
        return []
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return []
    requirements: List[str] = []
    for line in text.replace("\\\n", " ").splitlines():
        line = re.sub(r"(^|\s)#.*$", "", line).strip()
        if not line:
            continue
        if line.startswith(("-r", "--requirement")):
            target = line.split(None, 1)[-1] if " " in line else line[2:]
            included = (path.parent / target.split("=", 1)[-1]).resolve()
            if included.is_relative_to(root):
                requirements += _requirements_file(included, root, seen | {path})
        elif not line.startswith("-"):
            requirements.append(re.split(r"\s+--?\w", line, maxsplit=1)[0].strip())
    return requirements


def _group_declarations(declarer: _Declarer) -> List[Declaration]:
    groups = _table(declarer.pyproject.get("dependency-groups"))
    return [
        declaration
        for name in groups
        if _named_for_typing(name)
        for declaration in declarer.declared(
            f"pyproject.toml [dependency-groups] {name}", declarer.group(name)
        )
    ]


def _uv_default_group_declarations(declarer: _Declarer) -> List[Declaration]:
    """Explicit uv default groups that include a checker declare its supporting dependencies.

    A development group is a typing context because its expanded requirements
    name a checker, not because it is called ``dev``. Other default groups do not
    become typing inputs. Only an explicit list is read; implicit defaults and
    unsupported selectors are left alone.
    """
    defaults = _table(_table(declarer.pyproject.get("tool")).get("uv")).get("default-groups")
    if not isinstance(defaults, list) or not all(isinstance(name, str) for name in defaults):
        return []
    found: List[Declaration] = []
    for name in dict.fromkeys(defaults):
        declarations = declarer.declared(
            f"pyproject.toml [tool.uv] default-groups {name}", groups=(name,)
        )
        if any(
            (match := _LEADING_NAME.match(item.requirement)) is not None
            and _canonical(match[1]) in ("mypy", "pyright")
            for item in declarations
        ):
            found += declarations
    return found


def _extra_declarations(declarer: _Declarer) -> List[Declaration]:
    extras = _table(_table(declarer.pyproject.get("project")).get("optional-dependencies"))
    return [
        declaration
        for name in extras
        if _named_for_typing(name)
        for declaration in declarer.declared(
            f"pyproject.toml [project.optional-dependencies] {name}",
            declarer.optional_dependencies(name),
        )
    ]


_CONDITION = re.compile(r"^\s*([A-Za-z0-9_.!{},-]+):\s+(.*)$")


def _conditioned(line: str) -> Tuple[Optional[str], str]:
    """A tox line's factor condition, if it has one (``mypy: mypy src``), and the rest."""
    match = _CONDITION.match(line)
    return (match[1], match[2].strip()) if match else (None, line.strip())


def _alternatives(condition: str) -> List[str]:
    """``3.1{0,1}-mypy,lint`` as tox's alternatives: ``3.10-mypy``, ``3.11-mypy``, ``lint``."""
    brace = re.search(r"\{([^{}]*)\}", condition)
    if brace is None:
        return [part for part in condition.split(",") if part]
    inner = brace[1]
    span = re.fullmatch(r"(\d+)-(\d+)", inner)
    choices = (
        [str(number) for number in range(int(span[1]), int(span[2]) + 1)]
        if span
        else inner.split(",")
    )
    head, tail = condition[: brace.start()], condition[brace.end() :]
    return [
        alternative for choice in choices for alternative in _alternatives(head + choice + tail)
    ]


def _factors(condition: Optional[str]) -> FrozenSet[str]:
    if condition is None:
        return frozenset()
    return frozenset(
        part
        for alternative in _alternatives(condition)
        for part in alternative.split("-")
        if part and not part.startswith("!")
    )


def _applies(condition: Optional[str], factors: FrozenSet[str]) -> bool:
    """Whether a line with ``condition`` applies to an environment of ``factors``."""
    if condition is None:
        return True
    for alternative in _alternatives(condition):
        parts = [part for part in alternative.split("-") if part]
        positive = {part for part in parts if not part.startswith("!")}
        negative = {part[1:] for part in parts if part.startswith("!")}
        if positive <= factors and not negative & factors:
            return True
    return False


class _CaseKeepingParser(configparser.ConfigParser):
    def optionxform(self, optionstr: str) -> str:
        return optionstr


def _ini_lines(value: str) -> List[str]:
    return [line for line in value.splitlines() if line.strip()]


def _tox_ini_declarations(declarer: _Declarer, text: str, label: str) -> List[Declaration]:
    """What tox environments that run mypy or pyright install, read from a ``tox.ini``."""
    parser = _CaseKeepingParser(interpolation=None, strict=False, delimiters=("=",))
    try:
        parser.read_string(text)
    except configparser.Error:
        return []
    sections = {name: dict(parser[name]) for name in parser.sections()}
    base = sections.get("testenv", {})

    def substituted(value: str, depth: int = 0) -> Optional[str]:
        value = value.replace("{toxinidir}", str(declarer.tree))
        reference = re.fullmatch(r"\{\[([^\]]+)\]([\w-]+)\}", value.strip())
        if reference is not None and depth < 5:
            section = sections.get(reference[1], {})
            joined = "\n".join(
                resolved
                for line in _ini_lines(section.get(reference[2], ""))
                if (resolved := substituted(line, depth + 1)) is not None
            )
            return joined
        return None if "{" in value else value

    found: List[Declaration] = []
    base_qualifies = False
    for name, values in sections.items():
        if name != "testenv" and not name.startswith("testenv:"):
            continue
        own = "commands" in values
        if name != "testenv" and not own and base_qualifies:
            continue  # inherits the base environment's check, recorded once there
        environment_factors = frozenset(name.partition(":")[2].split("-")) - {""}
        factors: FrozenSet[str] = frozenset()
        runs = False
        for line in _ini_lines(values.get("commands", base.get("commands", ""))):
            condition, command = _conditioned(line)
            candidate = environment_factors | PYTHON_FACTORS | _factors(condition)
            if _runs_checker(command) and _applies(condition, candidate):
                runs = True
                factors |= candidate
        if not runs:
            continue
        if name == "testenv":
            base_qualifies = True
        requirements: List[str] = []
        groups: List[str] = []
        extras: List[str] = []
        options: List[str] = []
        for key in ("deps", "dependency_groups", "extras"):
            for line in _ini_lines(values.get(key, base.get(key, ""))):
                condition, value = _conditioned(line)
                if not _applies(condition, factors):
                    continue
                for resolved_line in _ini_lines(substituted(value) or ""):
                    # A substitution brings its section's lines as written, conditions
                    # and all, and tox then reads them for this environment.
                    inner_condition, resolved_line = _conditioned(resolved_line)
                    if not _applies(inner_condition, factors):
                        continue
                    if key == "deps":
                        if resolved_line.startswith("-"):
                            options += shlex.split(resolved_line)
                        else:
                            requirements.append(resolved_line)
                    else:
                        names = [part for part in re.split(r"[\s,]+", resolved_line) if part]
                        (groups if key == "dependency_groups" else extras).extend(names)
        source = f"{label} [{name}]"
        found += declarer.declared(source, requirements, groups, extras)
        found += declarer.pip_arguments(source, options)
    return found


def _tox_toml_declarations(
    declarer: _Declarer, config: Mapping[str, object], label: str
) -> List[Declaration]:
    """The same for tox's TOML configuration (``tox.toml`` or ``[tool.tox]``)."""
    base = _table(config.get("env_run_base"))
    environments = {"env_run_base": base}
    environments.update(
        {name: {**base, **_table(table)} for name, table in _table(config.get("env")).items()}
    )
    found: List[Declaration] = []
    base_qualifies = False
    for name, table in environments.items():
        commands = table.get("commands", [])
        lines = [
            " ".join(str(token) for token in command)
            for command in (commands if isinstance(commands, list) else [])
            if isinstance(command, list)
        ]
        if not any(_runs_checker(line) for line in lines):
            continue
        if name == "env_run_base":
            base_qualifies = True
        elif base_qualifies and "commands" not in _table(_table(config.get("env")).get(name)):
            continue
        deps = _strings(table.get("deps"))
        source = f"{label} env {name}"
        found += declarer.declared(
            source,
            [dep for dep in deps if not dep.startswith("-")],
            _strings(table.get("dependency_groups")),
            _strings(table.get("extras")),
        )
        found += declarer.pip_arguments(
            source, [part for dep in deps if dep.startswith("-") for part in shlex.split(dep)]
        )
    return found


def _tox_declarations(declarer: _Declarer) -> List[Declaration]:
    found: List[Declaration] = []
    ini = declarer.tree / "tox.ini"
    if ini.is_file():
        try:
            found += _tox_ini_declarations(declarer, ini.read_text(encoding="utf-8"), "tox.ini")
        except (OSError, UnicodeError):
            pass
    tox = _table(_table(declarer.pyproject.get("tool")).get("tox"))
    legacy = tox.get("legacy_tox_ini")
    if isinstance(legacy, str):
        found += _tox_ini_declarations(declarer, legacy, "pyproject.toml legacy_tox_ini")
    if tox:
        found += _tox_toml_declarations(declarer, tox, "pyproject.toml [tool.tox]")
    native = declarer.tree / "tox.toml"
    if native.is_file():
        found += _tox_toml_declarations(declarer, _read_toml(native), "tox.toml")
    return found


def _nox_declarations(declarer: _Declarer) -> List[Declaration]:
    """What nox sessions that run mypy or pyright install, read from ``noxfile.py``'s syntax."""
    path = declarer.tree / "noxfile.py"
    try:
        module = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, SyntaxError, ValueError):
        return []
    constants: Dict[str, List[str]] = {}
    for statement in module.body:
        targets = (
            statement.targets
            if isinstance(statement, ast.Assign)
            else [statement.target] if isinstance(statement, ast.AnnAssign) else []
        )
        value = getattr(statement, "value", None)
        if not isinstance(value, (ast.List, ast.Tuple)):
            continue
        listed = [
            item.value
            for item in value.elts
            if isinstance(item, ast.Constant) and isinstance(item.value, str)
        ]
        if len(listed) == len(value.elts):
            for target in targets:
                if isinstance(target, ast.Name):
                    constants[target.id] = listed

    def arguments(call: ast.Call) -> Tuple[List[str], List[str]]:
        """The call's string arguments, and the dependency groups it names."""
        strings: List[str] = []
        groups: List[str] = []
        for argument in call.args:
            node = argument.value if isinstance(argument, ast.Starred) else argument
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                strings.append(node.value)
            elif isinstance(node, ast.Name):
                strings += constants.get(node.id, [])
            elif isinstance(node, (ast.List, ast.Tuple)):
                strings += [
                    item.value
                    for item in node.elts
                    if isinstance(item, ast.Constant) and isinstance(item.value, str)
                ]
            elif (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "dependency_groups"
            ):
                groups += [
                    item.value
                    for item in node.args[1:]
                    if isinstance(item, ast.Constant) and isinstance(item.value, str)
                ]
        return strings, groups

    def is_session(decorator: ast.expr) -> bool:
        target = decorator.func if isinstance(decorator, ast.Call) else decorator
        name = target.attr if isinstance(target, ast.Attribute) else getattr(target, "id", "")
        return name == "session"

    found: List[Declaration] = []
    for function in module.body:
        if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)) or not any(
            is_session(decorator) for decorator in function.decorator_list
        ):
            continue
        calls = [
            (node.func.attr, node)
            for node in ast.walk(function)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
        ]
        runners = [call for method, call in calls if method in ("run", "run_always", "run_install")]
        if not any(_runs_checker(shlex.join(arguments(call)[0])) for call in runners):
            continue
        source = f"noxfile.py session {function.name}"
        for method, call in calls:
            strings, groups = arguments(call)
            if method == "install":
                found += declarer.pip_arguments(source, strings)
                found += declarer.declared(source, groups=groups)
            elif method in ("run", "run_install") and strings[:2] == ["uv", "sync"]:
                found += declarer.pip_arguments(source, strings[2:])
    return found


_PRE_COMMIT_CHECKER_REPOSITORIES = ("mirrors-mypy", "pyright-python")


def _yaml_scalar(text: str) -> str:
    text = text.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "'\"":
        return text[1:-1]
    return text


def _yaml_flow_list(text: str) -> List[str]:
    """``[a, 'b>=1', "c"]`` as its items."""
    inner = text.strip()[1:-1]
    items: List[str] = []
    current = ""
    quote = ""
    for character in inner:
        if quote:
            current += character
            quote = "" if character == quote else quote
        elif character in "'\"":
            quote = character
            current += character
        elif character == ",":
            items.append(current)
            current = ""
        else:
            current += character
    items.append(current)
    return [_yaml_scalar(item) for item in items if item.strip()]


def _without_comment(line: str) -> str:
    quote = ""
    for index, character in enumerate(line):
        if quote:
            quote = "" if character == quote else quote
        elif character in "'\"":
            quote = character
        elif character == "#" and (index == 0 or line[index - 1].isspace()):
            return line[:index].rstrip()
    return line.rstrip()


def pre_commit_dependencies(text: str) -> List[Tuple[str, List[str]]]:
    """Each mypy or pyright hook's label and its ``additional_dependencies``.

    Pre-commit configurations are YAML, but written in a small part of it: block
    mappings and sequences, flow sequences, quoted scalars, and anchors with aliases
    for a list shared between hooks. That part is read here, since the harness runs
    on the standard library alone; anything else in a hook's list is left unread.
    """
    lines = [_without_comment(line) for line in text.splitlines()]
    anchors: Dict[str, List[str]] = {}
    hooks: List[Tuple[str, List[str]]] = []
    repository = ""
    hook_id = ""
    hook_indent = -1
    pending: Optional[Tuple[int, str]] = None
    """An ``additional_dependencies`` key whose block list is being read: its indent, anchor."""
    collected: List[str] = []

    def finish_list() -> None:
        nonlocal pending, collected
        if pending is not None:
            if pending[1]:
                anchors[pending[1]] = list(collected)
            if hook_id:
                hooks.append((hook_id, list(collected)))
        pending, collected = None, []

    for line in lines:
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip())
        stripped = line.strip()
        if pending is not None:
            if stripped.startswith("- ") and indent >= pending[0]:
                collected.append(_yaml_scalar(stripped[2:]))
                continue
            finish_list()
        item = re.match(r"^-\s+(\w[\w-]*):\s*(.*)$", stripped)
        key, _, value = (item[1], "", item[2]) if item else stripped.partition(":")
        key, value = key.strip(), value.strip()
        if item is not None and key == "repo":
            repository, hook_id, hook_indent = value, "", -1
            continue
        if item is not None:
            hook_id, hook_indent = "", indent
        if key == "id" and (item is not None or indent > hook_indent):
            hook_id = (
                value
                if (
                    value in CHECKER_COMMANDS
                    or any(name in repository for name in _PRE_COMMIT_CHECKER_REPOSITORIES)
                )
                else ""
            )
            continue
        if key != "additional_dependencies" or not hook_id:
            anchor = re.match(r"^&([\w-]+)\s*(.*)$", value)
            if anchor is not None and anchor[2].startswith("["):
                anchors[anchor[1]] = _yaml_flow_list(anchor[2])
            continue
        anchor = re.match(r"^&([\w-]+)\s*(.*)$", value)
        name, value = (anchor[1], anchor[2]) if anchor else ("", value)
        if value.startswith("*"):
            hooks.append((hook_id, list(anchors.get(value[1:], []))))
        elif value.startswith("["):
            listed = _yaml_flow_list(value)
            if name:
                anchors[name] = listed
            hooks.append((hook_id, listed))
        elif not value:
            pending, collected = (indent, name), []
    finish_list()
    return [(f"hook {hook}", dependencies) for hook, dependencies in hooks]


def _pre_commit_declarations(declarer: _Declarer) -> List[Declaration]:
    path = declarer.tree / ".pre-commit-config.yaml"
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return []
    return [
        declaration
        for hook, dependencies in pre_commit_dependencies(text)
        for declaration in declarer.declared(f".pre-commit-config.yaml {hook}", dependencies)
    ]


_REQUIREMENT_DIRECTORIES = ("requirements", "requirements.d", "reqs")


def _requirements_files(root: Path) -> List[Path]:
    """The project's requirements files, at the root or in a requirements directory, in order.

    A ``.in`` beside the ``.txt`` compiled from it is left out: the ``.txt`` pins what the
    ``.in`` names.
    """
    candidates = [
        path
        for path in (root.iterdir() if root.is_dir() else [])
        if path.is_file() and "req" in path.name.lower() and path.suffix in (".txt", ".in")
    ]
    for directory in _REQUIREMENT_DIRECTORIES:
        if (root / directory).is_dir():
            candidates += [
                path
                for path in (root / directory).rglob("*")
                if path.is_file() and path.suffix in (".txt", ".in")
            ]
    return sorted(
        path
        for path in candidates
        if not (path.suffix == ".in" and path.with_suffix(".txt").is_file())
    )


def _requirement_file_declarations(declarer: _Declarer) -> List[Declaration]:
    """Requirements files named for typing, at the root or in a requirements directory."""
    root = declarer.tree
    return [
        declaration
        for path in _requirements_files(root)
        if _named_for_typing(path.relative_to(root).with_suffix("").as_posix())
        for declaration in declarer.declared(
            path.relative_to(root).as_posix(), _requirements_file(path, root, frozenset())
        )
    ]


def _workflow_requirement_files(
    path: Path, root: Path, ancestors: frozenset[Path]
) -> tuple[Path, ...] | None:
    """Establish the entire literal include graph before reading a workflow context.

    A partial graph cannot prove which checker or support constraints pip installs.
    Only ancestors on this branch reject recursion; repeated acyclic includes remain
    valid. The older general requirements reader's behavior stays unchanged.
    """
    try:
        resolved = path.resolve()
        if not resolved.is_relative_to(root) or resolved in ancestors or not resolved.is_file():
            return None
        text = resolved.read_text(encoding="utf-8")
    except (OSError, RuntimeError, UnicodeError):
        return None
    files = [resolved]
    for line in text.replace("\\\n", " ").splitlines():
        line = re.sub(r"(^|\s)#.*$", "", line).strip()
        if not line or line == "--require-hashes" or not line.startswith("-"):
            continue
        included = re.fullmatch(r"(?:-r\s*|--requirement(?:=|\s+))(\S+)", line)
        if included is None or any(character in included[1] for character in "$`%*?[]\"'"):
            return None
        filename = Path(included[1])
        if filename.is_absolute():
            return None
        nested = _workflow_requirement_files(
            resolved.parent / filename, root, ancestors | {resolved}
        )
        if nested is None:
            return None
        files.extend(nested)
    return tuple(files)


@dataclasses.dataclass(frozen=True)
class WorkflowInstall:
    requirements: tuple[str, ...] = ()
    files: tuple[Path, ...] = ()


def _literal_checker_installs(script: str, tree: Path) -> WorkflowInstall:
    """Checker installs and referenced requirement files, without interpreting shell.

    An unfamiliar command makes the whole step unreadable: an install inside an
    ``if``, heredoc, echo or other shell construct is not an executed declaration.
    Expansion, pipelines and redirection are likewise outside this small grammar.
    Quoted requirement markers remain part of the requirement, not shell syntax.
    """
    requirements: list[str] = []
    files: list[Path] = []
    for line in script.replace("\\\n", " ").splitlines():
        line = _without_comment(line).strip()
        if not line:
            continue
        if any(character in line for character in "$`%*?[]"):
            return WorkflowInstall()
        try:
            lexer = shlex.shlex(line, posix=True, punctuation_chars=True)
            lexer.whitespace_split = True
            tokens = list(lexer)
        except ValueError:
            return WorkflowInstall()
        prefixes = (
            ("python", "-m", "pip", "install"),
            ("python3", "-m", "pip", "install"),
            ("pip", "install"),
            ("pip3", "install"),
            ("uv", "pip", "install"),
        )
        prefix = next((value for value in prefixes if tokens[: len(value)] == list(value)), None)
        if prefix is None:
            return WorkflowInstall()
        arguments = iter(tokens[len(prefix) :])
        for argument in arguments:
            if argument in (
                "-U",
                "--upgrade",
                "--pre",
                "--no-deps",
                "--disable-pip-version-check",
                "--require-hashes",
            ):
                continue
            if argument in ("-r", "--requirement"):
                filename = next(arguments, "")
            elif argument.startswith("--requirement="):
                filename = argument.partition("=")[2]
            elif argument.startswith("-r"):
                filename = argument[2:]
            else:
                filename = None
            if filename is not None:
                if not filename or Path(filename).is_absolute():
                    return WorkflowInstall()
                included_files = _workflow_requirement_files(
                    tree / filename, tree.resolve(), frozenset()
                )
                if included_files is None:
                    return WorkflowInstall()
                files.extend(included_files)
                requirements.extend(
                    _requirements_file(included_files[0], tree.resolve(), frozenset())
                )
                continue
            match = _LEADING_NAME.match(argument)
            if (
                match is None
                or argument.startswith("-")
                or argument in (";", "&&", "||", "|", "&", ">", "<")
            ):
                return WorkflowInstall()
            if _canonical(match[1]) in CHECKER_COMMANDS:
                requirements.append(argument)
    return WorkflowInstall(tuple(requirements), tuple(files))


def _workflow_files(tree: Path) -> tuple[Path, ...]:
    return tuple(
        sorted(
            path
            for path in (tree / ".github/workflows").glob("*")
            if path.is_file() and path.suffix in (".yml", ".yaml")
        )
    )


def _workflow_fields(lines: Sequence[str], indent: int) -> tuple[tuple[int, str, str], ...] | None:
    """Unambiguous plain YAML keys at one indentation, excluding indentless lists."""
    fields: list[tuple[int, str, str]] = []
    for index, line in enumerate(lines):
        if not line.strip() or len(line) - len(line.lstrip()) != indent:
            continue
        if line.lstrip().startswith("- "):
            continue
        match = re.fullmatch(r"\s*([A-Za-z_][\w-]*)\s*:\s*(.*)", line)
        if match is None or any(key == match[1] for _, key, _ in fields):
            return None
        fields.append((index, match[1], match[2]))
    return tuple(fields)


def _workflow_job_installs(lines: Sequence[str], tree: Path) -> WorkflowInstall:
    """Literal, unconditional install steps in one ordinary YAML workflow job."""
    populated = [line for line in lines if line.strip()]
    if not populated:
        return WorkflowInstall()
    indent = min(len(line) - len(line.lstrip()) for line in populated)
    fields = _workflow_fields(lines, indent)
    if fields is None or any(
        key == "defaults" or (key == "if" and _yaml_scalar(value).lower() != "true")
        for _, key, value in fields
    ):
        return WorkflowInstall()
    start = next((index + 1 for index, key, value in fields if key == "steps" and not value), None)
    if start is None:
        return WorkflowInstall()
    end = next((index for index, _, _ in fields if index >= start), len(lines))
    steps = lines[start:end]
    first = next((line for line in steps if line.strip()), "")
    if not first.lstrip().startswith("- "):
        return WorkflowInstall()
    step_indent = len(first) - len(first.lstrip())
    starts = [
        index
        for index, line in enumerate(steps)
        if len(line) - len(line.lstrip()) == step_indent and line.lstrip().startswith("- ")
    ]
    found: list[str] = []
    files: list[Path] = []
    for at, stop in zip(starts, [*starts[1:], len(steps)]):
        block = [" " * (step_indent + 2) + steps[at].lstrip()[2:], *steps[at + 1 : stop]]
        keys = _workflow_fields(block, step_indent + 2)
        if keys is None or any(
            (key == "if" and _yaml_scalar(value).lower() != "true")
            or key == "working-directory"
            or (key == "shell" and _yaml_scalar(value) not in ("bash", "sh"))
            for _, key, value in keys
        ):
            continue
        runs = [(index, value) for index, key, value in keys if key == "run"]
        if len(runs) != 1:
            continue
        index, value = runs[0]
        if value in ("|", "|-", "|+"):
            stop = next((at for at, _, _ in keys if at > index), len(block))
            script = "\n".join(line.strip() for line in block[index + 1 : stop])
        elif value.startswith(('"', "'")):
            if value[0] == '"':
                try:
                    decoded: object = json.loads(value)
                except ValueError:
                    continue
                if not isinstance(decoded, str):
                    continue
                script = decoded
            elif len(value) > 1 and value[-1] == "'":
                script = value[1:-1].replace("''", "'")
            else:
                continue
        elif value and not value.startswith((">", "&", "*", "!")):
            script = value
        else:
            continue
        install = _literal_checker_installs(script, tree)
        found.extend(install.requirements)
        files.extend(install.files)
    return WorkflowInstall(tuple(found), tuple(files))


def _workflow_installs(tree: Path) -> list[tuple[str, WorkflowInstall]]:
    """Read literal CI checker installs last; each workflow job is an alternative context.

    Only ordinary block jobs and steps are recognized. No workflow expressions,
    shell commands, aliases or YAML constructors are evaluated.
    """
    found: list[tuple[str, WorkflowInstall]] = []
    for path in _workflow_files(tree):
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            continue
        lines = [_without_comment(line) for line in text.splitlines()]
        fields = _workflow_fields(lines, 0)
        if "\t" in text or fields is None or any(key == "defaults" for _, key, _ in fields):
            continue
        start = next(
            (index + 1 for index, key, value in fields if key == "jobs" and not value), None
        )
        if start is None:
            continue
        end = next(
            (
                index
                for index in range(start, len(lines))
                if lines[index] and not lines[index][0].isspace()
            ),
            len(lines),
        )
        body = lines[start:end]
        indent = min((len(line) - len(line.lstrip()) for line in body if line.strip()), default=0)
        jobs = [
            (index, match[1])
            for index, line in enumerate(body)
            if len(line) - len(line.lstrip()) == indent
            and (match := re.fullmatch(r"\s*([A-Za-z_][\w-]*):\s*", line)) is not None
        ]
        for (at, name), stop in zip(jobs, [*(index for index, _ in jobs[1:]), len(body)]):
            source = f"{path.relative_to(tree).as_posix()} job {name}"
            found.append((source, _workflow_job_installs(body[at + 1 : stop], tree)))
    return found


def _workflow_declarations(declarer: _Declarer) -> list[Declaration]:
    return [
        declaration
        for context, install in _workflow_installs(declarer.tree)
        if any(
            (match := _LEADING_NAME.match(requirement)) is not None
            and _canonical(match[1]) in CHECKER_COMMANDS
            for requirement in install.requirements
        )
        for declaration in declarer.declared(context, install.requirements)
    ]


def typing_declarations(tree: Path, project: Optional[str]) -> List[Declaration]:
    """Every requirement ``tree`` declares for its own type check, and where.

    PEP 735 dependency groups and extras named for typing, the environments of tox
    and the sessions of nox that run mypy or pyright, pre-commit's mypy and pyright
    hooks, requirements files named for typing, explicit uv default groups that
    contain a checker, and literal workflow checker installs, in that order.
    Workflow jobs remain separate contexts.
    """
    pyproject = _read_toml(tree / "pyproject.toml")
    if project is None:
        declared = _table(pyproject.get("project")).get("name")
        project = _canonical(declared) if isinstance(declared, str) else None
    declarer = _Declarer(tree, project, pyproject)
    return [
        *_group_declarations(declarer),
        *_extra_declarations(declarer),
        *_tox_declarations(declarer),
        *_nox_declarations(declarer),
        *_pre_commit_declarations(declarer),
        *_requirement_file_declarations(declarer),
        *_uv_default_group_declarations(declarer),
        *_workflow_declarations(declarer),
    ]


_INSTALL_REPORT = re.compile(r"^\s*([+-])\s+([A-Za-z0-9][A-Za-z0-9._-]*)==(\S+)", re.M)
"""A distribution ``uv pip install`` reports adding (``+``) or removing (``-``)."""


def _reported(output: str, sign: str) -> List[str]:
    return [
        f"{match[2]}=={match[3]}" for match in _INSTALL_REPORT.finditer(output) if match[1] == sign
    ]


def _install_typing(
    python: Path,
    tree: Path,
    distribution: Optional[str],
    tools: Sequence[str],
    log: Path,
    *,
    choices: Optional[Mapping[str, Choice]] = None,
) -> TypingDependencies:
    """Install what the project declares its own type check needs, adding only.

    Each requirement it declares (see ``typing_declarations``) is installed at the
    version the project's lock file pins where it pins one. Nothing already in the
    environment may change: not the test dependencies the manifest installed, not the
    checkers and formatters chosen for Towel, not the project itself. A requirement
    naming one of them is left as it is, and everything installed is constrained to
    the versions the environment already has, so a requirement that would need
    another is refused by the installer and recorded, rather than resolved around.
    """
    declarations = typing_declarations(tree, distribution)
    if not declarations:
        return TypingDependencies()
    parsed = _parsed_declarations(python, declarations)
    project = distribution or _canonical(
        str(_table(_read_toml(tree / "pyproject.toml").get("project")).get("name", ""))
    )
    names = sorted({requirement.name for requirement in parsed if requirement is not None})
    present = probe_environment(python, names).versions
    lock, pins = lock_pins(
        tree, [name for name in names if present.get(name) is None and name != project]
    )
    records: List[TypingRequirement] = []
    requests: Dict[str, None] = {}
    for declaration, requirement in zip(declarations, parsed):
        record = TypingRequirement(declaration.requirement, declaration.source)
        installed = present.get(requirement.name) if requirement is not None else None
        if requirement is None:
            record = dataclasses.replace(record, skipped="not a requirement an installer takes")
        elif requirement.name == project:
            record = dataclasses.replace(
                record, skipped="the project itself, installed from its tree"
            )
        elif not requirement.applies:
            record = dataclasses.replace(record, skipped="its marker excludes this environment")
        elif installed is not None:
            held = (
                "Towel's tool selection holds"
                if requirement.name in tools
                else "already installed at"
            )
            record = dataclasses.replace(record, skipped=f"{held} {requirement.name} {installed}")
            if choices is not None and requirement.name in choices:
                record = dataclasses.replace(
                    record,
                    skipped=f"{record.skipped}, selected by {choices[requirement.name].source}",
                )
        else:
            pinned = (
                applicable_version(python, lock, requirement.name, pins[requirement.name])
                if lock is not None and requirement.name in pins and not requirement.url
                else None
            )
            asked = requirement.pinned(pinned) if pinned else declaration.requirement
            record = dataclasses.replace(
                record, installed_as=asked, pinned_by=lock if pinned and lock else ""
            )
            requests[asked] = None
        records.append(record)
    if not requests:
        return TypingDependencies(tuple(records))
    frozen = subprocess.run(
        ["uv", "pip", "freeze", "-p", str(python), "--exclude-editable"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    constraints = python.parent.parent / "towel-typing-constraints.txt"
    constraints.write_text(frozen, encoding="utf-8")
    added: List[str] = []
    removed: List[str] = []
    refused: Dict[str, str] = {}
    try:
        output = _install(python, log, "-c", str(constraints), *requests)
        added, removed = _reported(output, "+"), _reported(output, "-")
    except subprocess.CalledProcessError:
        # One that cannot be installed beside what is there must not cost the rest.
        for asked in requests:
            try:
                output = _install(python, log, "-c", str(constraints), asked)
            except subprocess.CalledProcessError as error:
                said = [line for line in str(error.stderr or "").splitlines() if line.strip()]
                refused[asked] = said[-1].strip() if said else f"exit {error.returncode}"
                continue
            added += _reported(output, "+")
            removed += _reported(output, "-")
    if distribution is not None and tree.resolve() not in {
        location.resolve() for location in editable_installs(python).values()
    }:
        raise EnvironmentFailure(f"installing typing dependencies moved {distribution} off {tree}")
    return TypingDependencies(
        tuple(
            (
                dataclasses.replace(
                    record, skipped=f"the installer refused it: {refused[record.installed_as]}"
                )
                if record.installed_as in refused
                else record
            )
            for record in records
        ),
        tuple(added),
        tuple(removed),
    )


def _read_typing(path: Path) -> Optional[TypingDependencies]:
    """What an environment's build recorded of the project's typing dependencies."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        requirements = tuple(
            TypingRequirement(
                str(entry["declared"]),
                str(entry["source"]),
                str(entry.get("installed_as", "")),
                str(entry.get("pinned_by", "")),
                str(entry.get("skipped", "")),
            )
            for entry in data["requirements"]
        )
        return TypingDependencies(
            requirements,
            tuple(str(item) for item in data["added"]),
            tuple(str(item) for item in data["removed"]),
        )
    except (OSError, ValueError, KeyError, TypeError):
        return None


@dataclasses.dataclass(frozen=True)
class ProjectEnvironment:
    """One project's environment as the harness drives it."""

    python: Path
    distribution: Optional[str]
    """The project's own distribution when it is installed editable, else ``None``."""
    record: Environment


def _selection_inputs(tree: Path) -> str:
    """A digest of the actual static configuration used to select tools and typing dependencies."""
    filenames = (
        *LOCK_FILES,
        PRE_COMMIT_CONFIG,
        "pyproject.toml",
        "tox.ini",
        "tox.toml",
        "noxfile.py",
        "setup.cfg",
        "setup.py",
        *(path.relative_to(tree).as_posix() for path in _workflow_files(tree)),
        *(
            path.relative_to(tree).as_posix()
            for _, install in _workflow_installs(tree)
            for path in install.files
        ),
    )
    inputs = {
        "files": {
            name: hashlib.sha256((tree / name).read_bytes()).hexdigest()
            for name in filenames
            if (tree / name).is_file()
        },
        # Includes can live outside a conventional requirements directory. Their
        # resolved requirements affect pins even when they are not typing inputs.
        "requirements": {
            path.relative_to(tree).as_posix(): _requirements_file(path, tree, frozenset())
            for path in _requirements_files(tree)
        },
        "typing": [dataclasses.asdict(item) for item in typing_declarations(tree, None)],
    }
    return hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()


def _reusable_choices(python: Path, choices: Mapping[str, Choice]) -> bool:
    """A reused environment must still hold the versions and constraints selected at its build."""
    if any(not choice.version or not choice.requirements for choice in choices.values()):
        return False
    versions = probe_environment(python, list(choices)).versions
    if any(versions.get(name) != choice.version for name, choice in choices.items()):
        return False
    try:
        _choice_versions(python, choices, versions)
    except EnvironmentFailure:
        return False
    return True


def environment(
    project: Project, work: Path, source: Path, candidate: Candidate, log: Path
) -> ProjectEnvironment:
    """The project's own environment, with the project installed from ``source``.

    It holds pytest and the manifest's dependencies, the project installed editable,
    the checkers and formatters of Towel's extras (see ``_install_tools``), what the
    project declares its own type check needs (see ``_install_typing``), and the
    candidate, installed with ``--no-deps`` and then verified. It is built once and
    reused while the manifest, configuration, interpreter and selected tools are
    unchanged. The candidate
    is reinstalled on every use, and a reused environment is pointed back at
    ``source``: the last run left the project installed from its refactored copy.
    """
    env_dir = work / f"{project.name}-env"
    python = env_dir / "bin" / "python"
    fingerprint = env_dir / "towel-deps.txt"
    provenance_file = env_dir / "towel-tools.json"
    typing_file = env_dir / "towel-typing.json"
    requirements = (*candidate.types_requirements, *candidate.format_requirements)
    wanted = "\n".join(
        [
            *sorted(project.deps),
            f"install={project.install}",
            *requirements,
            f"layout={ENVIRONMENT_LAYOUT}",
            f"revision={project.rev}",
            f"interpreter={sys.executable} {sys.version} {sys.platform} {platform.platform()}",
            f"selection={_selection_inputs(source)}",
        ]
    )
    provenance = _read_provenance(provenance_file)
    typing = _read_typing(typing_file)
    reusable = (
        python.exists()
        and fingerprint.exists()
        and fingerprint.read_text() == wanted
        and provenance is not None
        and set(provenance) == {requirement_name(requirement) for requirement in requirements}
        and typing is not None
        and _reusable_choices(python, provenance)
    )
    if not reusable and env_dir.exists():
        # The manifest or the layout changed, or an earlier build never finished.
        shutil.rmtree(env_dir)
    if not reusable:
        _uv(["uv", "venv", "-p", sys.executable, str(env_dir)], log)
        _install(python, log, "pytest", *project.deps)
    # The editable install is how the project's developers have it, and it supplies
    # package metadata and generated version modules; PYTHONPATH still selects the
    # copy under test.
    distribution = (
        _install_editable(python, source, log, dependencies=not reusable)
        if project.install
        else None
    )
    # After the project and its own requirements, so a tool they install is theirs.
    if not reusable or provenance is None or typing is None:
        provenance = _install_tools(python, candidate, source, log)
        provenance_file.write_text(
            json.dumps({name: dataclasses.asdict(choice) for name, choice in provenance.items()}),
            encoding="utf-8",
        )
        # After Towel's tools, so what the project declares cannot displace them.
        typing = _install_typing(
            python, source, distribution, list(provenance), log, choices=provenance
        )
        typing_file.write_text(json.dumps(dataclasses.asdict(typing)), encoding="utf-8")
        # Written last: an environment without it is one whose build never finished.
        fingerprint.write_text(wanted)
    # Copied, not linked: on Linux uv links an install to its cache by default,
    # so a write into the installed Towel would change the cached wheel's files
    # and every later reinstall of the candidate would bring the write back.
    _install(
        python,
        log,
        "--no-deps",
        "--link-mode",
        "copy",
        "--reinstall-package",
        candidate.distribution,
        str(candidate.wheel),
    )
    probe = _verified(python, candidate, list(provenance))
    verified_choices = _choice_versions(python, provenance, probe.versions)
    if verified_choices != provenance:
        raise EnvironmentFailure(f"a selected tool changed while installing into {env_dir}")
    tools: Dict[str, Tool] = {}
    for name, choice in provenance.items():
        version = probe.versions.get(name)
        if version is None:
            raise EnvironmentFailure(f"{name} is not installed in {env_dir}")
        tools[name] = Tool(name, version, choice.source, choice.overridden)
    if distribution == _canonical(candidate.distribution):
        # One of Towel's own checkouts: its distribution is the candidate's, and the
        # candidate now holds it, so the checkout is not installed.
        distribution = None
    return ProjectEnvironment(
        python,
        distribution,
        Environment(
            probe.python,
            candidate.version,
            tuple(tools[requirement_name(r)] for r in candidate.types_requirements),
            tuple(tools[requirement_name(r)] for r in candidate.format_requirements),
            str(source) if distribution is not None else "",
            typing,
        ),
    )


def install_from(
    installed: ProjectEnvironment,
    distribution: str,
    tree: Path,
    candidate: Candidate,
    log: Path,
) -> Environment:
    """Point the project's editable install at ``tree``; the candidate must be untouched."""
    moved = _install_editable(installed.python, tree, log, dependencies=False)
    if moved != distribution:
        raise EnvironmentFailure(f"{tree} installed as {moved}, not as {distribution}")
    record = installed.record
    _verified(
        installed.python, candidate, [tool.name for tool in (*record.checkers, *record.formatters)]
    )
    return dataclasses.replace(installed.record, installed_from=str(tree))


@contextlib.contextmanager
def original_installed(installed: Path, original: Path, aside: Path) -> Iterator[None]:
    """Hold the original package where the project is installed from, while the original runs.

    The editable install names the tree Towel refactored, which holds Towel's output
    once it is adopted. A test that imports the project other than through
    ``PYTHONPATH`` -- a subprocess started in another directory, or given an
    environment of its own -- gets that installed copy. A retest of the original would
    therefore run Towel's output in exactly those tests, and a regression there would
    fail on both sides and pass as a flaky difference. Towel's output is set aside,
    not copied, and put back however the run ends.
    """
    os.rename(installed, aside)
    try:
        if original.is_dir():
            shutil.copytree(original, installed, symlinks=True)
        else:
            shutil.copy2(original, installed)
        yield
    finally:
        if installed.is_dir() and not installed.is_symlink():
            shutil.rmtree(installed)
        elif installed.is_symlink() or installed.exists():
            installed.unlink()
        os.rename(aside, installed)


def changed(ready: Path, package: str) -> Tuple[int, str]:
    """Count affected package paths, failing if Git cannot observe them."""
    status = subprocess.run(
        [
            "git",
            "-c",
            "status.renames=false",
            "-C",
            str(ready),
            "status",
            "--porcelain=v1",
            "-z",
            "--untracked-files=all",
            "--",
            package,
        ],
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    ).stdout
    count = sum(bool(record) for record in status.split("\0"))
    stat = (
        subprocess.run(
            ["git", "-C", str(ready), "diff", "--stat", "--", package],
            capture_output=True,
            text=True,
            check=True,
            timeout=60,
        )
        .stdout.strip()
        .splitlines()
    )
    return count, stat[-1] if stat else ""


def source_revision(source: Path) -> Tuple[Optional[str], Optional[str]]:
    """Observe the actual source checkout, or explicitly identify an archive."""
    source = source.resolve(strict=True)
    if not any((parent / ".git").exists() for parent in (source, *source.parents)):
        return None, None
    commit = subprocess.run(
        ["git", "-C", str(source), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    ).stdout.strip()
    dirty = subprocess.run(
        ["git", "-C", str(source), "status", "--porcelain"],
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    ).stdout.strip()
    return commit, dirty


def _pytest_arguments_start(command: Sequence[str]) -> Optional[int]:
    """Where pytest's arguments start, including when uv supplies its interpreter."""
    start = 0
    if tuple(command[:2]) == ("uv", "run"):
        # Recognize only long options with attached values before an explicit
        # command separator. A program launched by uv can have its own `--`.
        if "--" not in command:
            return None
        start = command.index("--") + 1
        if any(not part.startswith("--") for part in command[2 : start - 1]):
            return None
    if start == len(command):
        return None
    executable = Path(command[start]).name
    if executable in {"pytest", "py.test"}:
        return start + 1
    if re.fullmatch(r"python(?:\d+(?:\.\d+)*)?", executable) and tuple(
        command[start + 1 : start + 3]
    ) == ("-m", "pytest"):
        return start + 3
    return None


def _pytest_plugins(arguments: Sequence[str]) -> Tuple[str, ...]:
    """Plugin arguments in pytest's pre-parser order, including after ``--``."""
    remaining = iter(arguments)
    plugins: List[str] = []
    for argument in remaining:
        if argument == "-p":
            plugin = next(remaining, None)
            if plugin is None:
                break
        elif argument.startswith("-p"):
            plugin = argument[2:]
        else:
            continue
        plugins.append(plugin.strip())
    return tuple(plugins)


def _prepare_test_command(command: Sequence[str]) -> List[str]:
    """Request complete pytest reporting and fresh consumer cache state.

    Keep the cache fixture and the project's cache directory available, but
    clear managed values/directories before every baseline, after and retry.
    Explicit plugin disables stay disabled. Pytest's plugin pre-parser also
    reads arguments after ``--``, though new flags belong before it. Other
    runners remain unchanged and still need recognizable outcomes.
    """
    prepared = list(command)
    start = _pytest_arguments_start(command)
    if start is None:
        return prepared
    end = prepared.index("--", start) if "--" in prepared[start:] else len(prepared)
    disabled = False
    for plugin in _pytest_plugins(prepared[start:]):
        if plugin in {"cacheprovider", "no:cacheprovider"}:
            disabled = plugin == "no:cacheprovider"
    reset = [] if disabled or "--cache-clear" in prepared[start:end] else ["--cache-clear"]
    reporting = ["--verbosity=0", "-ra"]
    if prepared[max(start, end - len(reporting)) : end] == reporting:
        prepared[end - len(reporting) : end - len(reporting)] = reset
    else:
        prepared[end:end] = [*reset, *reporting]
    return prepared


_CROSS_MODULE_OPTION = re.compile(rf"(?<![\w-]){re.escape(CROSS_MODULE_FLAG)}(?![\w-])")


_STRICT_OPTION = re.compile(rf"(?<![\w-]){re.escape(STRICT_FLAG)}(?![\w-])")


@dataclasses.dataclass(frozen=True)
class DryOptions:
    """Which of the options the corpus passes this ``towel dry`` takes."""

    cross_module: bool
    """``--cross-module``; a Towel without it extracts across modules by default."""
    strict: bool
    """``--strict``; a Towel without it is older than 2.0 and has only strict mode."""


def dry_options(towel: Path, cwd: Path, env: Mapping[str, str]) -> DryOptions:
    """What this ``towel dry`` takes, by its own help, run where and as the refactor runs."""
    try:

        completed = subprocess.run(
            [str(towel), "dry", "--help"],
            cwd=cwd,
            env=dict(env),
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
    except OSError as error:
        raise EnvironmentFailure(f"{towel} could not be started: {error}") from error
    if completed.returncode != 0:
        raise EnvironmentFailure(
            f"{towel} dry --help failed (exit {completed.returncode}): {completed.stderr[-300:]}"
        )
    return DryOptions(
        cross_module=_CROSS_MODULE_OPTION.search(completed.stdout) is not None,
        strict=_STRICT_OPTION.search(completed.stdout) is not None,
    )


def mode_arguments(mode: TowelMode, accepted: bool) -> Tuple[str, ...]:
    """The refactor's mode option, explicit both ways so a project's ``[tool.towel]`` cannot pick.

    A Towel without ``--strict`` is older than 2.0 and strict already; asking it
    for relaxed mode is an error, not a run in a mode nobody asked for.
    """
    if not accepted:
        if mode == "relaxed":
            raise EnvironmentFailure(
                f"the Towel under test has no {STRICT_FLAG} option, so no relaxed mode: "
                f"run the corpus with {STRICT_FLAG}"
            )
        return ()
    return (STRICT_FLAG,) if mode == "strict" else ("--no-strict",)


def cross_module_arguments(project: Project, accepted: bool) -> Tuple[Tuple[str, ...], CrossModule]:
    """The refactor's cross-module arguments, and the record of what they amount to.

    Cross-module extraction is opt-in where Towel has ``--cross-module``, so the corpus
    passes it to every project that does not give a reason to go without. A Towel
    without the option extracts across modules by default, so there the flag is left
    out to the same effect -- and then a manifest's opt-out cannot be honoured either,
    which the record says rather than claiming it off.
    """
    default = (
        f"the Towel under test has no {CROSS_MODULE_FLAG} option and extracts across modules "
        "by default"
    )
    if project.cross_module:
        if accepted:
            return (CROSS_MODULE_FLAG,), CrossModule(True, True, f"{CROSS_MODULE_FLAG} passed")
        return (), CrossModule(True, True, default)
    if accepted:
        return (), CrossModule(False, False, project.cross_module_reason)
    not_applied = f"the manifest turns it off ({project.cross_module_reason}), but {default}"
    return (), CrossModule(False, True, not_applied)


def _setup_failed(result: Result, error: Exception) -> Result:
    """Record that the project's clone or environment could not be made what it must be."""
    result.verdict = "SETUP_ERROR"
    said = error.stderr if isinstance(error, subprocess.CalledProcessError) else None
    if isinstance(said, bytes):
        said = said.decode("utf-8", "replace")
    result.detail = (said or str(error))[-500:]
    return result


def prepare_installed_project(
    project: Project, python: Path, source: Path, env: Dict[str, str], timeout: int, log: Path
) -> Preparation:
    """Run explicit preparation with the installed project's interpreter, without a shell."""
    command = tuple(part.replace("{python}", str(python)) for part in project.post_install)
    header = f"command: {json.dumps(command)}\n"
    start = time.monotonic()
    try:
        phase = run(command, source, env, timeout, log, header=header)
    except OSError as error:
        # The phase never spawned, but still needs an explicit failed receipt and log.
        message = f"could not start post-install preparation: {error}"
        log.write_text(header + message + "\n", encoding="utf-8")
        phase = Phase(127, time.monotonic() - start, message, str(log), cwd=str(source))
    return Preparation(command, phase)


def check_project(
    project: Project,
    work: Path,
    candidate: Candidate,
    timeout: int,
    no_types: bool = False,
    mode: TowelMode = "relaxed",
) -> Result:
    # A project may carry its own per-phase budget when it is far larger
    # than the rest of the corpus (networkx: 198k lines with its tests).
    timeout = project.timeout or timeout
    logs = work / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    source = work / project.name
    setup_log = logs / f"{project.name}-environment.log"
    result = Result(
        project.name,
        "PENDING",
        typing_mode="no-types" if no_types else "default",
        towel_mode=mode,
    )
    try:
        result.commit = clone(project, source, logs)
        installed = environment(project, work, source, candidate, setup_log)
    except (subprocess.CalledProcessError, EnvironmentFailure) as error:
        return _setup_failed(result, error)
    result.environment = installed.record
    python = installed.python
    test = _prepare_test_command([part.format(python=python) for part in project.test])
    env = base_env(project.pythonpath, python.parent)
    if project.post_install:
        result.post_install = prepare_installed_project(
            project, python, source, env, timeout, logs / f"{project.name}-post-install.log"
        )
        if result.post_install.phase.returncode != 0:
            return _setup_failed(
                result,
                EnvironmentFailure(
                    f"post-install preparation failed (exit {result.post_install.phase.returncode}): "
                    f"{result.post_install.phase.summary}; log: {result.post_install.phase.log}"
                ),
            )
    result.baseline = run(test, source, env, timeout, logs / f"{project.name}-before.log")
    baseline_outcome = _completed_test_run(result.baseline, project.failure_exit_codes)
    if baseline_outcome is None:
        result.verdict = "BASELINE_ERROR"
        result.detail = (
            f"incomplete test run (exit {result.baseline.returncode}): {result.baseline.summary}"
        )
        return result
    ready = work / f"{project.name}-ready"
    if ready.exists():
        shutil.rmtree(ready)
    shutil.copytree(source, ready, symlinks=True)
    if installed.distribution is not None:
        # Towel refactors this copy, so this is where the project is installed from
        # while it does, as a developer's own checkout is: Towel's import model counts
        # an installed copy anywhere else as a second provider of the project's names.
        # The run after tests the adopted output here too, installed copy included.
        try:
            result.environment = install_from(
                installed, installed.distribution, ready, candidate, setup_log
            )
        except (subprocess.CalledProcessError, EnvironmentFailure) as error:
            return _setup_failed(result, error)
    # Towel runs as its user runs it: the environment's own ``towel`` from the
    # project root, with nothing on PYTHONPATH, so the checkers it starts see the
    # project's dependencies and its import model sees the project's installation.
    towel = python.parent / "towel"
    towel_env = {name: value for name, value in env.items() if name != "PYTHONPATH"}
    # Keep Towel's logs plain without overriding the consumer's colour behavior.
    # For example, NO_COLOR takes precedence over Sphinx tests' FORCE_COLOR.
    towel_env.update(TERM="dumb", NO_COLOR="1", PY_COLORS="0")
    # Each refactor may fork workers for a large analysis; with several
    # projects in flight the caller caps that through TOWEL_WORKERS.
    if "TOWEL_WORKERS" in os.environ:
        towel_env["TOWEL_WORKERS"] = os.environ["TOWEL_WORKERS"]
    try:
        options = dry_options(towel, ready, towel_env)
        mode_argument = mode_arguments(mode, options.strict)
    except (EnvironmentFailure, subprocess.TimeoutExpired) as error:
        return _setup_failed(result, error)
    cross_module, result.cross_module = cross_module_arguments(project, options.cross_module)
    # Refactor OUT OF PLACE to a differently named directory, then adopt the
    # cleaned copy back over the package. This mirrors the documented workflow
    # ("write to a new directory, diff, then adopt") and exercises import paths
    # that survive relocation, which an in-place refactor cannot check.
    # The output goes in a directory of its own, never directly under ``work``.
    # Towel writes its recovery journal to the common parent of the files a
    # transaction changes, and refuses to start while a journal that may cover
    # its targets is pending. For a one-module project the single output file
    # sits directly in its parent, so a shared parent would put that journal at
    # an ancestor of every other project's files and make concurrent projects
    # refuse each other (peewee's journal once stopped astroid at --workers 4).
    # One directory per project means no project's output shares a parent with
    # another's, whatever its shape.
    cleaned_root = work / f"{project.name}-out"
    if cleaned_root.exists():
        shutil.rmtree(cleaned_root)
    cleaned_root.mkdir(parents=True)
    cleaned = cleaned_root / f"{project.name}-cleaned"

    def refactor(without_types: bool, log_name: str, mode_argument: Tuple[str, ...]) -> Phase:
        if cleaned_root.exists():
            shutil.rmtree(cleaned_root)
        cleaned_root.mkdir(parents=True)
        return run(
            [
                str(towel),
                "dry",
                project.package,
                str(cleaned),
                "--no-interactive",
                "--progress",
                "none",
                *cross_module,
                *mode_argument,
                *(["--no-types"] if without_types else []),
                *(argument for name in project.exclude for argument in ("--exclude", name)),
            ],
            ready,
            towel_env,
            timeout,
            logs / log_name,
        )

    log_name = f"{project.name}-refactor.log"
    result.refactor = refactor(no_types, log_name, mode_argument)
    if not no_types:
        # A project whose check already reports errors is refactored with
        # types all the same, each change compared with those errors; what the
        # run said about them is kept whatever the attempt's outcome.
        result.pre_existing = _pre_existing_errors(logs / log_name)
        result.unchecked = _unchecked_code(logs / log_name)
    if result.refactor.returncode > 0 and not result.refactor.timed_out and not no_types:
        # A project whose checker cannot run at all is one Towel declines to
        # verify, which is the documented behaviour and not a defect. The
        # answer it gives its user is to rerun without types, so that is what
        # the corpus does: the refusal is held to its promised wording, and the
        # project then goes through the rest of the run on the untyped path, so
        # its behaviour is still covered by evidence. Both attempts keep their
        # logs; the run's typing mode records which one produced the verdict.
        refused = _refusal(logs / log_name)
        declined = _baseline_refusal(refused)
        if declined is not None:
            malformed = _malformed_refusal(declined, logs / log_name)
            if malformed is not None:
                result.verdict = "REFUSAL_MALFORMED"
                result.detail = malformed
                return result
            result.fallback = declined.kind
            result.detail = declined.summary
            result.typing_mode = "no-types"
            log_name = f"{project.name}-refactor-no-types.log"
            result.refactor = refactor(True, log_name, mode_argument)
    if mode == "relaxed":
        result.relaxed_notice = _relaxed_notice(logs / log_name)
    if result.refactor.timed_out:
        result.verdict = "TIMEOUT"
        result.detail = f"refactor exceeded {timeout}s"
        return result
    if result.refactor.returncode < 0:
        result.verdict = "CRASH"
        result.detail = f"refactor terminated by signal {-result.refactor.returncode}"
        return result
    if result.refactor.returncode != 0:
        refused = _refusal(logs / log_name)
        result.verdict = "UNSUPPORTED" if refused else "CRASH"
        result.detail = refused or result.refactor.summary
        if project.expected_refusal is not None:
            # Reviewed as Towel's right answer, but only in exactly the words
            # reviewed: a new problem, or one gone, is news, and so is a crash.
            difference = unexpected_refusal(
                project.expected_refusal, result.refactor, python.parent.parent, work
            )
            if difference is None:
                result.verdict = "REFUSED"
                result.detail = project.expected_refusal.reason
            else:
                result.detail = f"not the expected refusal: {difference}"[:500]
        return result
    package_path = ready / project.package

    def adopt(output: Path) -> None:
        # Replace the package with ``output`` in place. A package directory is
        # swapped wholesale (dropping the non-source helper sidecar the CLI
        # writes for naming); a single-file module is copied over directly.
        if output.is_dir():
            (output / ".towel-helpers.json").unlink(missing_ok=True)
            shutil.rmtree(package_path)
            shutil.copytree(output, package_path, symlinks=True)
        else:
            shutil.copyfile(output, package_path)

    adopt(cleaned)
    result.changed_files, result.diff_stat = changed(ready, project.package)
    if result.changed_files == 0:
        result.verdict = "NO_CHANGE"
        return result

    def checked_strictly() -> StrictCheck:
        """Refactor the original package again in strict mode, adopt that, and test it."""
        original_package = source / project.package
        if original_package.is_dir():
            shutil.rmtree(package_path)
            shutil.copytree(original_package, package_path, symlinks=True)
        else:
            shutil.copyfile(original_package, package_path)
        strict_log = f"{project.name}-strict-refactor.log"
        strict = refactor(
            result.typing_mode == "no-types", strict_log, mode_arguments("strict", options.strict)
        )
        if strict.timed_out or strict.returncode != 0:
            return StrictCheck(
                "REFACTOR_FAILED", strict, detail=_refusal(logs / strict_log) or strict.summary
            )
        adopt(cleaned)
        files, _ = changed(ready, project.package)
        if files == 0:
            return StrictCheck("NO_CHANGE", strict)
        after = run(test, ready, env, timeout, logs / f"{project.name}-strict-after.log")
        outcome = _completed_test_run(after, project.failure_exit_codes)
        if outcome is None:
            return StrictCheck("AFTER_ERROR", strict, after, files, after.summary)
        if outcome == baseline_outcome and phase_failures(after) == before_failed:
            return StrictCheck("PASS", strict, after, files)
        return StrictCheck("BROKEN", strict, after, files, after.summary)

    result.after = run(test, ready, env, timeout, logs / f"{project.name}-after.log")
    after_outcome = _completed_test_run(result.after, project.failure_exit_codes)
    if after_outcome is None:
        result.verdict = "AFTER_ERROR"
        result.detail = (
            f"incomplete test run (exit {result.after.returncode}): {result.after.summary}"
        )
        return result
    before_failed = phase_failures(result.baseline)
    after_failed = phase_failures(result.after)
    if after_outcome == baseline_outcome and before_failed == after_failed:
        result.verdict = "PASS"
        return result
    if after_outcome.collected != baseline_outcome.collected:
        # Retesting a few differing failures cannot account for tests missing
        # from the full run, nor can a named frame/source limitation.
        result.verdict = "BROKEN"
        result.detail = (
            f"test count changed from {baseline_outcome.collected} to {after_outcome.collected}: "
            f"before: {result.baseline.summary} | after: {result.after.summary}"
        )
        if mode == "relaxed":
            # Evidence for the review; a changed test count is never a reviewed assumption.
            result.strict_check = checked_strictly()
        return result
    differing = sorted(before_failed ^ after_failed)
    # A retest runs the original again, and it must find the original wherever the
    # project is installed from (see ``original_installed``).
    original: Callable[[], ContextManager[None]] = (
        functools.partial(
            original_installed, package_path, source / project.package, cleaned_root / "adopted"
        )
        if installed.distribution is not None
        else contextlib.nullcontext
    )
    if differing and _retest_agrees(
        test,
        differing,
        source,
        ready,
        env,
        timeout,
        logs,
        project,
        result.baseline,
        result.after,
        original_installed=original,
    ):
        # Removing earlier tests can hide a deterministic stateful regression.
        # Both isolated and full-suite confirmations must agree.
        result.verdict = "PASS"
        result.detail = f"same full-suite outcome on rerun: {' '.join(differing)[:200]}"
        return result
    unexpected = [
        test for test in differing if not any(pattern in test for pattern in project.known_failures)
    ]
    if project.expect_broken and differing and not unexpected:
        # Every test that differs, in either direction, is one the manifest
        # names; the documented limitation explains the difference (a
        # frame-sensitive assertion may fail before and pass after just as
        # well as the reverse), and nothing else changed.
        result.verdict = "BROKEN_KNOWN"
        result.detail = project.expect_broken
    else:
        result.verdict = "BROKEN"
        result.detail = f"before: {result.baseline.summary} | after: {result.after.summary}"
        if unexpected:
            result.detail = f"{len(unexpected)} unexpected: {' '.join(unexpected)[:200]}"
    if result.verdict == "BROKEN" and mode == "relaxed":
        # Relaxed mode changed a test. That is a defect unless review traced it to
        # one of relaxed mode's assumptions, and strict mode, which makes none of
        # them, leaves the suite as it was; this run shows the second either way.
        result.strict_check = checked_strictly()
        reviewed = project.relaxed_assumption
        if (
            reviewed is not None
            and differing
            and all(any(pattern in test for pattern in reviewed.tests) for test in differing)
            and result.strict_check.verdict in {"PASS", "NO_CHANGE"}
        ):
            result.verdict = "RELAXED_ASSUMPTION"
            result.detail = f"{reviewed.assumption}: {reviewed.reason}"
    return result


_OPTIONS_WITH_VALUES = {
    "-o",
    "-p",
    "-k",
    "-m",
    "-c",
    "-W",
    "-r",
    "--tb",
    "--rootdir",
    "--verbosity",
    "--override-ini",
    "--ignore",
    "--ignore-glob",
    "--deselect",
    "--maxfail",
    "--confcutdir",
    "--basetemp",
    "--junitxml",
    "--junit-xml",
    "--import-mode",
    "--assert",
    "--capture",
    "--color",
    "--durations",
    "--durations-min",
}
_OPTIONS_WITHOUT_VALUES = {
    "--cache-clear",
    "--verbose",
    "--quiet",
    "--disable-warnings",
    "--disable-pytest-warnings",
    "--no-header",
    "--no-summary",
    "--strict-markers",
    "--strict-config",
    "--continue-on-collection-errors",
}


def _retest_command(test: Sequence[str], test_ids: Sequence[str]) -> Optional[List[str]]:
    """The project's test command narrowed to the given node ids.

    Remove positional selectors wherever they appear. Preserve known options
    and their values, and decline ambiguous plugin options instead of guessing
    whether the following token is a value or another selector.
    """
    start = _pytest_arguments_start(test)
    if start is None:
        return None
    command = list(test[:start])
    index = start
    separator = False
    while index < len(test):
        argument = test[index]
        if argument == "--":
            separator = True
            break
        if argument in _OPTIONS_WITH_VALUES:
            if index + 1 == len(test):
                return None
            command.extend(test[index : index + 2])
            index += 2
            continue
        if argument.startswith("-"):
            attached = argument.startswith("--") and "=" in argument
            short_value = argument[:2] in _OPTIONS_WITH_VALUES and len(argument) > 2
            if not (
                attached
                or short_value
                or argument in _OPTIONS_WITHOUT_VALUES
                or re.fullmatch(r"-[qvsx]+", argument)
            ):
                return None
            command.append(argument)
        index += 1
    if command[-2:] == ["--verbosity=0", "-ra"]:
        del command[-2:]
    elif command[-1:] == ["-ra"]:
        command.pop()
    if separator or any(identity.startswith("-") for identity in test_ids):
        command.append("--")
    narrowed = [*command, *test_ids]
    # Positional selectors can also act as plugin arguments in pytest's
    # pre-parser. Narrowing must not change the consumer's plugin context.
    if _pytest_plugins(test[start:]) != _pytest_plugins(narrowed[start:]):
        return None
    return _prepare_test_command(narrowed)


def _retest_agrees(
    test: Sequence[str],
    test_ids: Sequence[str],
    source: Path,
    ready: Path,
    env: Dict[str, str],
    timeout: int,
    logs: Path,
    project: Project,
    initial_before: Phase,
    initial_after: Phase,
    original_installed: Callable[[], ContextManager[None]] = contextlib.nullcontext,
) -> bool:
    """Confirm a difference disappears both alone and in its original suite.

    Each run of the original is made inside ``original_installed``, which holds the
    original package wherever the project is installed from (see ``original_installed``
    at module level); a project that is not installed needs nothing.
    """
    if _pytest_arguments_start(test) is None or any(
        test_id.startswith("unittest:") for test_id in test_ids
    ):
        # unittest (including custom runners) does not accept pytest node ids
        # or options. Preserve the observed difference instead of guessing.
        return False
    command = _retest_command(test, _in_tree(test_ids, source))
    after_command = _retest_command(test, _in_tree(test_ids, ready))
    if command is None or after_command is None:
        return False
    initial_before_outcome = _completed_test_run(initial_before, project.failure_exit_codes)
    initial_after_outcome = _completed_test_run(initial_after, project.failure_exit_codes)
    if (
        initial_before_outcome is None
        or initial_after_outcome is None
        or initial_before_outcome.collected != initial_after_outcome.collected
    ):
        return False
    with original_installed():
        before = run(command, source, env, timeout, logs / f"{project.name}-retest-before.log")
    after = run(after_command, ready, env, timeout, logs / f"{project.name}-retest-after.log")
    evidence = RetestEvidence(
        tuple(command),
        tuple(test_ids),
        project.failure_exit_codes,
        before,
        after,
        after_command=tuple(after_command),
    )
    (logs / f"{project.name}-retest.json").write_text(
        json.dumps(dataclasses.asdict(evidence), indent=2) + "\n", encoding="utf-8"
    )
    before_outcome = _completed_test_run(before, project.failure_exit_codes)
    after_outcome = _completed_test_run(after, project.failure_exit_codes)
    if (
        before_outcome is None
        or before_outcome != after_outcome
        or before_outcome.collected != len(set(test_ids))
    ):
        return False
    before_failed = phase_failures(before)
    if before_failed != phase_failures(after) or not before_failed <= set(test_ids):
        return False
    full_command = _prepare_test_command(test)
    with original_installed():
        full_before = run(
            full_command, source, env, timeout, logs / f"{project.name}-retest-full-before.log"
        )
    full_after = run(
        full_command, ready, env, timeout, logs / f"{project.name}-retest-full-after.log"
    )
    evidence = dataclasses.replace(
        evidence,
        full=FullRetestEvidence(
            tuple(full_command), initial_before, initial_after, full_before, full_after
        ),
    )
    (logs / f"{project.name}-retest.json").write_text(
        json.dumps(dataclasses.asdict(evidence), indent=2) + "\n", encoding="utf-8"
    )
    full_before_outcome = _completed_test_run(full_before, project.failure_exit_codes)
    full_after_outcome = _completed_test_run(full_after, project.failure_exit_codes)
    return (
        full_before_outcome is not None
        and full_before_outcome == full_after_outcome
        and full_before_outcome.collected == initial_before_outcome.collected
        and phase_failures(full_before) == phase_failures(full_after)
    )


REFUSAL = re.compile(
    # The first is a Towel from before its baseline became differential, which
    # refused a project whose check reported errors; it is reported as such,
    # not retried, since no Towel under test refuses for that any more.
    r"^Error: (Original project check reported [1-9]\d* type error\(s\):|"
    r"Original project type check failed: .*|"
    r"Unsupported build backend .*|.*cannot infer safe imports.*)$",
    re.M,
)

CHECKER_FAILED = re.compile(r"^Original project type check failed: (.+)$")
# Accept the current explanation and archived logs from before the 2.0 wording.
REMEDY = re.compile(r"(?:rerun with|To proceed without type verification, use) --no-types\b")
PRE_EXISTING = re.compile(
    r"^The original project's type check reports (\d+) error\(s\) in (\d+) file\(s\)\.", re.M
)
NAMES_ANY = re.compile(
    # The wording before and after imports were also asked about directly.
    r"^(?:Warning: )?(?:warning: )?(\d+) (?:of these error\(s\)|import\(s\) or error\(s\)) leave a name the "
    r"checker cannot type",
    re.M,
)
NAMES_ANY_FILES = re.compile(
    r"^(?:No change to these|Changes involving annotations in these) (\d+) file\(s\) "
    r"(?:is attempted|are declined)",
    re.M,
)


def _counted_reason(reason: str) -> "re.Pattern[str]":
    """How a run's closing count of ``reason`` reads.

    Since Towel 2.0 each reason is a line of its own, ``  N  <sentence> [reason]``;
    before, ``reason N`` in a comma-separated list. The count is whichever group matched.
    """
    quoted = re.escape(reason)
    return re.compile(rf"^ *(\d+)  .*\[{quoted}\]$|{quoted} (\d+)", re.M)


def _count_of(found: "Optional[re.Match[str]]") -> int:
    return int(found.group(1) or found.group(2)) if found else 0


UNVERIFIABLE = _counted_reason("not verifiable: its file holds a name the type checker cannot type")
UNLOOKED = re.compile(
    r"^(?:Warning: )?(?:warning: )?the type checker does not look at (\d+) region\(s\)", re.M
)
UNLOOKED_DECLINED = _counted_reason(
    "not verifiable: the type checker does not look at the code it changes"
)


def _refusal(log_path: Path) -> str:
    """The engine's own refusal message when it declined the project up front."""
    try:
        text = log_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    match = REFUSAL.search(text)
    return match.group(1) if match else ""


@dataclasses.dataclass(frozen=True)
class BaselineRefusal:
    """A refusal to verify, because the project's own sources do not check."""

    kind: str
    summary: str


def _relaxed_notice(log_path: Path) -> str:
    """The notice a relaxed refactor printed about code leaning on its assumptions, or ``""``."""
    try:
        text = log_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    match = RELAXED_NOTICE.search(text)
    return match.group(0)[:1000] if match else ""


def _baseline_refusal(refused: str) -> Optional[BaselineRefusal]:
    """Whether this refusal is because the project's checker could not run, and why.

    It is the only refusal about the type baseline there is: a project whose
    check reports errors is refactored against them (``_pre_existing_errors``).
    """
    failed = CHECKER_FAILED.match(refused)
    if failed is not None:
        return BaselineRefusal("checker-failed", failed.group(1)[:200])
    return None


def _malformed_refusal(declined: BaselineRefusal, log_path: Path) -> Optional[str]:
    """What the refusal failed to tell its reader, or ``None`` when it told them everything.

    A refusal is the only thing a user of an unchecked project ever sees, so the
    corpus holds it to its promise: name the way forward. Asserting it here
    means every project in the corpus that trips it is a test of the wording.
    """
    text = log_path.read_text(encoding="utf-8", errors="replace")
    if REMEDY.search(text) is None:
        return "refusal did not name the way forward (how to proceed with --no-types absent)"
    return None


REPORTED_ERROR_EXIT = 1
"""The CLI's exit status for an error it reports, as it reports every refusal."""
TRACEBACK = "Traceback (most recent call last):"


def written_as_expected(text: str, environment: Path, work: Path) -> str:
    """``text`` with this run's paths written as an expected refusal writes them.

    The project environment's site-packages becomes :data:`SITE_PACKAGES`,
    whatever the interpreter's version, and the rest of the work directory
    :data:`WORK`. Each path is matched as given and resolved, longest first,
    since Towel reports resolved paths and ``/tmp`` is a link on some systems.
    """
    for root in sorted({str(environment), str(environment.resolve())}, key=len, reverse=True):
        text = re.sub(
            re.escape(root) + r"/lib/python\d+\.\d+/site-packages", lambda _: SITE_PACKAGES, text
        )
    for root in sorted({str(work), str(work.resolve())}, key=len, reverse=True):
        text = text.replace(root, WORK)
    return text


def listed_problems(text: str) -> Optional[Tuple[str, ...]]:
    """The problems a refusal lists: the indented lines right after its ``Error:`` line.

    ``None`` when the output reports no error at all.
    """
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if line.startswith("Error: "):
            listed = itertools.takewhile(
                lambda following: following.startswith("  "), lines[index + 1 :]
            )
            return tuple(problem.strip() for problem in listed)
    return None


def unexpected_refusal(
    expected: ExpectedRefusal, refactor: Phase, environment: Path, work: Path
) -> Optional[str]:
    """How a failed refactor differs from the refusal the manifest expects; ``None`` if it is that one."""
    if refactor.timed_out or refactor.returncode != REPORTED_ERROR_EXIT:
        return f"exit {refactor.returncode}, where a refusal exits {REPORTED_ERROR_EXIT}"
    text = Path(refactor.log).read_text(encoding="utf-8", errors="replace")
    if TRACEBACK in text:
        return "it printed a traceback"
    listed = listed_problems(written_as_expected(text, environment, work))
    if listed is None:
        return "it reported no error"
    unexpected = [problem for problem in listed if problem not in expected.problems]
    missing = [problem for problem in expected.problems if problem not in listed]
    if not unexpected and not missing:
        return None
    return "; ".join(
        [f"also lists: {' | '.join(unexpected)}"] * bool(unexpected)
        + [f"no longer lists: {' | '.join(missing)}"] * bool(missing)
    )


def _unchecked_code(log_path: Path) -> Optional[UncheckedCode]:
    """What a typed refactor reported about code the checker does not look at; ``None`` if none."""
    try:
        text = log_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    regions = UNLOOKED.search(text)
    declined = UNLOOKED_DECLINED.search(text)
    if regions is None and declined is None:
        return None
    return UncheckedCode(
        regions=int(regions.group(1)) if regions else 0,
        declined_proposals=_count_of(declined),
    )


def _pre_existing_errors(log_path: Path) -> Optional[PreExistingErrors]:
    """What a typed refactor reported about original errors and untyped imports.

    ``None`` when it reported none: a clean check, or a run that never got as
    far as checking.
    """
    try:
        text = log_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    reported = PRE_EXISTING.search(text)
    names_any = NAMES_ANY.search(text)
    if reported is None and names_any is None:
        return None
    declined_files = NAMES_ANY_FILES.search(text)
    declined_proposals = UNVERIFIABLE.search(text)
    return PreExistingErrors(
        errors=int(reported.group(1)) if reported else 0,
        files=int(reported.group(2)) if reported else 0,
        names_any=int(names_any.group(1)) if names_any else 0,
        declined_files=int(declined_files.group(1)) if declined_files else 0,
        declined_proposals=_count_of(declined_proposals),
    )


FAILED_LINE = re.compile(r"^(?:FAILED|ERROR) ([^(].*)$")
UNITTEST_FAILED_LINE = re.compile(r"^(?:FAIL|ERROR|UNEXPECTED SUCCESS): (.+)$")


def _node_id(reported: str) -> str:
    """The node id at the head of a ``FAILED <id> - <message>`` line.

    Splitting at the first " - " is wrong, because a parametrized id can
    contain one: ``test_case[same - before]`` and ``test_case[same - after]``
    both truncate to ``test_case[same``, and two runs failing *different*
    tests then present identical failure sets. The harness compares those sets
    to decide PASS, so a failure Towel introduced could be hidden by a
    pre-existing failure in the same parametrized test.

    A separator inside brackets belongs to the id, so only one outside them
    ends it. pytest writes the id first and the message after, never the
    reverse, so the first such separator is the right one.
    """
    depth = 0
    for index, character in enumerate(reported):
        if character in "[(":
            depth += 1
        elif character in "])":
            depth = max(0, depth - 1)
        elif depth == 0 and reported.startswith(" - ", index):
            return reported[:index].strip()
    return reported.strip()


def _without_tree(identity: str, tree: str) -> str:
    """``identity`` with ``tree``, as given or resolved, written as :data:`TREE`.

    Only a whole path component matches, so the original tree ``.../gunicorn``
    is not found inside the refactored ``.../gunicorn-ready``. Longest first,
    since ``/tmp`` is a link on some systems and either form may be reported.
    """
    if not tree:
        return identity
    for root in sorted({tree, str(Path(tree).resolve())}, key=len, reverse=True):
        identity = re.sub(re.escape(root) + r"(?![^/\s\]\[(),:])", lambda _: TREE, identity)
    return identity


def _in_tree(test_ids: Sequence[str], tree: Path) -> List[str]:
    """The ids as pytest selects them in ``tree``: :data:`TREE` back to its path."""
    return [identity.replace(TREE, str(tree)) for identity in test_ids]


def _failed_test_ids(output: str, tree: str = "") -> Set[str]:
    """Full pytest node ids and unittest failure headers, without diagnostic suffixes.

    With ``tree``, the directory the suite ran in, each id writes that path as
    :data:`TREE`, so runs in different trees can be compared.
    """
    lines = _plain_lines(output)
    # Captured subprocess diagnostics also begin with ERROR:. Recognize each
    # family's complete protocol before treating its headers as identities.
    # Mixed protocols retain diagnostic identities, but _test_outcome refuses
    # to certify completion rather than guessing which suite produced them.
    pytest_run = _pytest_outcome(lines) is not None
    unittest_run = _unittest_outcome(lines) is not None
    identities: Set[str] = set()
    for line in lines:
        pytest_failure = FAILED_LINE.fullmatch(line) if pytest_run else None
        if pytest_failure is not None:
            identities.add(_without_tree(_node_id(pytest_failure[1]), tree))
        unittest_failure = UNITTEST_FAILED_LINE.fullmatch(line) if unittest_run else None
        if unittest_failure is not None:
            identities.add(f"unittest:{_without_tree(unittest_failure[1], tree)}")
    return identities


def failed_tests(log_path: str, tree: str = "") -> Set[str]:
    """Test ids reported as failed or errored by pytest or unittest (see ``_failed_test_ids``)."""
    try:
        text = Path(log_path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return set()
    return _failed_test_ids(text, tree)


def phase_failures(phase: Phase) -> Set[str]:
    """The phase's failed-test ids, with the tree it ran in written as :data:`TREE`."""
    return failed_tests(phase.log, phase.cwd)


def _isolate_worker() -> None:
    """Run in each pool worker: own process group, ended with the harness.

    A worker forked by the pool outlives a killed harness and keeps cloning,
    testing and refactoring in the shared work directory, where a second
    harness then races it (one such race produced a false BROKEN verdict).
    The worker leads its own process group so that, when the harness dies,
    a watchdog thread can end the worker and every subprocess it started.
    """
    os.setsid()
    parent = os.getppid()

    def watch() -> None:
        while os.getppid() == parent:
            time.sleep(1)
        with _PHASE_GROUPS_LOCK:
            groups = list(_PHASE_GROUPS)
        for pgid in groups:
            # Each phase leads its own group, so the worker's group no longer
            # contains them and killing it alone would leave them running.
            try:
                os.killpg(pgid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
        os.killpg(os.getpgrp(), signal.SIGKILL)

    threading.Thread(target=watch, name="harness-parent-watchdog", daemon=True).start()


def _lock_work_directory(work: Path) -> int:
    """Hold an exclusive lock for the run; two harnesses must never share a work directory."""
    handle = os.open(work / ".harness.lock", os.O_RDWR | os.O_CREAT, 0o644)
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise SystemExit(f"another ecosystem check is using {work}; choose a different --work")
    return handle


OPT_IN_FLAG = "--run-untrusted-code"
OPT_IN_ENV = "TOWEL_ECOSYSTEM_RUN_UNTRUSTED"

REFUSAL_MESSAGE = f"""\
refusing to run: this script executes code it does not review.

It clones the public repositories named in the manifest, runs each entry's
`prepare` command, installs the projects and their test dependencies, and runs
their test suites, all with your privileges and your environment. A hijacked or
malicious upstream could do anything you can do from this account.

Run it only on a disposable machine, a container, or an ephemeral CI runner,
and opt in explicitly with {OPT_IN_FLAG} or {OPT_IN_ENV}=1.
"""


def untrusted_code_allowed(flag: bool, environ: Dict[str, str]) -> bool:
    """Whether the caller opted in to executing the manifest's projects."""
    return flag or environ.get(OPT_IN_ENV) == "1"


def print_pins(report_dir: Path) -> int:
    """Print ``name = sha`` for every project in the last run's report.

    Reads only the per-project JSON the harness wrote; nothing is executed. The
    output is the input for refreshing the manifest's ``rev`` fields after the
    new commits have been reviewed.
    """
    reports = sorted(path for path in report_dir.glob("*.json") if path.stem != "summary")
    if not reports:
        print(f"no per-project reports under {report_dir}", file=sys.stderr)
        return 1
    for path in reports:
        entry = json.loads(path.read_text(encoding="utf-8"))
        print(f"{entry['name']} = {entry.get('commit', '')}")
    return 0


def prepare_candidate(towel_src: Path, wheel: Optional[Path], work: Path) -> Candidate:
    """The candidate: the wheel named, or one built from ``towel_src``'s checkout.

    Raises ``ValueError`` when there is no usable wheel, or when the wheel is not
    the source under ``towel_src``, whose commit the report names.
    """
    if wheel is None:
        wheel = build_candidate(towel_src, work / "candidate", work / "logs" / "candidate.log")
    candidate = load_candidate(wheel)
    differences = candidate_differences(candidate, towel_src)
    if differences:
        shown = "; ".join(differences[:5])
        more = f" and {len(differences) - 5} more" if len(differences) > 5 else ""
        raise ValueError(
            f"{candidate.wheel.name} is not the source under {towel_src}: {shown}{more}"
        )
    return candidate


def _tools_cell(tools: Sequence[Tool]) -> str:
    """``mypy 1.20.0 (uv.lock), pyright 1.1.414`` for one cell of the summary."""
    cells = []
    for tool in tools:
        if tool.overridden:
            chosen = f" (over {tool.overridden})"
        elif tool.source in ("towel[types]", "towel[format]"):
            chosen = ""
        else:
            chosen = f" ({tool.source})"
        cells.append(f"{tool.name} {tool.version}{chosen}")
    return ", ".join(cells)


def _typing_cell(typing: TypingDependencies) -> str:
    """``3 of 7 (.pre-commit-config.yaml hook mypy)`` for one row of the summary."""
    if not typing.requirements:
        return "none declared"
    installed = {
        requirement.installed_as
        for requirement in typing.requirements
        if requirement.installed_as and not requirement.skipped
    }
    declared = {requirement.declared for requirement in typing.requirements}
    sources = sorted({requirement.source.split(",")[0] for requirement in typing.requirements})
    return f"{len(installed)} of {len(declared)} ({'; '.join(sources)})"


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--manifest", type=Path, default=REPO / "scripts" / "ecosystem" / "manifest.toml"
    )
    parser.add_argument(
        "--work",
        type=Path,
        default=None,
        help="directory to clone and test in (default: a fresh private temporary directory; "
        "pass one to reuse clones or to read a previous run's report)",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=1,
        help="Concurrent projects (default: 1); each project's tests and checkers share the memory budget",
    )
    parser.add_argument("--only", nargs="*", default=[])
    parser.add_argument("--timeout", type=int, default=1800, help="seconds per phase")
    parser.add_argument(
        "--towel-src",
        type=Path,
        default=REPO / "src",
        help="the Towel source under test, whose commit the report names (default: this "
        "checkout's src)",
    )
    parser.add_argument(
        "--towel-wheel",
        type=Path,
        default=None,
        help="the candidate wheel, or a directory holding only it, installed into every "
        "project's environment; it must be the source under --towel-src (default: build "
        "one from the checkout that holds --towel-src)",
    )
    parser.add_argument(
        "--no-types",
        action="store_true",
        help="disable Towel type inference/checking for every project in this corpus; "
        "default: retain Towel's type policy, and rerun without types only those "
        "projects Towel declines to verify, which the report names",
    )
    parser.add_argument(
        STRICT_FLAG,
        action="store_true",
        help="refactor every project in strict mode; default: relaxed mode, which users get, "
        "and a strict refactor and suite of each project whose tests relaxed mode changed",
    )
    parser.add_argument(
        OPT_IN_FLAG,
        action="store_true",
        help=f"acknowledge that the manifest's projects run with your privileges "
        f"(or set {OPT_IN_ENV}=1); use a disposable machine or container",
    )
    parser.add_argument(
        "--print-pins",
        action="store_true",
        help="print `name = commit` from the last run's report under --work and exit; "
        "executes nothing",
    )
    args = parser.parse_args()
    typing_mode: TypingMode = "no-types" if args.no_types else "default"
    towel_mode: TowelMode = "strict" if args.strict else "relaxed"
    if args.print_pins:
        if args.work is None:
            parser.error("--print-pins needs --work, the directory of the run to read")
        return print_pins(args.work / "report")
    if not untrusted_code_allowed(args.run_untrusted_code, dict(os.environ)):
        print(REFUSAL_MESSAGE, file=sys.stderr, end="")
        return 2
    try:
        projects = load_manifest(args.manifest, args.only)
    except ValueError as error:
        parser.error(f"{args.manifest}: {error}")
    missing = set(args.only) - {project.name for project in projects}
    if missing:
        parser.error(f"unknown projects: {', '.join(sorted(missing))}")
    if args.work is None:
        # A shared /tmp path could be pre-created by another local user, who
        # would then own the tree this run clones into and executes from.
        args.work = Path(tempfile.mkdtemp(prefix="towel-ecosystem-"))
        print(f"work directory: {args.work}", flush=True)
    args.work.mkdir(parents=True, exist_ok=True)
    _lock_work_directory(args.work)
    report_dir = args.work / "report"
    report_dir.mkdir(exist_ok=True)
    (args.work / "logs").mkdir(exist_ok=True)
    towel_commit, dirty = source_revision(args.towel_src)
    displayed_commit = towel_commit[:12] if towel_commit else "unavailable (source archive)"
    try:
        candidate = prepare_candidate(args.towel_src, args.towel_wheel, args.work)
    except (OSError, ValueError, zipfile.BadZipFile) as error:
        print(f"refusing to run: no candidate to test: {error}", file=sys.stderr)
        return 2
    print(
        f"ecosystem check: {len(projects)} projects, towel {displayed_commit}, "
        f"candidate {candidate.wheel.name} (sha256 {candidate.sha256[:12]}), "
        f"typing mode: {typing_mode}, Towel mode: {towel_mode}",
        flush=True,
    )
    # Every project runs the candidate wheel, fixed before the first one starts, so
    # a later edit to --towel-src cannot change the subject mid-run. What a dirty
    # tree still changes is the provenance: the wheel holds edits no commit names.
    if dirty is None:
        print(
            "WARNING: Towel source is outside a Git checkout; revision and dirty-state "
            "provenance are unavailable. Retain an independent source manifest.",
            flush=True,
        )
    elif dirty:
        print(
            "WARNING: the Towel checkout under test has uncommitted changes, which the "
            "candidate holds, so the recorded commit does not describe what ran. Prefer a "
            "detached worktree: git worktree add --detach <dir> <commit> and "
            "--towel-src <dir>/src.",
            flush=True,
        )
    results: List[Result] = []
    with concurrent.futures.ProcessPoolExecutor(
        max_workers=args.workers, initializer=_isolate_worker
    ) as pool:
        futures = {
            pool.submit(
                check_project,
                project,
                args.work,
                candidate,
                args.timeout,
                args.no_types,
                towel_mode,
            ): project
            for project in projects
        }
        for future in concurrent.futures.as_completed(futures):
            project = futures[future]
            try:
                result = future.result()
            except Exception as error:  # noqa: BLE001 - report and continue
                # Keep the traceback: a bare ``repr`` of, say, a
                # NotADirectoryError names neither the path nor the call site,
                # which is what made this class of harness bug hard to diagnose.
                result = Result(
                    project.name,
                    "HARNESS_ERROR",
                    detail=f"{error!r}\n{traceback.format_exc()}",
                    typing_mode=typing_mode,
                    towel_mode=towel_mode,
                )
            results.append(result)
            seconds = result.refactor.seconds if result.refactor else 0.0
            detail_line = result.detail.splitlines()[0] if result.detail else ""
            mode = f"[{result.typing_mode}]" if result.fallback else ""
            if result.pre_existing is not None:
                mode += f"[{result.pre_existing.errors} pre-existing]"
            if result.cross_module is not None and not result.cross_module.enabled:
                mode += "[no cross-module]"
            print(
                f"{result.verdict:15} {result.name:18} files={result.changed_files:<3} "
                f"refactor={seconds:6.1f}s {mode}{detail_line[:80]}",
                flush=True,
            )
            (report_dir / f"{result.name}.json").write_text(
                json.dumps(dataclasses.asdict(result), indent=2), encoding="utf-8"
            )
    results.sort(key=lambda item: item.name)
    counts: Dict[str, int] = {}
    for result in results:
        counts[result.verdict] = counts.get(result.verdict, 0) + 1
    fallbacks: Dict[str, int] = {}
    for result in results:
        if result.fallback:
            fallbacks[result.fallback] = fallbacks.get(result.fallback, 0) + 1
    pre_existing = {
        result.name: result.pre_existing for result in results if result.pre_existing is not None
    }
    unchecked = {
        result.name: result.unchecked for result in results if result.unchecked is not None
    }
    cross_module_off = {
        result.name: result.cross_module.reason
        for result in results
        if result.cross_module is not None and not result.cross_module.enabled
    }
    opt_out_not_applied = {
        result.name: result.cross_module.reason
        for result in results
        if result.cross_module is not None
        and result.cross_module.enabled
        and not result.cross_module.requested
    }
    refused = {result.name: result.detail for result in results if result.verdict == "REFUSED"}
    expecting_refusal = {project.name for project in projects if project.expected_refusal}
    refusals_not_seen = {
        result.name: result.verdict
        for result in results
        if result.name in expecting_refusal and result.verdict != "REFUSED"
    }
    relaxed_assumptions = {
        result.name: result.detail for result in results if result.verdict == "RELAXED_ASSUMPTION"
    }
    expecting_assumption = {project.name for project in projects if project.relaxed_assumption}
    assumptions_not_seen = (
        {
            result.name: result.verdict
            for result in results
            if result.name in expecting_assumption and result.verdict != "RELAXED_ASSUMPTION"
        }
        if towel_mode == "relaxed"
        else {}
    )
    strict_checks = {
        result.name: result.strict_check.verdict
        for result in results
        if result.strict_check is not None
    }
    relaxed_notices = {
        result.name: result.relaxed_notice for result in results if result.relaxed_notice
    }
    lines = [
        f"# Ecosystem check — towel `{towel_commit or 'unavailable (source archive)'}`",
        "",
        f"Candidate: `{candidate.wheel.name}` ({candidate.distribution} {candidate.version}, "
        f"sha256 `{candidate.sha256}`), installed into each project's own environment "
        "with the project installed editable from the tree under test. The Checkers "
        "and Formatters columns name the mypy and pyright, and the Black, isort and "
        "ruff, there: `(project)` marks one the project's own requirements installed, "
        "`(uv.lock)`, `(.pre-commit-config.yaml)`, `(requirements.txt)` and the like one "
        "installed at the version that file of the project's pins (a lock file first, "
        "then a pre-commit hook's revision, then a requirements file), "
        "`(over ...)` one whose chosen version failed the extra's requirement and "
        "was replaced as installing the extra replaces it, and the rest came from the "
        "candidate's `types` and `format` extras. Which formatter a project gets is its "
        "configuration's choice, as it is for any user. Typing deps counts the "
        "requirements the project declares for its own type check that were installed, "
        "of those it declares, and where it declares them; each result lists them all.",
        "",
        f"Typing mode requested: `{typing_mode}`. A project whose own check already "
        "reports errors is refactored with types, each change rejected only for an error "
        "it adds, and its row gives the count. One whose checker cannot run at all is "
        "declined by Towel and rerun here without types; its row says so, and its verdict "
        "is evidence about the untyped path only. Runtime test outcomes do not establish "
        "type-checking coverage either way.",
        "",
        f"Towel mode: `{towel_mode}`. A project whose tests relaxed mode changes is BROKEN "
        "unless its manifest entry traces the change to a named assumption of relaxed mode "
        "and a strict refactor of the same tree, run here, leaves its suite as it was: it is "
        "then RELAXED_ASSUMPTION, a project for strict mode.",
        "",
        f"Every refactor extracts across modules ({CROSS_MODULE_FLAG}, or the default of a "
        "Towel without that option) unless its manifest entry turns that off with a "
        "reason; each such project is listed below the table.",
        "",
        "| Project | Commit | Verdict | Typing | Checkers | Formatters | Typing deps "
        "| Changed files | Refactor s | Before | After |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for result in results:
        typing = result.typing_mode + (f" (declined: {result.fallback})" if result.fallback else "")
        if result.pre_existing is not None:
            typing += f" ({result.pre_existing.errors} pre-existing)"
        environment = result.environment
        lines.append(
            f"| {result.name} | `{result.commit[:10]}` | {result.verdict} | {typing} | "
            f"{_tools_cell(environment.checkers if environment else ())} | "
            f"{_tools_cell(environment.formatters if environment else ())} | "
            f"{_typing_cell(environment.typing) if environment else ''} | "
            f"{result.changed_files} | "
            f"{result.refactor.seconds if result.refactor else 0:.0f} | "
            f"{result.baseline.summary if result.baseline else ''} | "
            f"{result.after.summary if result.after else ''} |"
        )
    lines += ["", "Totals: " + ", ".join(f"{key} {value}" for key, value in sorted(counts.items()))]
    if fallbacks:
        lines += [
            "",
            "Declined the typed path and rerun without types: "
            + ", ".join(f"{key} {value}" for key, value in sorted(fallbacks.items())),
        ]
    if pre_existing:
        lines += [
            "",
            "Typed against pre-existing errors (errors, untyped names, "
            "files and proposals declined for it): "
            + "; ".join(
                f"{name} ({found.errors}, {found.names_any}, {found.declined_files}, "
                f"{found.declined_proposals})"
                for name, found in sorted(pre_existing.items())
            ),
        ]
    if unchecked:
        lines += [
            "",
            "Code the type checker does not look at (regions, proposals declined for it): "
            + "; ".join(
                f"{name} ({found.regions}, {found.declined_proposals})"
                for name, found in sorted(unchecked.items())
            ),
        ]
    if refused:
        lines += [
            "",
            "Refused as expected (reviewed in the manifest): "
            + "; ".join(f"{name} ({why})" for name, why in sorted(refused.items())),
        ]
    if refusals_not_seen:
        lines += [
            "",
            "Expected refusals not seen (the manifest expects one; this run gave another verdict): "
            + "; ".join(
                f"{name} ({verdict})" for name, verdict in sorted(refusals_not_seen.items())
            ),
        ]
    if relaxed_assumptions:
        lines += [
            "",
            f"Changed under relaxed mode, reviewed as a project for strict mode "
            f"({len(relaxed_assumptions)}): "
            + "; ".join(
                f"{name} ({why}; relaxed notice: {'yes' if name in relaxed_notices else 'no'})"
                for name, why in sorted(relaxed_assumptions.items())
            ),
        ]
    if assumptions_not_seen:
        lines += [
            "",
            "Reviewed relaxed assumptions not seen (the manifest names one; this run gave "
            "another verdict): "
            + "; ".join(
                f"{name} ({verdict})" for name, verdict in sorted(assumptions_not_seen.items())
            ),
        ]
    if strict_checks:
        lines += [
            "",
            "Strict refactor and suite after relaxed mode changed a test: "
            + "; ".join(f"{name} ({verdict})" for name, verdict in sorted(strict_checks.items())),
        ]
    if towel_mode == "relaxed":
        lines += [
            "",
            f"Relaxed-mode notice printed: {len(relaxed_notices)} project(s)"
            + (": " + ", ".join(sorted(relaxed_notices)) if relaxed_notices else ""),
        ]
    lines += [
        "",
        "Cross-module extraction off: "
        + (
            "; ".join(f"{name} ({why})" for name, why in sorted(cross_module_off.items())) or "none"
        ),
    ]
    if opt_out_not_applied:
        lines += [
            "",
            "Cross-module opt-out not applied: "
            + "; ".join(f"{name} ({why})" for name, why in sorted(opt_out_not_applied.items())),
        ]
    (report_dir / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (report_dir / "summary.json").write_text(
        json.dumps(
            {
                "towel": towel_commit,
                "candidate": {
                    "wheel": candidate.wheel.name,
                    "distribution": candidate.distribution,
                    "version": candidate.version,
                    "sha256": candidate.sha256,
                },
                "typing_mode": typing_mode,
                "towel_mode": towel_mode,
                "counts": counts,
                "declined_typed_path": fallbacks,
                "pre_existing_errors": {
                    name: dataclasses.asdict(found) for name, found in pre_existing.items()
                },
                "unchecked_code": {
                    name: dataclasses.asdict(found) for name, found in unchecked.items()
                },
                "cross_module_off": cross_module_off,
                "cross_module_opt_out_not_applied": opt_out_not_applied,
                "refused_as_expected": refused,
                "expected_refusals_not_seen": refusals_not_seen,
                "relaxed_assumptions": relaxed_assumptions,
                "relaxed_assumptions_not_seen": assumptions_not_seen,
                "strict_checks": strict_checks,
                "relaxed_notices": relaxed_notices,
                "results": [dataclasses.asdict(r) for r in results],
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    print(
        "\n".join(
            line
            for line in lines
            if line.startswith(
                (
                    "Totals:",
                    "Declined",
                    "Typed against",
                    "Code the type",
                    "Cross-module extraction off",
                    "Refused as expected",
                    "Expected refusals not seen",
                    "Changed under relaxed mode",
                    "Reviewed relaxed assumptions not seen",
                    "Strict refactor and suite",
                    "Relaxed-mode notice",
                )
            )
        ),
        flush=True,
    )
    accepted = {"PASS", "NO_CHANGE", "BROKEN_KNOWN", "REFUSED", "RELAXED_ASSUMPTION"}
    return 0 if results and all(result.verdict in accepted for result in results) else 1


if __name__ == "__main__":
    sys.exit(main())
