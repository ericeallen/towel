#!/usr/bin/env python3
# Copyright 2026 Eric Allen
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy at http://www.apache.org/licenses/LICENSE-2.0
# Unless required by law or agreed in writing, software distributed under the
# License is distributed on an "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS
# OF ANY KIND, either express or implied. See the License for the specific
# language governing permissions and limitations under the License.

"""The release gate for corpus failures that predate Towel, with the release verifier unedited.

The verifier refuses every corpus verdict it does not accept by itself. Under the standing rule in
docs/maintainers/RELEASING.md ("Corpus failures that predate Towel"; Eric, 2026-11-29), a release may still
proceed past a failure that arose on a project's unmodified tree before Towel ran, and this gate is the only
way it does. From the bundle's own records it decides, in each mode, which failures predate Towel:

- BASELINE_ERROR: the suite on the unmodified clone did not complete, and Towel never ran there (no
  refactor or after phase, no changed file).
- BROKEN: Towel's refactor completed and changed files; in relaxed mode the strict refactor completed too,
  and either changed nothing (no run after it) or changed files and its suite ran; and every test run the
  records hold (the first run before and after, any isolated or full retest, and in relaxed mode the
  strict check's run) completed within its time with the exit status its tally requires.
  In every before/after pair the test count is the same, the skips are the same, and every test the after
  run lists as failed, errored, xfailed or xpassed the before run lists the same way; and some pair lists
  a test before that it does not list after. So nothing that passed on the unmodified tree fails after
  Towel.

It accepts only records of the shape the harness writes, and reads them with the harness's own parsers;
any field missing or of another type, any timeout whose marks disagree, any verdict or tally word it does
not account for, refuses.

In each mode towel-main must complete its baseline with exit 0 and no test failures or errors,
then give its expected REFUSED verdict. Any failure of that check goes to Eric.
The gate also refuses more than three projects accepted, and a baseline
timeout on a project whose baseline also timed out in the previous release (whose bundle is pinned here
in PREVIOUS, by release). Then it runs the verifier's own main() with exactly the refusals the accepted projects cause
allowed, each in its own mode, each once: the verdict refusal, the harness exit refusal, and for a
baseline that did not complete, the refusals of that one baseline phase.

Run it from a clean checkout of the release commit with the frozen development environment
(`uv sync --frozen --extra dev`):

    uv run --frozen python scripts/gate_pre_towel_failures.py VERSION EVIDENCE --previous PREVIOUS_EVIDENCE

A release this gate has not served yet first adds its row to PREVIOUS, reviewed with the gate.

It prints one line per check, then each accepted project with its reason, which the release notes and
RELEASE_LOG must name, and exits 0 only if every check holds.
"""

from __future__ import annotations

import argparse
from collections import Counter
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
import gzip
import hashlib
import importlib
import inspect
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import tomllib
from types import ModuleType
from typing import Literal

# Run as a script, the gate imports the harness from the checkout it checks, and leaves no bytecode there.
if not __package__:
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts import ecosystem_check as ecosystem  # noqa: E402


@dataclass(frozen=True)
class PinnedRelease:
    """A release's bundle as published, the record of which baselines timed out then."""

    version: str
    sha256: str


# For each release this gate serves, the release before it.
PREVIOUS: Mapping[str, PinnedRelease] = {
    # 2.0.1's bundle as published (campaign commit fefa091).
    "2.0.2": PinnedRelease(
        "2.0.1", "4dd2f2d9986600ed352edb479dd42f38003c6a8812f8833801a4eddee6d38d19"
    ),
}
GATE = "scripts/gate_pre_towel_failures.py"
VERIFIER = "scripts/verify_release_evidence.py"

# Eric, 2026-11-29 (AKB 20261129T1928-3b2z): "towel-main? Our own project? That should not have
# failures even when dogfooding."
EXCLUDED = "towel-main"
MAX_ACCEPTED = 3

Mode = Literal["relaxed", "strict"]
Verdict = Literal["BROKEN", "BASELINE_ERROR"]
MODES: tuple[tuple[Mode, str], ...] = (("relaxed", "corpus"), ("strict", "corpus-strict"))

# The verifier's messages for what an accepted project makes it refuse, word for word.
EXIT_REFUSAL = "Corpus incomplete/resource-killed/exit mismatch"
NO_OUTCOME = "Corpus phase has no completed test outcome"
BASELINE_REFUSALS = (
    NO_OUTCOME,
    "Corpus test failure has an invalid process status",
    "Corpus test tally disagrees with process status",
    "Failed suite has no failed test identities",
)
# Verdicts after which the harness exits 1 and the verifier expects it to; with none, it expects 0.
EXPECTED_EXIT_VERDICTS = frozenset({"CRASH", "UNSUPPORTED"})


