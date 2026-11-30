# Copyright 2026 Eric Allen
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy at http://www.apache.org/licenses/LICENSE-2.0
# Unless required by law or agreed in writing, software distributed under the
# License is distributed on an "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS
# OF ANY KIND, either express or implied. See the License for the specific
# language governing permissions and limitations under the License.

"""The 2.0.2 gate accepts exactly the corpus failures that predate Towel, and nothing about towel-main.

Each case builds the verifier's own synthetic bundle, gives some projects a recorded failure, and runs
the gate with the real, unedited verifier: a failure the records show arose on the unmodified tree passes,
with each refusal it causes allowed once; any other refuses, as does every towel-main failure.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import hashlib
from pathlib import Path

import pytest

from scripts import gate_2_0_2_exception as exception_gate
from scripts.ecosystem_check import TREE
from scripts import verify_release_evidence as verifier
from tests.test_release_evidence_gate import VERSION, Bundle, build_bundle

PROJECTS = ("towel-main", "alpha", "beta", "gamma", "delta", "epsilon")
MODES = {"relaxed": "corpus", "strict": "corpus-strict"}
HARNESS_PASSES = {"PASS", "NO_CHANGE", "BROKEN_KNOWN", "REFUSED", "RELAXED_ASSUMPTION"}


def pytest_log(*listed: str, passed: int = 19) -> str:
    """A pytest -ra log whose short summary lists ``listed`` ("FAILED id", "XFAIL id", ...)."""
    words = {"FAILED": "failed", "ERROR": "errors", "XFAIL": "xfailed", "XPASS": "xpassed"}
    counts: dict[str, int] = {}
    for line in listed:
        counts[words[line.split()[0]]] = counts.get(words[line.split()[0]], 0) + 1
    tally = ", ".join([*(f"{n} {w}" for w, n in counts.items()), f"{passed} passed"])
    summary = "".join(f"{line} - reason\n" for line in listed)
    return f"collected\n==== short test summary info ====\n{summary}==== {tally} in 1.00s ====\n"


CHANCE_XFAIL = "XFAIL tests/test_net.py::test_socket"
KNOWN_FAILURE = "FAILED tests/test_core.py::test_known"
BROKEN_BEFORE = pytest_log(KNOWN_FAILURE, CHANCE_XFAIL, passed=18)
BROKEN_AFTER = pytest_log(KNOWN_FAILURE)
TIMEOUT_LOG = "collected 20 items\n........\nTIMEOUT\n"


def set_row(bundle: Bundle, mode: str, row: dict[str, object], logs: Mapping[str, str]) -> None:
    """Replace one project's row in ``mode`` with its logs, keeping the summary, console, exit and review true."""
    prefix = MODES[mode]
    name = str(row["name"])
    for log, text in logs.items():
        bundle.write(f"{prefix}-logs/{log}", text)
    bundle.write(f"{prefix}-report/{name}.json", row)
    summary = verifier.table(bundle.read(f"{prefix}-report/summary.json"))
    rows = [row if r["name"] == name else r for r in verifier.rows(summary["results"])]
    counts: dict[str, int] = {}
    for r in rows:
        counts[str(r["verdict"])] = counts.get(str(r["verdict"]), 0) + 1
    summary.update(results=rows, counts=counts)
    bundle.write(f"{prefix}-report/summary.json", summary)
    bundle.write(
        f"{prefix}.log",
        "".join(f"{r['verdict']} {r['name']} files=1 refactor= 1.0s\n" for r in rows),
    )
    failing = any(str(r["verdict"]) not in HARNESS_PASSES for r in rows)
    bundle.alter(f"{prefix}-exit.json", lambda record: record.update(status=int(failing)))
    baseline = row.get("baseline")
    if isinstance(baseline, dict) and baseline.get("returncode") != 0:
        decision = {
            "reason": "Fails on the unmodified tree in this run",
            "disposition": "pre-existing-baseline",
            "evidence": [
                verifier.table(bundle.value["records"])[
                    f"{prefix}-logs/{Path(str(baseline['log'])).name}"
                ]
            ],
        }

        def review(value: dict[str, object]) -> None:
            section = value if mode == "relaxed" else value["strict_corpus"]
            assert isinstance(section, dict)
            decisions = section["reviewed_baseline_failures"]
            assert isinstance(decisions, dict)
            decisions[name] = decision

        bundle.review(review)


