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

"""An observer the memory budget stops is described in the log before it is killed.

CI's 3.15 job (run 46071013861) stopped seed 167's observer at a 619 MB
resident sample, for a program that holds about 22 MiB locally, and its
record could not say what the sampler had read. The log now carries every
sample and, on Linux, the kernel's accounts of the live process and its
Python stack; the verdict stays what it was.
"""

from __future__ import annotations

import io
import json
from pathlib import Path
import re
import sys

import pytest

from tests.differential import memory_stop_log, runner
from tests.differential.cases import Calls, Case
from tests.differential.memory_stop_log import largest_mappings, render_samples

MIB = 1024 * 1024

_HELD_OVER_BUDGET = (
    "import time\n"
    "def f(arg):\n"
    f"    values = bytearray({300 * MIB})\n"
    "    for offset in range(0, len(values), 4096):\n"
    "        values[offset] = 1\n"
    "    time.sleep(20)  # held, so a live sample must stop it\n"
    "    return len(values)\n"
)

_SMAPS = """\
55d4c8a00000-55d4c8a21000 r--p 00000000 08:01 123                        /usr/bin/python3.15
Size:                132 kB
Rss:                 120 kB
Pss:                 120 kB
7f0000000000-7f0012c00000 rw-p 00000000 00:00 0
Size:             307200 kB
Rss:              307200 kB
VmFlags: rd wr mr mw me ac
55d4c9000000-55d4c9400000 rw-p 00000000 00:00 0                          [heap]
Size:               4096 kB
Rss:                3000 kB
"""


def test_largest_mappings_are_ranked_by_resident_memory() -> None:
    assert largest_mappings(_SMAPS, 2) == [
        (307200, "7f0000000000-7f0012c00000 rw-p 00000000 00:00 0"),
        (3000, "55d4c9000000-55d4c9400000 rw-p 00000000 00:00 0                          [heap]"),
    ]


def test_a_long_run_of_samples_keeps_its_start_and_end() -> None:
    samples = [(index / 100, index * 1024) for index in range(500)]
    rendered = render_samples(samples)
    assert rendered.startswith("+0.0ms:0k +10.0ms:1k ")
    assert "... 380 more ..." in rendered
    assert rendered.endswith("+4990.0ms:499k")


def test_a_stopped_observer_is_described_and_the_verdict_is_unchanged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Memory held over budget is stopped by a live sample, which logs what the observer held."""

    def rewrite(case: Case, mode: runner.Mode, root: Path, oracle: object, scopes: object) -> int:
        (root / "m.py").write_text(_HELD_OVER_BUDGET + "\n# changed\n")
        return 1

    monkeypatch.setattr(runner, "_refactor", rewrite)
    case = Case(
        "memory-stop-log",
        1,
        False,
        "single",
        frozenset(),
        (("m.py", _HELD_OVER_BUDGET),),
        (("m", "m"),),
        (Calls("m.f", "[((),)]"),),
    )
    outcome = runner.run_case(case, runner.DEFAULT, tmp_path, call_seconds=30)

    assert outcome.status == "inconclusive"
    detail = json.loads(outcome.detail.split(": ", 1)[1])
    assert set(detail) == {"observer_resource", "observer_memory"}
    assert set(detail["observer_memory"]) == {"stopped_by", "budget_bytes", "resident_bytes"}
    assert detail["observer_memory"]["stopped_by"] == "resident memory"

    log = capsys.readouterr().err
    assert "=== observer memory stop: pid " in log
    assert f"against a {runner.OBSERVER_MEMORY_BYTES}-byte budget" in log
    assert " samples (time since start: resident): +" in log
    # The observer was asked for its stack before the kill: it was in the program.
    assert "--- the observer's Python stack ---" in log
    assert re.search(r'm\.py", line [3-6] in f\n', log), log
    if sys.platform == "linux":
        assert "VmRSS:" in log and "RssAnon:" in log  # the kernel's counters
        assert "--- /proc/" in log and "smaps_rollup ---" in log
        assert "Anonymous:" in log  # the page-table walk
        assert "--- mappings with the most resident memory" in log


def test_closed_stderr_preserves_the_memory_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    observer = tmp_path / "observer.py"
    observer.write_text(
        "import signal, sys\nfrom pathlib import Path\n"
        "Path(sys.argv[4]).touch()\nsignal.pause()\n"
    )
    monkeypatch.setattr(runner, "OBSERVER", observer)
    stderr = io.StringIO()
    stderr.close()
    monkeypatch.setattr(sys, "stderr", stderr)
    monkeypatch.setattr(runner, "_resident_bytes", lambda pid: 2)
    record = runner._observe_one(tmp_path, tmp_path / "spec", tmp_path, memory_bytes=1)
    assert record == {
        "observer_resource": "memory",
        "observer_memory": {
            "stopped_by": "resident memory",
            "budget_bytes": 1,
            "resident_bytes": 2,
        },
    }


def test_proc_summaries_are_captured_before_other_diagnostics(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    status = tmp_path / "status"
    rollup = tmp_path / "smaps_rollup"
    status.write_text("VmRSS: 300000 kB")
    rollup.write_text("Rss: 300001 kB")
    (tmp_path / "smaps").write_text(_SMAPS)
    (tmp_path / "cmdline").write_bytes(b"python\0observer.py\0" + b"x" * 2000 + b"END")

    def after_exit(pid: int) -> int:
        status.write_text("State: Z")
        rollup.write_text("")
        return 0

    def parse_after_exit(smaps: str) -> list[tuple[int, str]]:
        after_exit(1)
        return largest_mappings(smaps)

    monkeypatch.setattr(memory_stop_log, "Path", lambda path: tmp_path)
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(memory_stop_log, "resident_bytes", after_exit)
    monkeypatch.setattr(memory_stop_log, "largest_mappings", parse_after_exit)
    log = memory_stop_log.describe_stop(1, "resident memory", 1, 2, [], alive=True)
    assert "VmRSS: 300000 kB" in log and "Rss: 300001 kB" in log
    assert "--- cmdline: python observer.py " in log and "END" not in log