def verdict_refusal(project: str, verdict: str) -> str:
    return f"Incomplete or unaccepted corpus verdict: {project}/{verdict}"


class Bundle:
    """A bundle's named records, each read through the sha256 its evidence file declares."""

    def __init__(self, evidence: Path) -> None:
        data = evidence.read_bytes()
        self.sha256 = hashlib.sha256(data).hexdigest()
        self.root = evidence.parent
        value = json.loads(data)
        self.validation_commit = str(value["validation_commit"])
        records = value["records"]
        if not isinstance(records, dict):
            raise TypeError("evidence records are not a JSON object")
        self.refs: dict[str, Mapping[str, object]] = {str(k): v for k, v in records.items()}

    def bytes(self, name: str) -> bytes:
        ref = self.refs[name]
        path = PurePosixPath(str(ref["path"]))
        if path.is_absolute() or ".." in path.parts:
            raise ValueError(f"unsafe record path: {path}")
        data = (self.root / path).read_bytes()
        if hashlib.sha256(data).hexdigest() != ref["sha256"]:
            raise ValueError(f"record hash mismatch: {name}")
        return gzip.decompress(data) if path.name.endswith(".gz") else data

    def json(self, name: str) -> dict[str, object]:
        value = json.loads(self.bytes(name))
        if not isinstance(value, dict):
            raise TypeError(f"record is not a JSON object: {name}")
        return value

    def rows(self, prefix: str) -> dict[str, dict[str, object]]:
        """A corpus run's rows by project, each equal to its per-project record."""
        results = self.json(f"{prefix}-report/summary.json")["results"]
        if not isinstance(results, list) or not all(isinstance(row, dict) for row in results):
            raise TypeError(f"{prefix} results are not a list of objects")
        rows = {str(row["name"]): row for row in results}
        if len(rows) != len(results):
            raise ValueError(f"{prefix} names a project twice")
        if any(self.json(f"{prefix}-report/{name}.json") != row for name, row in rows.items()):
            raise ValueError(f"{prefix} summary rows disagree with the per-project records")
        return rows

    def log(self, prefix: str, phase: Mapping[str, object]) -> str:
        return self.bytes(log_record(prefix, phase)).decode("utf-8", errors="replace")


def log_record(prefix: str, phase: Mapping[str, object]) -> str:
    """The record name of a phase's log, as the verifier derives it."""
    return f"{prefix}-logs/" + PurePosixPath(str(phase["log"])).name


def phase_table(value: object, what: str) -> Mapping[str, object]:
    if not isinstance(value, dict):
        raise TypeError(f"{what} is not a recorded phase")
    return value


# Outcomes of tests that ran; "deselected" and passed subtests are not tests that ran, and neither is a
# failure (the harness's reading drops warnings). Any other word, such as a failed subtest, the gate does
# not account for.
RAN = frozenset({"passed", "failed", "error", "errors", "skipped", "xfailed", "xpassed"})
NOT_RUN = frozenset({"deselected", "subtests passed"})
# The shape of a final tally line, with any words; the harness reads only lines made of words it knows.
TALLY_SHAPE = re.compile(
    r"=* ?\d+ [a-z]+(?: [a-z]+)?(?:, \d+ [a-z]+(?: [a-z]+)?)* in [\d.]+s(?: \([\d:]+\))?(?: =*)?"
)
LISTED = re.compile(r"(FAILED|ERROR|XFAIL|XPASS) (.+)")
LISTED_TALLY = {
    "FAILED": ("failed",),
    "ERROR": ("error", "errors"),
    "XFAIL": ("xfailed",),
    "XPASS": ("xpassed",),
}