def broken(
    bundle: Bundle, mode: str, name: str, before: str = BROKEN_BEFORE, after: str = BROKEN_AFTER
) -> None:
    set_row(
        bundle,
        mode,
        {
            "name": name,
            "commit": "a" * 40,
            "verdict": "BROKEN",
            "detail": "before: ... | after: ...",
            "fallback": "",
            "towel_mode": mode,
            "changed_files": 1,
            "baseline": {
                "returncode": 1,
                "log": f"/logs/{name}-before.log",
                "cwd": f"/work/{name}",
            },
            "refactor": {"returncode": 0, "log": f"/logs/{name}-refactor.log"},
            "after": {
                "returncode": 1,
                "log": f"/logs/{name}-after.log",
                "cwd": f"/work/{name}-ready",
            },
        },
        {f"{name}-before.log": before, f"{name}-after.log": after},
    )


def baseline_error(
    bundle: Bundle,
    mode: str,
    name: str,
    *,
    log: str = TIMEOUT_LOG,
    returncode: int = -9,
    timed_out: bool = True,
) -> None:
    set_row(
        bundle,
        mode,
        {
            "name": name,
            "commit": "a" * 40,
            "verdict": "BASELINE_ERROR",
            "detail": f"incomplete test run (exit {returncode})",
            "fallback": "",
            "towel_mode": mode,
            "changed_files": 0,
            "diff_stat": "",
            "baseline": {
                "returncode": returncode,
                "log": f"/logs/{name}-before.log",
                "cwd": f"/work/{name}",
                "timed_out": timed_out,
                "seconds": 7200.4 if timed_out else 12.0,
            },
            "refactor": None,
            "after": None,
        },
        {f"{name}-before.log": log},
    )


def fresh_bundle(directory: Path) -> Bundle:
    directory.mkdir()
    return build_bundle(directory, PROJECTS)


@pytest.fixture
def bundle(tmp_path: Path) -> Bundle:
    return fresh_bundle(tmp_path / "release")


@pytest.fixture
def previous(tmp_path: Path) -> Bundle:
    return fresh_bundle(tmp_path / "previous")


def run_gate(bundle: Bundle, previous: Bundle) -> list[exception_gate.Finding]:
    bundle.save()
    previous.save()
    sha = hashlib.sha256(previous.path.read_bytes()).hexdigest()
    return exception_gate.gate(verifier, bundle.repo, bundle.path, previous.path, VERSION, sha)


def failed(findings: Sequence[exception_gate.Finding]) -> list[str]:
    return [f.what for f in findings if not f.ok]


def verifier_exit(findings: Sequence[exception_gate.Finding]) -> exception_gate.Finding:
    return next(f for f in findings if "the verifier's main() exits 0" in f.what)


def plain_verifier_refuses(bundle: Bundle, message: str) -> None:
    bundle.save()
    with pytest.raises(verifier.EvidenceError, match=message):
        verifier.verify(bundle.repo, bundle.path, VERSION)


def test_a_bundle_with_no_failures_passes_and_allows_nothing(
    bundle: Bundle, previous: Bundle, capsys: pytest.CaptureFixture[str]
) -> None:
    assert failed(run_gate(bundle, previous)) == []
    assert "allowed refusal (" not in capsys.readouterr().out