@dataclass(frozen=True)
class Suite:
    """A pytest run as the harness reads its log: the final tally and each test its -ra summary lists."""

    counts: Mapping[str, int]
    # (status, node id), with the tree the run was in written as ecosystem.TREE
    listed: frozenset[tuple[str, str]]
    failed: bool  # the tally reports a failure, so the run must exit with a failure code

    @staticmethod
    def parse(log: str, tree: str) -> Suite:
        outcome = ecosystem._test_outcome(log)
        if outcome is None:
            raise ValueError("the harness reads no completed test outcome in the log")
        counts: dict[str, int] = {}
        for item in outcome.summary.split(", "):
            match = ecosystem.PYTEST_TALLY.fullmatch(item)
            if match is None:
                raise ValueError(
                    f"the harness's outcome is not a pytest tally: {outcome.summary!r}"
                )
            counts[match[2]] = counts.get(match[2], 0) + int(match[1])
        unread = sorted(set(counts) - RAN - NOT_RUN)
        if unread:
            raise ValueError(f"the gate does not account for these tally words: {unread}")
        lines = ecosystem._plain_lines(log)
        marker = [i for i, line in enumerate(lines) if "short test summary info" in line]
        if len(marker) > 1:
            raise ValueError("log has more than one short test summary")
        summary = lines[marker[0] + 1 :] if marker else lines
        # The harness skips a tally line with a word it does not know and reads an earlier one, so the
        # summary's one final tally must be the line it read.
        tallies = [line for line in summary if TALLY_SHAPE.fullmatch(line)]
        if [ecosystem._normalize_summary(line) for line in tallies] != [outcome.summary]:
            raise ValueError(
                f"the summary's final tallies {tallies} are not the one the harness reads, "
                f"{outcome.summary!r}"
            )
        # The harness's own reading of a listed id: the whole node id, its tree as a whole path component.
        found = [
            (match[1], ecosystem._without_tree(ecosystem._node_id(match[2]), tree))
            for match in map(LISTED.fullmatch, summary)
            if match is not None
        ]
        listed = frozenset(found)
        # The listing must account for the tally, or a parse that missed lines would compare as equal.
        for status, words in LISTED_TALLY.items():
            if sum(1 for s, _ in found if s == status) != sum(counts.get(w, 0) for w in words):
                raise ValueError(f"the short summary does not account for the tally ({status})")
        if len(listed) != len(found):
            raise ValueError("the short summary lists a test twice")
        return Suite(counts, listed, bool(outcome.returncode))

    @property
    def ran(self) -> int:
        return sum(n for word, n in self.counts.items() if word in RAN)

    @property
    def skipped(self) -> int:
        return self.counts.get("skipped", 0)


@dataclass(frozen=True)
class Acceptance:
    """A corpus failure the records show predates Towel, and why, for the release notes."""

    mode: Mode
    project: str
    verdict: Verdict
    reason: str
    baseline_log: str  # record name of the baseline's log
    timed_out: bool


@dataclass(frozen=True)
class Finding:
    ok: bool
    what: str


def report(finding: Finding, findings: list[Finding]) -> None:
    print(("PASS " if finding.ok else "FAIL ") + finding.what, flush=True)
    findings.append(finding)


@dataclass(frozen=True)
class Assessment:
    accepted: tuple[Acceptance, ...]
    findings: tuple[Finding, ...]
    notes: tuple[str, ...]


def timed_out(phase: Mapping[str, object], log: str) -> bool:
    """Whether the harness ended the phase at its timeout.

    The harness marks a timeout three ways at once: the flag, exit -9, and a TIMEOUT line in the log. A record
    whose marks disagree, or that lacks the flag, is refused. Exit -9 alone is a kill, not a timeout.
    """
    flag = phase.get("timed_out")
    if not isinstance(flag, bool):
        raise TypeError(f"timed_out is {flag!r}, not a bool")
    marked = "TIMEOUT" in (line.strip() for line in log.splitlines())
    if flag != marked or (flag and returncode(phase) != -9):
        raise ValueError(
            f"the timeout marks disagree: timed_out {flag}, exit {phase.get('returncode')}, "
            f"TIMEOUT line {marked}"
        )
    return flag


def returncode(phase: Mapping[str, object]) -> int:
    status = phase.get("returncode")
    if type(status) is not int:
        raise TypeError(f"returncode is {status!r}, not an integer")
    return status


def changed_files(record: Mapping[str, object], what: str) -> int:
    count = record.get("changed_files")
    if type(count) is not int:
        raise TypeError(f"{what}: changed_files is {count!r}, not an integer")
    return count


def towel_ran(bundle: Bundle, prefix: str, phase: Mapping[str, object], what: str) -> None:
    """``phase`` is a refactor that completed: exit 0, within its time, with a log."""
    log = bundle.log(prefix, phase)
    try:
        completed = returncode(phase) == 0 and not timed_out(phase, log) and bool(log.strip())
    except (TypeError, ValueError) as error:
        raise ValueError(f"{what}: {error}") from error
    if not completed:
        raise ValueError(
            f"{what} did not complete (exit {phase.get('returncode')}, timed out "
            f"{phase.get('timed_out')}, log of {len(log.strip())} characters)"
        )


def completed_suite(
    bundle: Bundle, prefix: str, phase: Mapping[str, object], exit_codes: frozenset[int]
) -> Suite:
    """The suite of a test phase that ran to completion, as the verifier's phase_outcome requires it:
    within its time, a tally the harness reads as complete, and an exit status that tally requires (0 for a
    passing suite, one of the project's failure exit codes for a failing one)."""
    log = bundle.log(prefix, phase)
    status = returncode(phase)
    if timed_out(phase, log):
        raise ValueError(f"timed out (exit {status})")
    suite = Suite.parse(log, str(phase.get("cwd")))
    if suite.failed and status not in exit_codes:
        raise ValueError(f"the suite failed with exit {status}, not one of {sorted(exit_codes)}")
    if not suite.failed and status != 0:
        raise ValueError(f"the suite passed with exit {status}")
    return suite


def failure_exit_codes(repo: Path, commit: str) -> dict[str, frozenset[int]]:
    """Each corpus project's exit codes for a failing suite, from the manifest the verifier reads."""
    manifest = tomllib.loads(
        git(repo, "show", f"{commit}:scripts/ecosystem/manifest.toml").decode()
    )
    codes: dict[str, frozenset[int]] = {}
    for project in manifest["project"]:
        allowed = project.get("failure_exit_codes", [1])
        if not isinstance(allowed, list) or not all(
            type(code) is int and code > 0 for code in allowed
        ):
            raise TypeError(f"failure_exit_codes of {project['name']} is {allowed!r}")
        codes[str(project["name"])] = frozenset(allowed)
    return codes


def baseline_of(name: str, row: Mapping[str, object]) -> Mapping[str, object]:
    """The phase run in the unmodified clone with the project's before log."""
    baseline = phase_table(row.get("baseline"), f"{name}'s baseline")
    log = PurePosixPath(str(baseline.get("log"))).name
    if log != f"{name}-before.log":
        raise ValueError(f"the baseline log is {log!r}, not {name}-before.log")
    if PurePosixPath(str(baseline.get("cwd"))).name != name:
        raise ValueError(
            f"the baseline ran outside the unmodified clone in {baseline.get('cwd')!r}"
        )
    return baseline


def predates_baseline_error(
    bundle: Bundle,
    mode: Mode,
    prefix: str,
    name: str,
    row: Mapping[str, object],
    exit_codes: frozenset[int],
) -> Acceptance:
    baseline = baseline_of(name, row)
    log = bundle.log(prefix, baseline)
    problems = [
        what
        for what, holds in (
            ("Towel ran (a refactor phase is recorded)", row.get("refactor") is None),
            ("an after phase is recorded", row.get("after") is None),
            ("files changed", changed_files(row, "the row") == 0),
            ("the baseline log is empty", bool(log.strip())),
        )
        if not holds
    ]
    if problems:
        raise ValueError("; ".join(problems))
    timeout = timed_out(baseline, log)
    seconds = baseline.get("seconds")
    seconds = f"{seconds:,.0f}" if isinstance(seconds, (int, float)) else seconds
    reason = (
        f"baseline timeout on the unmodified tree ({seconds} s); Towel never ran"
        if timeout
        else f"baseline incomplete on the unmodified tree (exit {baseline.get('returncode')}); Towel never ran"
    )
    return Acceptance(mode, name, "BASELINE_ERROR", reason, log_record(prefix, baseline), timeout)