def test_a_failure_only_on_the_unmodified_tree_passes(
    bundle: Bundle, previous: Bundle, capsys: pytest.CaptureFixture[str]
) -> None:
    broken(bundle, "strict", "alpha")
    plain_verifier_refuses(bundle, "alpha/BROKEN")
    findings = run_gate(bundle, previous)
    assert failed(findings) == []
    out = capsys.readouterr().out
    assert out.count("allowed refusal (") == 2
    assert "strict alpha (BROKEN): differs only on the unmodified tree" in out
    assert CHANCE_XFAIL in out


@pytest.mark.parametrize(
    ("log", "returncode", "timed_out", "refusal"),
    [
        (TIMEOUT_LOG, -9, True, exception_gate.NO_OUTCOME),
        (pytest_log(KNOWN_FAILURE), 2, False, "Corpus test failure has an invalid process status"),
    ],
)
def test_a_baseline_that_did_not_complete_passes(
    bundle: Bundle,
    previous: Bundle,
    capsys: pytest.CaptureFixture[str],
    log: str,
    returncode: int,
    timed_out: bool,
    refusal: str,
) -> None:
    baseline_error(bundle, "relaxed", "beta", log=log, returncode=returncode, timed_out=timed_out)
    plain_verifier_refuses(bundle, "beta/BASELINE_ERROR")
    findings = run_gate(bundle, previous)
    assert failed(findings) == []
    out = capsys.readouterr().out
    assert f"corpus-logs/beta-before.log): {refusal}" in out
    assert ("baseline timeout" if timed_out else "baseline incomplete") in out


@pytest.mark.parametrize("mode", ["relaxed", "strict"])
@pytest.mark.parametrize("shape", ["timeout", "broken"])
def test_every_towel_main_failure_blocks(
    bundle: Bundle, previous: Bundle, mode: str, shape: str
) -> None:
    if shape == "timeout":
        baseline_error(bundle, mode, "towel-main")
    else:
        broken(bundle, mode, "towel-main")
    findings = run_gate(bundle, previous)
    assert any(f"{mode} towel-main is" in what for what in failed(findings))
    # Nothing is allowed for it, so the verifier refuses as it would without the gate.
    assert not verifier_exit(findings).ok


def test_a_missing_towel_main_row_blocks(bundle: Bundle, previous: Bundle) -> None:
    for prefix in MODES.values():
        bundle.alter(
            f"{prefix}-report/summary.json",
            lambda summary: summary.update(
                results=[r for r in verifier.rows(summary["results"]) if r["name"] != "towel-main"]
            ),
        )
    assert any("towel-main is None" in what for what in failed(run_gate(bundle, previous)))


@pytest.mark.parametrize(
    ("after", "why"),
    [
        (pytest_log(KNOWN_FAILURE, "FAILED tests/test_core.py::test_new", passed=18), "only after"),
        (pytest_log(KNOWN_FAILURE, "XFAIL tests/test_core.py::test_new", passed=18), "only after"),
        (pytest_log(KNOWN_FAILURE, passed=18), "tests ran"),
    ],
)
def test_a_failure_after_towel_blocks(
    bundle: Bundle, previous: Bundle, after: str, why: str
) -> None:
    broken(bundle, "relaxed", "alpha", after=after)
    findings = run_gate(bundle, previous)
    assert any("alpha/BROKEN predates Towel: no" in w and why in w for w in failed(findings))
    assert not verifier_exit(findings).ok


def test_identical_runs_show_nothing_on_the_unmodified_tree(
    bundle: Bundle, previous: Bundle
) -> None:
    broken(bundle, "strict", "alpha", before=BROKEN_AFTER)
    assert any("no recorded run lists" in w for w in failed(run_gate(bundle, previous)))