def predates_broken(
    bundle: Bundle,
    mode: Mode,
    prefix: str,
    name: str,
    row: Mapping[str, object],
    exit_codes: frozenset[int],
) -> Acceptance:
    baseline = baseline_of(name, row)
    if changed_files(row, "the row") <= 0:
        raise ValueError(f"Towel changed {row.get('changed_files')} files")
    towel_ran(bundle, prefix, phase_table(row.get("refactor"), "refactor"), "the refactor")
    pairs: list[tuple[str, Mapping[str, object], Mapping[str, object]]] = [
        ("first run", baseline, phase_table(row.get("after"), "after"))
    ]
    retest = f"{prefix}-logs/{name}-retest.json"
    if retest in bundle.refs:
        record = bundle.json(retest)
        pairs.append(
            (
                "isolated retest",
                phase_table(record.get("before"), "retest before"),
                phase_table(record.get("after"), "retest after"),
            )
        )
        if record.get("full") is not None:
            full = phase_table(record.get("full"), "full retest")
            pairs.append(
                (
                    "full retest",
                    phase_table(full.get("before"), "full before"),
                    phase_table(full.get("after"), "full after"),
                )
            )
    # In relaxed mode the harness also refactors the tree strictly and, if that changed it, reruns the
    # suite: a run after Towel too, compared with the same baseline. It records the check for every relaxed
    # BROKEN row.
    if mode == "strict":
        if row.get("strict_check") is not None:
            raise ValueError("a strict-mode row records a strict check")
    else:
        check = phase_table(row.get("strict_check"), "strict check")
        towel_ran(
            bundle,
            prefix,
            phase_table(check.get("refactor"), "strict check refactor"),
            "strict check: the strict refactor",
        )
        # Two shapes are accepted, every field checked: a strict refactor that changed the tree and whose
        # suite ran after it, compared below; or one that completed and changed nothing (NO_CHANGE: zero
        # files by the record's own count, and no run after it). Any other verdict (REFACTOR_FAILED,
        # AFTER_ERROR) or combination refuses.
        verdict = check.get("verdict")
        if verdict == "NO_CHANGE":
            if (
                changed_files(check, "strict check") != 0
                or "after" not in check
                or check["after"] is not None
            ):
                raise ValueError(
                    f"strict check: NO_CHANGE, yet it changed {check.get('changed_files')!r} files "
                    f"and its after is {check.get('after', 'missing')!r}"
                )
        elif verdict in {"PASS", "BROKEN"}:
            if changed_files(check, "strict check") <= 0:
                raise ValueError(f"strict check: {verdict}, yet it changed no file")
            pairs.append(
                ("strict check", baseline, phase_table(check.get("after"), "strict check after"))
            )
        else:
            raise ValueError(f"strict check: {verdict}, not a completed strict refactor")

    def suite(label: str, side: str, phase: Mapping[str, object]) -> Suite:
        try:
            return completed_suite(bundle, prefix, phase, exit_codes)
        except (TypeError, ValueError) as error:
            raise ValueError(f"{label}, {side}: {error}") from error

    only_before: set[tuple[str, str]] = set()
    for label, before_phase, after_phase in pairs:
        before_tree, after_tree = str(before_phase.get("cwd")), str(after_phase.get("cwd"))
        before = suite(label, "before", before_phase)
        after = suite(label, "after", after_phase)
        problems = [
            what
            for what, holds in (
                (
                    f"before ran in {before_tree!r}, not the unmodified clone",
                    PurePosixPath(before_tree).name == name,
                ),
                (
                    f"after ran in {after_tree!r}, not the refactored copy",
                    PurePosixPath(after_tree).name == f"{name}-ready",
                ),
                (f"{before.ran} tests ran before and {after.ran} after", before.ran == after.ran),
                (
                    f"{before.skipped} skipped before and {after.skipped} after",
                    before.skipped == after.skipped,
                ),
                (
                    f"listed only after Towel: {sorted(after.listed - before.listed)}",
                    after.listed <= before.listed,
                ),
            )
            if not holds
        ]
        if problems:
            raise ValueError(f"{label}: " + "; ".join(problems))
        only_before |= before.listed - after.listed
    if not only_before:
        raise ValueError(
            "no recorded run lists a test on the unmodified tree that it does not list after Towel"
        )
    shown = ", ".join(f"{status} {test}" for status, test in sorted(only_before)[:5])
    more = f" and {len(only_before) - 5} more" if len(only_before) > 5 else ""
    reason = f"differs only on the unmodified tree, before Towel ran: {shown}{more}"
    return Acceptance(mode, name, "BROKEN", reason, log_record(prefix, baseline), False)


PREDATES: Mapping[
    str, Callable[[Bundle, Mode, str, str, Mapping[str, object], frozenset[int]], Acceptance]
] = {
    "BASELINE_ERROR": predates_baseline_error,
    "BROKEN": predates_broken,
}


def assess_towel_main(
    bundle: Bundle,
    mode: Mode,
    prefix: str,
    row: Mapping[str, object] | None,
    exit_codes: Mapping[str, frozenset[int]],
) -> Finding:
    """A refusal of the self-refactor qualifies only after a clean baseline in this mode."""
    verdict = row.get("verdict") if row is not None else None
    what = f"{mode} {EXCLUDED} is {verdict}"
    if row is None or verdict != "REFUSED":
        return Finding(False, f"{what}, expected REFUSED")
    try:
        baseline = baseline_of(EXCLUDED, row)
        suite = completed_suite(bundle, prefix, baseline, exit_codes[EXCLUDED])
    except (KeyError, OSError, TypeError, ValueError) as error:
        return Finding(False, f"{what} with an invalid baseline ({error})")
    tally = ", ".join(f"{count} {word}" for word, count in suite.counts.items())
    return Finding(
        not suite.failed, f"{what} after a baseline with {tally} (exit {baseline['returncode']})"
    )


def assess(
    bundle: Bundle,
    previous: Bundle,
    previous_version: str,
    exit_codes: Mapping[str, frozenset[int]],
) -> Assessment:
    """Which corpus failures the standing rule accepts, and every check of it, from the records and each
    project's failure exit codes alone."""
    accepted: list[Acceptance] = []
    findings: list[Finding] = []
    notes: list[str] = []
    previous_rows = {prefix: previous.rows(prefix) for _, prefix in MODES}
    for mode, prefix in MODES:
        rows = bundle.rows(prefix)
        findings.append(assess_towel_main(bundle, mode, prefix, rows.get(EXCLUDED), exit_codes))
        for name, row in sorted(rows.items()):
            verdict = row.get("verdict")
            if name == EXCLUDED or not isinstance(verdict, str) or verdict not in PREDATES:
                continue
            what = f"{mode} {name}/{verdict} predates Towel"
            try:
                acceptance = PREDATES[verdict](bundle, mode, prefix, name, row, exit_codes[name])
            # A record that does not show it leaves the failure to the verifier, which refuses it.
            except Exception as error:
                findings.append(
                    Finding(False, f"{what}: no ({type(error).__name__}: {error}); goes to Eric")
                )
                continue
            findings.append(Finding(True, f"{what}: {acceptance.reason}"))
            accepted.append(acceptance)
            for earlier_prefix, earlier_rows in previous_rows.items():
                earlier = earlier_rows.get(name)
                if earlier is not None and earlier.get("verdict") in PREDATES:
                    notes.append(
                        f"{name} also failed before Towel in {previous_version} ({earlier_prefix}: "
                        f"{earlier.get('verdict')}): file a fix task for it"
                    )
    projects = sorted({a.project for a in accepted})
    findings.append(
        Finding(
            len(projects) <= MAX_ACCEPTED,
            f"{len(projects)} project(s) accepted, at most {MAX_ACCEPTED} without Eric: {projects}",
        )
    )
    for acceptance in accepted:
        if not acceptance.timed_out:
            continue
        repeated = [
            prefix
            for prefix, earlier_rows in previous_rows.items()
            if acceptance.project in earlier_rows
            and isinstance(earlier_rows[acceptance.project].get("baseline"), dict)
            and timed_out(
                (baseline := phase_table(earlier_rows[acceptance.project]["baseline"], "baseline")),
                previous.log(prefix, baseline),
            )
        ]
        findings.append(
            Finding(
                not repeated,
                f"{acceptance.mode} {acceptance.project}'s baseline timeout is not a repeat of {previous_version}'s "
                f"(timed out there in: {repeated or 'none'}); a repeat goes to Eric",
            )
        )
    for mode, prefix in MODES:
        if any(a.mode == mode for a in accepted):
            exit_ = bundle.json(f"{prefix}-exit.json")
            findings.append(
                Finding(
                    exit_.get("status") == 1 and exit_.get("oom_killed") is False,
                    f"{mode} harness exited 1 for its failing verdicts, not killed for memory "
                    f"(status {exit_.get('status')}, oom {exit_.get('oom_killed')})",
                )
            )
    return Assessment(tuple(accepted), tuple(findings), tuple(dict.fromkeys(notes)))


@dataclass(frozen=True)
class Context:
    """Where the verifier is when it refuses: the corpus mode, and the phase log it is reading."""

    mode: str | None = None
    phase_log: str | None = None


@dataclass(frozen=True)
class AllowedRefusal:
    message: str
    mode: Mode
    phase_log: str | None
    required: bool  # seen exactly once; otherwise at most once

    def matches(self, message: str, where: Context) -> bool:
        return (
            message == self.message
            and where.mode == self.mode
            and where.phase_log == self.phase_log
        )