def test_a_failure_in_a_retest_after_towel_blocks(bundle: Bundle, previous: Bundle) -> None:
    broken(bundle, "strict", "alpha")
    prefix = MODES["strict"]
    bundle.write(f"{prefix}-logs/alpha-retest-before.log", pytest_log(passed=1))
    bundle.write(f"{prefix}-logs/alpha-retest-after.log", pytest_log(CHANCE_XFAIL, passed=0))
    bundle.write(
        f"{prefix}-logs/alpha-retest.json",
        {
            "before": {"log": "/logs/alpha-retest-before.log", "cwd": "/work/alpha"},
            "after": {"log": "/logs/alpha-retest-after.log", "cwd": "/work/alpha-ready"},
            "full": None,
        },
    )
    assert any("isolated retest" in w for w in failed(run_gate(bundle, previous)))


def test_a_failure_in_the_relaxed_strict_check_blocks(bundle: Bundle, previous: Bundle) -> None:
    broken(bundle, "relaxed", "alpha")
    prefix = MODES["relaxed"]
    bundle.write(
        f"{prefix}-logs/alpha-strict-after.log",
        pytest_log(KNOWN_FAILURE, CHANCE_XFAIL, "FAILED tests/test_core.py::test_new", passed=17),
    )
    row = verifier.table(bundle.read(f"{prefix}-report/alpha.json"))
    row["strict_check"] = {
        "verdict": "BROKEN",
        "after": {
            "returncode": 1,
            "log": "/logs/alpha-strict-after.log",
            "cwd": "/work/alpha-ready",
        },
    }
    set_row(bundle, "relaxed", row, {})
    assert any("strict check" in w for w in failed(run_gate(bundle, previous)))


def test_more_than_three_projects_go_to_eric(bundle: Bundle, previous: Bundle) -> None:
    for name in ("alpha", "beta", "gamma", "delta"):
        broken(bundle, "strict", name)
    findings = run_gate(bundle, previous)
    # Every refusal is allowed and the verifier passes; the limit alone blocks.
    assert failed(findings) == [
        "4 project(s) accepted, at most 3 without Eric: ['alpha', 'beta', 'delta', 'gamma']"
    ]


def test_three_projects_in_both_modes_pass(bundle: Bundle, previous: Bundle) -> None:
    for name in ("alpha", "beta", "gamma"):
        broken(bundle, "relaxed", name)
        broken(bundle, "strict", name)
    assert failed(run_gate(bundle, previous)) == []


def test_a_baseline_timeout_repeated_from_the_previous_release_goes_to_eric(
    bundle: Bundle, previous: Bundle
) -> None:
    baseline_error(previous, "strict", "beta")
    baseline_error(bundle, "relaxed", "beta")
    assert any(
        "beta's baseline timeout is not a repeat" in w for w in failed(run_gate(bundle, previous))
    )


def test_a_failure_accepted_in_the_previous_release_asks_for_a_fix_task(
    bundle: Bundle, previous: Bundle, capsys: pytest.CaptureFixture[str]
) -> None:
    broken(previous, "strict", "alpha")
    broken(bundle, "strict", "alpha")
    assert failed(run_gate(bundle, previous)) == []
    assert "Note: alpha also failed before Towel in 2.0.1" in capsys.readouterr().out


def test_any_other_refusal_still_refuses(bundle: Bundle, previous: Bundle) -> None:
    broken(bundle, "strict", "alpha")
    bundle.alter("corpus-strict-command.json", lambda record: record.update(commit="b" * 40))
    findings = run_gate(bundle, previous)
    assert failed(findings) == [verifier_exit(findings).what]


def test_an_unpinned_previous_bundle_refuses(bundle: Bundle, previous: Bundle) -> None:
    bundle.save()
    previous.save()
    findings = exception_gate.gate(
        verifier, bundle.repo, bundle.path, previous.path, VERSION, "0" * 64
    )
    assert any("previous bundle is 2.0.1's" in w for w in failed(findings))


def test_the_verifier_is_restored_after_the_gate(bundle: Bundle, previous: Bundle) -> None:
    originals = (verifier.require, verifier.verify_corpus, verifier.phase_outcome)
    broken(bundle, "strict", "alpha")
    run_gate(bundle, previous)
    assert (verifier.require, verifier.verify_corpus, verifier.phase_outcome) == originals
    plain_verifier_refuses(bundle, "alpha/BROKEN")