def allowed_refusals(bundle: Bundle, accepted: Sequence[Acceptance]) -> tuple[AllowedRefusal, ...]:
    allowed: list[AllowedRefusal] = []
    for mode, prefix in MODES:
        mine = [a for a in accepted if a.mode == mode]
        if not mine:
            continue
        for acceptance in mine:
            allowed.append(
                AllowedRefusal(
                    verdict_refusal(acceptance.project, acceptance.verdict), mode, None, True
                )
            )
            if acceptance.verdict == "BASELINE_ERROR":
                allowed.extend(
                    AllowedRefusal(m, mode, acceptance.baseline_log, False)
                    for m in BASELINE_REFUSALS
                )
        if not any(
            row.get("verdict") in EXPECTED_EXIT_VERDICTS for row in bundle.rows(prefix).values()
        ):
            allowed.append(AllowedRefusal(EXIT_REFUSAL, mode, None, True))
    return tuple(allowed)


class Ledger:
    """The refusals the gate allows, and how many times the verifier has made each."""

    def __init__(self, allowed: Sequence[AllowedRefusal]) -> None:
        self.allowed = tuple(allowed)
        self.seen: Counter[AllowedRefusal] = Counter()

    def accept(self, message: str, where: Context) -> bool:
        match = next(
            (a for a in self.allowed if a.matches(message, where) and not self.seen[a]), None
        )
        if match is None:
            return False
        self.seen[match] += 1
        print(
            f"     allowed refusal ({where.mode}{', ' + where.phase_log if where.phase_log else ''}): {message}",
            flush=True,
        )
        return True

    def findings(self, accepted: Sequence[Acceptance]) -> tuple[Finding, ...]:
        found = [
            Finding(
                self.seen[a] == 1,
                f"the verifier refused once ({a.mode}): {a.message!r} (seen {self.seen[a]})",
            )
            for a in self.allowed
            if a.required
        ]
        for acceptance in accepted:
            if acceptance.verdict == "BASELINE_ERROR":
                seen = sum(
                    self.seen[a] for a in self.allowed if a.phase_log == acceptance.baseline_log
                )
                found.append(
                    Finding(
                        seen >= 1,
                        f"the verifier refused {acceptance.mode} {acceptance.project}'s baseline as incomplete "
                        f"({seen} refusal(s), each at most once)",
                    )
                )
        return tuple(found)


def run_verifier(verifier: ModuleType, argv: Sequence[str], ledger: Ledger) -> int:
    """The verifier's main(argv), letting through only the refusals ``ledger`` allows, where it allows them."""
    where: list[Context] = [Context()]
    original_require = verifier.require
    original_corpus = verifier.verify_corpus
    original_phase = verifier.phase_outcome
    corpus_signature = inspect.signature(original_corpus)
    phase_signature = inspect.signature(original_phase)

    @contextmanager
    def inside(context: Context) -> Iterator[None]:
        where.append(context)
        try:
            yield
        finally:
            where.pop()

    def require(condition: bool, message: str) -> None:
        if condition or not ledger.accept(message, where[-1]):
            original_require(condition, message)

    def verify_corpus(*args: object, **kwargs: object) -> object:
        bound = corpus_signature.bind(*args, **kwargs)
        bound.apply_defaults()
        with inside(Context(mode=str(bound.arguments["mode"]))):
            return original_corpus(*args, **kwargs)

    def phase_outcome(*args: object, **kwargs: object) -> object:
        bound = phase_signature.bind(*args, **kwargs)
        bound.apply_defaults()
        raw, logs = bound.arguments["raw"], bound.arguments["logs"]
        log = raw.get("log") if isinstance(raw, dict) else None
        context = Context(
            where[-1].mode, f"{logs}/{PurePosixPath(log).name}" if isinstance(log, str) else None
        )
        with inside(context):
            try:
                return original_phase(*args, **kwargs)
            except verifier.EvidenceError as error:
                # The verifier raises this one directly rather than through require(). Its caller uses the
                # outcome of a BASELINE_ERROR's baseline for nothing, so a placeholder lets it go on.
                if str(error) == NO_OUTCOME and ledger.accept(NO_OUTCOME, context):
                    return verifier.ecosystem.TestOutcome("no completed outcome", 1, 0), frozenset()
                raise

    patched = {"require": require, "verify_corpus": verify_corpus, "phase_outcome": phase_outcome}
    originals = {name: getattr(verifier, name) for name in patched}
    for name, value in patched.items():
        setattr(verifier, name, value)
    try:
        status = verifier.main(list(argv))
    finally:
        for name, value in originals.items():
            setattr(verifier, name, value)
    return int(status)