def test_the_suite_tally_counts_tests_that_ran_and_accounts_for_its_listing() -> None:
    log = (
        "== short test summary info ==\nFAILED /work/x/t.py::a - boom\nXFAIL t.py::b - flaky\n"
        "== 1 failed, 5 passed, 2 skipped, 1 xfailed, 3 deselected, 7 warnings, "
        "71 subtests passed in 3.50s (0:00:03) ==\n"
    )
    suite = exception_gate.Suite.parse(log, "/work/x")
    assert suite.ran == 9 and suite.skipped == 2
    assert suite.listed == {("FAILED", f"{TREE}/t.py::a"), ("XFAIL", "t.py::b")}
    with pytest.raises(ValueError, match="does not account"):
        exception_gate.Suite.parse(log.replace("XFAIL t.py::b - flaky\n", ""), "/work/x")
    with pytest.raises(ValueError, match="0 final tallies"):
        exception_gate.Suite.parse("collected 3 items\nTIMEOUT\n", "/work/x")


def blocks(findings: Sequence[exception_gate.Finding], name: str, verdict: str, why: str) -> bool:
    """The gate refused ``name``'s failure for ``why``, and the verifier, allowed nothing for it, refused."""
    return (
        any(f"{name}/{verdict} predates Towel: no" in w and why in w for w in failed(findings))
        and not verifier_exit(findings).ok
    )


SPACED_BEFORE = "FAILED tests/test_api.py::test_parse[same - before]"
SPACED_AFTER = "FAILED tests/test_api.py::test_parse[same - after]"


def test_a_regression_hidden_by_a_spaced_parametrized_sibling_blocks(
    bundle: Bundle, previous: Bundle
) -> None:
    # test_parse[same - after] passed on the unmodified tree and fails after Towel.
    broken(
        bundle,
        "strict",
        "alpha",
        before=pytest_log(SPACED_BEFORE, CHANCE_XFAIL, passed=18),
        after=pytest_log(SPACED_AFTER),
    )
    assert blocks(run_gate(bundle, previous), "alpha", "BROKEN", "listed only after")


def test_the_suite_reads_whole_node_ids_and_only_whole_tree_paths() -> None:
    log = (
        "== short test summary info ==\n"
        "FAILED /work/x/t.py::a[same - b] - boom\n"
        "FAILED /work/x/t.py::a[same - c] - boom - again\n"
        "FAILED /work/x-ready/t.py::z - boom\n"
        "== 3 failed, 5 passed in 3.50s ==\n"
    )
    assert exception_gate.Suite.parse(log, "/work/x").listed == {
        ("FAILED", f"{TREE}/t.py::a[same - b]"),
        ("FAILED", f"{TREE}/t.py::a[same - c]"),
        ("FAILED", "/work/x-ready/t.py::z"),
    }


SUBTEST_AFTER = (
    "collected\n==== short test summary info ====\n"
    f"{KNOWN_FAILURE} - reason\nSUBFAIL tests/test_core.py::test_sub - reason\n"
    "==== 1 failed, 19 passed, 1 subtests failed in 1.00s ====\n"
)


def test_a_failure_in_a_tally_word_the_gate_does_not_read_blocks(
    bundle: Bundle, previous: Bundle
) -> None:
    broken(bundle, "strict", "alpha", after=SUBTEST_AFTER)
    assert blocks(run_gate(bundle, previous), "alpha", "BROKEN", "subtests failed")


@pytest.mark.parametrize("words", ["1 subtests failed", "2 rerun", "1 subtests xfailed"])
def test_the_suite_refuses_a_tally_word_it_does_not_account_for(words: str) -> None:
    log = f"== short test summary info ==\n== 5 passed, {words} in 3.50s ==\n"
    with pytest.raises(ValueError, match="does not account for"):
        exception_gate.Suite.parse(log, "/work/x")