def gate(
    verifier: ModuleType,
    repo: Path,
    evidence: Path,
    previous: Path,
    version: str,
    pinned: PinnedRelease,
) -> list[Finding]:
    """Every check of the rule and of the verifier's run, in order; the release may proceed only if all hold."""
    findings: list[Finding] = []

    def record(finding: Finding) -> None:
        report(finding, findings)

    earlier = Bundle(previous)
    record(
        Finding(
            earlier.sha256 == pinned.sha256,
            f"previous bundle is {pinned.version}'s, sha256 {pinned.sha256[:8]} (got {earlier.sha256[:8]})",
        )
    )
    bundle = Bundle(evidence)
    print(f"     bundle {evidence}, sha256 {bundle.sha256}", flush=True)
    try:
        assessment = assess(
            bundle, earlier, pinned.version, failure_exit_codes(repo, bundle.validation_commit)
        )
    except Exception as error:
        record(Finding(False, f"read the corpus records ({type(error).__name__}: {error})"))
        return findings
    for finding in assessment.findings:
        record(finding)
    ledger = Ledger(allowed_refusals(bundle, assessment.accepted))
    status = run_verifier(verifier, [version, str(evidence), "--repo", str(repo)], ledger)
    record(
        Finding(
            status == 0,
            f"the verifier's main() exits 0 with only the allowed refusals (exit {status})",
        )
    )
    for finding in ledger.findings(assessment.accepted):
        record(finding)
    print(
        "Accepted as predating Towel (name each in the release notes and RELEASE_LOG):", flush=True
    )
    for acceptance in assessment.accepted:
        print(
            f"  {acceptance.mode} {acceptance.project} ({acceptance.verdict}): {acceptance.reason}",
            flush=True,
        )
    if not assessment.accepted:
        print("  none", flush=True)
    for note in assessment.notes:
        print(f"Note: {note}", flush=True)
    return findings


def git(repo: Path, *args: str) -> bytes:
    return subprocess.check_output(
        ["git", "--no-optional-locks", "-C", str(repo), *args], timeout=60
    )


def checkout_findings(repo: Path, when: str) -> list[Finding]:
    dirty = git(repo, "status", "--porcelain", "--untracked-files=all").decode()
    return [
        Finding(
            dirty == "",
            f"checkout is clean {when}" + ("" if not dirty else f": {dirty.splitlines()[:5]}"),
        )
    ]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("version", help="the release's version, one of PREVIOUS")
    parser.add_argument("evidence", type=Path, help="the release's release-evidence.json")
    parser.add_argument(
        "--previous", type=Path, required=True, help="the previous release's release-evidence.json"
    )
    args = parser.parse_args(argv)
    pinned = PREVIOUS.get(args.version)
    if pinned is None:
        report(
            Finding(
                False,
                f"{args.version} has no pinned previous release: add its row to PREVIOUS in {GATE}",
            ),
            [],
        )
        return 1
    repo = Path(git(Path.cwd(), "rev-parse", "--show-toplevel").decode().strip())
    findings: list[Finding] = []

    def record(finding: Finding) -> None:
        report(finding, findings)

    for finding in checkout_findings(repo, "before the verifier"):
        record(finding)
    for path in (GATE, VERIFIER):
        same = (repo / path).read_bytes() == git(repo, "show", f"HEAD:{path}")
        record(Finding(same, f"{path} is byte-identical to the one committed at HEAD"))
    record(
        Finding(
            Path(__file__).resolve() == (repo / GATE).resolve(), "this gate is the checkout's own"
        )
    )
    sys.dont_write_bytecode = (
        True  # an imported verifier must not leave __pycache__ in the checkout it checks
    )
    sys.path.insert(0, str(repo))
    try:
        verifier = importlib.import_module("scripts.verify_release_evidence")
    except ModuleNotFoundError as error:
        record(
            Finding(
                False, f"import the verifier ({error}; run `uv sync --frozen --extra dev` first)"
            )
        )
        return 1
    record(
        Finding(
            Path(str(verifier.__file__)).resolve() == (repo / VERIFIER).resolve(),
            "imported the checkout's verifier",
        )
    )
    findings += gate(
        verifier,
        repo,
        args.evidence.expanduser().resolve(),
        args.previous.expanduser().resolve(),
        args.version,
        pinned,
    )
    for finding in checkout_findings(repo, "after the verifier"):
        record(finding)
    failed = sum(1 for f in findings if not f.ok)
    print(f"Gate {'pass' if not failed else 'FAIL'}: {failed} failed check(s)", flush=True)
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
