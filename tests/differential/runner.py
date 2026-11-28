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

"""Run Towel on a case and compare the program's behaviour before and after.

Towel runs in this process through its library entry, exactly as the hostile
batteries run it, in place on a
copy, ``refactor_to_fixed_point`` for a single file and
``refactor_directory_to_fixed_point`` for a project. ``--no-types`` is
``annotate_helpers=False`` with no type oracle, as ``towel dry`` builds it;
the typed mode takes the checker the project configures, as ``towel dry``
does by default. Evaluation is serial (``TOWEL_WORKERS=1``), so a case runs
the same whatever the machine. Semantic runs use the existing
``skip_trivial_helpers=False`` API option so tiny generated programs still
exercise transformations even when their interfaces are not useful to users.
A mode can enable the normal usefulness policy for product-level controls;
all binding, lifetime, source-correspondence and checker guards remain active.

The original and the refactored program are each observed in a fresh
interpreter, the one running this code (:mod:`tests.differential.observer`),
in the emptied environment the batteries use. Every change Towel renders is
also held to the batteries' scope check (``ScopeWatch``): a name a kept
function reads must keep its scope, which a probe sees only on the path
that reads it.
"""

from __future__ import annotations

import contextlib
from dataclasses import dataclass
import difflib
import io
import json
import os
from pathlib import Path
import select
import signal
import subprocess
import sys
import time
import traceback
from typing import cast, Any, Dict, List, Literal, Optional, Tuple

from tests.differential.cases import Case
from tests.differential.comparison import Difference, behaviour_changes
from tests.differential.memory_stop_log import Sample, describe_stop
from tests.differential.process_memory import resident_bytes as _resident_bytes
from tests.differential.scope_grammar import FAMILY as SCOPE_FAMILY
from tests.hostile_execution import ISOLATED_ENV, ScopeWatch
from towel.diagnostics import Settings
from towel.type_inference import CheckerNotInstalled, TypeOracle, type_oracle_for_project
from towel.unification.refactor_engine import UnificationRefactorEngine

OBSERVER = Path(__file__).with_name("observer.py")
OBSERVER_ENV = {**ISOLATED_ENV, "PYTHONHASHSEED": "0"}
"""The batteries' emptied environment, with string hashing fixed so set order cannot differ."""
OBSERVER_SECONDS = 60
"""How long an observation may take in all; each probe call has its own, shorter limit."""

OBSERVER_MEMORY_BYTES = 256 * 1024 * 1024
"""The observer's memory budget: its peak resident memory.

Once the observer signals readiness, the parent samples resident memory every
10 ms to stop a runaway early. It also checks the peak the observer reports at exit.
"""
OBSERVER_ADDRESS_SPACE_BYTES = 4 * OBSERVER_MEMORY_BYTES
"""Linux's safety cap on the observer's address space, for a runaway the sampler misses.

Reserved but untouched address space is not memory used, so it is not the
budget. CPython's own takes about 35 MiB; the cap leaves room for large
untouched reservations while bounding what a runaway can touch.
"""
OBSERVER_FILE_BYTES = 16 * 1024 * 1024
OBSERVER_EXIT_SECONDS = 5.0
"""How long an observer that the kernel says is past signalling may take to finish exiting."""
OBSERVER_STACK_SECONDS = 0.5
"""How long a stopped observer may take to write its Python stack to the log before it is killed."""

Record = Dict[str, Any]

Status = Literal["unchanged", "equivalent", "different", "failed", "inconclusive", "unsupported"]
"""What running a case showed.

``unchanged``: Towel extracted nothing. ``equivalent``: it extracted, and no
behaviour changed. ``different``: a behaviour changed. ``failed``: Towel
raised, or wrote code that does not compile, or said it applied nothing
while changing files. ``inconclusive``: the original itself did not finish,
so there is nothing to compare. ``unsupported``: this Python cannot run the
case, or the checker a typed case configures is not installed.
"""


@dataclass(frozen=True)
class Mode:
    """How Towel is run: with or without ``--cross-module``, typed or ``--no-types``, and
    relaxed, the default, or ``--strict``."""

    cross_module: bool = False
    types: bool = False
    skip_trivial_helpers: bool = False
    strict: bool = False

    @property
    def label(self) -> str:
        """The mode as ``towel dry`` flags."""
        flags = ["--cross-module"] if self.cross_module else []
        flags += ["--strict"] if self.strict else []
        return " ".join(flags + ([] if self.types else ["--no-types"]))


DEFAULT = Mode()
CROSS_MODULE = Mode(cross_module=True)


@dataclass(frozen=True)
class Outcome:
    """What running one case in one mode showed, with what a person needs to act on it."""

    case: Case
    mode: Mode
    status: Status
    detail: str = ""
    applied: int = 0
    refactoring: str = ""
    changes: Tuple[Difference, ...] = ()
    towel_output: str = ""
    observation_limited: bool = False

    @property
    def is_defect(self) -> bool:
        """Whether this outcome shows Towel doing something wrong."""
        return self.status in ("different", "failed")

    def report(self) -> str:
        """A failure message: the seed, the generated source, Towel's change and each difference."""
        case = self.case
        how = (
            "--typed"
            if self.mode.types
            else f"--modes {'cross' if self.mode.cross_module else 'default'}"
        )
        if SCOPE_FAMILY in case.features:
            how += f" --family {SCOPE_FAMILY}"
        if self.mode.skip_trivial_helpers:
            how += " --product-policy"
        lines = [
            f"{case.name} (seed {case.seed}{', typed' if case.typed else ''}, {case.layout} layout),"
            f" towel {self.mode.label or '(types on)'}: {self.status}. {self.detail}".rstrip(),
            "Usefulness policy: "
            + (
                "product default" if self.mode.skip_trivial_helpers else "semantic coverage opt-out"
            ),
            f"Reproduce: python -m tests.differential.fuzz --count 1 --seed {case.seed} {how}",
            "",
            "--- generated source ---",
        ]
        for path, text in case.files:
            if path.endswith(".py"):
                lines += [f"=== {path}", text.rstrip("\n"), ""]
        if self.refactoring:
            lines += ["--- Towel's change ---", self.refactoring.rstrip("\n"), ""]
        if self.changes:
            lines.append(f"--- {len(self.changes)} change(s) of behaviour ---")
            lines += [change.render() for change in self.changes[:40]]
        if self.status == "failed" and self.towel_output:
            lines += ["--- Towel's output ---", self.towel_output[-4000:]]
        return "\n".join(lines)


def _write(root: Path, case: Case) -> None:
    for relative, text in case.files:
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def _python_sources(root: Path) -> Dict[str, str]:
    return {
        str(path.relative_to(root)): path.read_text(encoding="utf-8")
        for path in sorted(root.rglob("*.py"))
        if "__pycache__" not in path.parts
    }


def _unified(before: Dict[str, str], after: Dict[str, str]) -> str:
    return "".join(
        "".join(
            difflib.unified_diff(
                before.get(name, "").splitlines(True),
                after.get(name, "").splitlines(True),
                f"a/{name}",
                f"b/{name}",
            )
        )
        for name in sorted(set(before) | set(after))
        if before.get(name) != after.get(name)
    )


def _uncompilable(sources: Dict[str, str]) -> Optional[str]:
    """The first file of ``sources`` this Python cannot compile, with the error, or None."""
    for name, text in sources.items():
        try:
            compile(text, name, "exec", dont_inherit=True)
        except SyntaxError as error:
            return f"{name}: {error}"
    return None


def _refactor(
    case: Case, mode: Mode, root: Path, oracle: Optional[TypeOracle], scopes: ScopeWatch
) -> int:
    """Run Towel on the case written at ``root``, in place, and return how many changes it applied.

    ``scopes`` sees every file Towel would write.
    """
    engine = UnificationRefactorEngine(
        min_lines=3,
        skip_trivial_helpers=mode.skip_trivial_helpers,
        cross_module_helpers=mode.cross_module,
        annotate_helpers=mode.types,
        strict=mode.strict,
        type_oracle=oracle,
        settings=Settings.from_environ({"TOWEL_WORKERS": "1"}),
        file_finisher=scopes,
    )
    single = case.refactored_file
    if single is not None:
        _, applied, _ = engine.refactor_to_fixed_point(str(root / single), progress="none")
        return applied
    results, _ = engine.refactor_directory_to_fixed_point(str(root), str(root), progress="none")
    return sum(count for count, _ in results.values())


def _observation_incomplete(record: Record) -> bool:
    return bool(
        record.get("observer_timeout") or record.get("timed_out") or record.get("observer_resource")
    )


def _observer_exited(pid: int) -> bool:
    """Check for exit without releasing the PID used to kill the observer's group."""
    if sys.platform == "darwin" and sys.version_info < (3, 13):
        # These Pythons do not expose waitid on macOS.
        event = select.kevent(pid, filter=select.KQ_FILTER_PROC, fflags=select.KQ_NOTE_EXIT)
        with contextlib.closing(select.kqueue()) as queue:
            try:
                queue.control([event], 0, 0)
            except ProcessLookupError:
                return True  # The unreaped child already exited.
            return bool(queue.control(None, 1, 0))
    else:
        return os.waitid(os.P_PID, pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is not None


def _kill_observer(process: subprocess.Popen[bytes]) -> None:
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    except PermissionError as refused:
        # Darwin refuses to signal a group whose only member is the observer
        # exiting, or exited and not yet reaped; it needs reaping, not killing.
        try:
            process.wait(timeout=OBSERVER_EXIT_SECONDS)
        except subprocess.TimeoutExpired:
            raise refused from None
    process.wait()


def _memory_record(stopped_by: str, budget: int, resident: int) -> Record:
    """The record of an exhausted memory budget: which check found it, and the most memory measured.

    ``stopped_by`` is ``resident memory`` when a sample stopped the observer
    early, ``peak resident memory at exit`` when the peak the observer
    reported was over budget, and ``MemoryError in the observer`` when the
    program raised it or Linux's address-space cap refused an allocation.
    ``resident`` is the highest of the samples and the reported peak.
    """
    return {
        "observer_resource": "memory",
        "observer_memory": {
            "stopped_by": stopped_by,
            "budget_bytes": budget,
            "resident_bytes": resident,
        },
    }


def _observer_stack(process: subprocess.Popen[bytes], stderr: Path) -> str:
    """Ask a live observer for its Python stack, and return what it wrote to ``stderr``.

    The observer registers :mod:`faulthandler` on ``SIGUSR1``, which writes
    every thread's stack to its stderr file. An observer that has not
    registered yet dies of the signal instead, and writes nothing.
    """
    offset = stderr.stat().st_size
    # Popen.send_signal polls and may reap the leader before group cleanup.
    with contextlib.suppress(ProcessLookupError):
        os.kill(process.pid, signal.SIGUSR1)
    deadline = time.monotonic() + OBSERVER_STACK_SECONDS
    size = offset
    while time.monotonic() < deadline and not _observer_exited(process.pid):
        time.sleep(0.02)
        grown = stderr.stat().st_size
        if grown > offset and grown == size:
            break  # The stack was written and the observer stopped writing.
        size = grown
    with stderr.open("rb") as errors:
        errors.seek(offset)
        stack = errors.read(16000).decode("utf-8", errors="replace").rstrip()
    return "--- the observer's Python stack ---\n" + (stack or "(none written)")


def _log_memory_stop(
    process: subprocess.Popen[bytes],
    stderr: Path,
    stopped_by: str,
    budget: int,
    resident: int,
    samples: List[Sample],
    *,
    alive: bool,
) -> None:
    """Write to this process's stderr what the budget stopped, while a live observer can be read.

    Logging only: it never changes the record, and a failure to describe the
    observer is itself logged rather than raised.
    """
    try:
        text = describe_stop(
            process.pid,
            stopped_by,
            budget,
            resident,
            samples,
            alive=alive,
        )
        if alive:
            text += "\n" + _observer_stack(process, stderr)
    except Exception:  # noqa: BLE001 - the log must not change the verdict
        text = f"=== observer memory stop: pid {process.pid}, {stopped_by}; describing it failed:\n"
        text += traceback.format_exc()
    with contextlib.suppress(OSError, ValueError):
        print(text, file=sys.stderr, flush=True)


def _observer_failure(
    root: Path, returncode: Optional[int], stderr: Path, why: str
) -> RuntimeError:
    with stderr.open("rb") as errors:
        detail = errors.read(4000).decode("utf-8", errors="replace")
    return RuntimeError(f"the observer failed on {root} (exit {returncode}{why}):\n{detail}")


def _observe_one(root: Path, spec: Path, work: Path, memory_bytes: int) -> Record:
    out = work / f"{root.name}.observed.json"
    peak_report = work / f"{root.name}.observer.peak"
    stdout = work / f"{root.name}.observer.stdout"
    stderr = work / f"{root.name}.observer.stderr"
    with stdout.open("wb") as output, stderr.open("wb") as errors:
        # The new observer creates this file before it runs any case code.
        # Until then its PID can still show the parent's address space during exec.
        peak_report.unlink(missing_ok=True)
        started = time.monotonic()
        process = subprocess.Popen(
            [sys.executable, "-P", str(OBSERVER), str(root), str(spec), str(out), str(peak_report)],
            cwd=root,
            stdout=output,
            stderr=errors,
            env=OBSERVER_ENV,
            start_new_session=True,
        )
        deadline = started + OBSERVER_SECONDS
        # A sample taken while memory is released, or after exit (zero), is
        # lower than an earlier one; the record keeps the highest. Every
        # sample is kept for the log of a stop.
        highest = 0
        samples: List[Sample] = []
        ready = False
        try:
            while not _observer_exited(process.pid):
                ready = ready or peak_report.exists()
                if ready:
                    resident = _resident_bytes(process.pid)
                    samples.append((time.monotonic() - started, resident))
                    highest = max(highest, resident)
                    if highest > memory_bytes:
                        _log_memory_stop(
                            process,
                            stderr,
                            "resident memory",
                            memory_bytes,
                            highest,
                            samples,
                            alive=True,
                        )
                        return _memory_record("resident memory", memory_bytes, highest)
                if any(
                    path.exists() and path.stat().st_size > OBSERVER_FILE_BYTES
                    for path in (stdout, stderr, out)
                ):
                    return {"observer_resource": "output"}
                if time.monotonic() >= deadline:
                    return {"observer_timeout": True}
                time.sleep(0.01)
        finally:
            _kill_observer(process)
    if process.returncode != 0 or not out.exists():
        raise _observer_failure(root, process.returncode, stderr, "")
    # Check again after exit: a final write may have occurred between samples.
    if any(path.stat().st_size > OBSERVER_FILE_BYTES for path in (stdout, stderr, out)):
        return {"observer_resource": "output"}
    reported = peak_report.read_text("ascii") if peak_report.exists() else ""
    if not reported.isdigit():
        raise _observer_failure(root, process.returncode, stderr, ", no peak memory reported")
    # Memory can rise over budget and fall back between two samples, or a
    # stalled parent may sample too late; the peak the observer reports as it
    # exits cannot miss it.
    peak = max(highest, int(reported))
    record = cast(Record, json.loads(out.read_text("utf-8")))
    if record.get("observer_resource") == "memory":
        # The program raised MemoryError, or the address-space cap refused an allocation.
        return _memory_record("MemoryError in the observer", memory_bytes, peak)
    if peak > memory_bytes:
        _log_memory_stop(
            process,
            stderr,
            "peak resident memory at exit",
            memory_bytes,
            peak,
            samples,
            alive=False,
        )
        return _memory_record("peak resident memory at exit", memory_bytes, peak)
    return record


def _observe(
    case: Case,
    roots: Tuple[Path, ...],
    work: Path,
    call_seconds: float,
    *,
    memory_bytes: int = OBSERVER_MEMORY_BYTES,
) -> List[Record]:
    """Observe serially with bounded memory/output, stopping if the original is inconclusive.

    ``memory_bytes`` bounds peak resident memory. A sample over it stops the
    observer early; a peak over it that the samples missed, reported as the
    observer exits, still makes the observation incomplete. On Linux the
    child also caps its address space at ``OBSERVER_ADDRESS_SPACE_BYTES``,
    which bounds what it can touch between samples, or while the parent is
    too stalled to sample. Darwin has no such cap: there the per-call alarm
    and ``OBSERVER_SECONDS`` bound it in time only.
    Arbitrary process failures remain harness errors, never resource exemptions.
    """
    spec = work / "probes.json"
    spec.write_text(
        json.dumps(
            {
                **case.probe_spec(),
                "call_seconds": call_seconds,
                "address_space_bytes": OBSERVER_ADDRESS_SPACE_BYTES,
            }
        ),
        "utf-8",
    )
    records: List[Record] = []
    for root in roots:
        record = _observe_one(root, spec, work, memory_bytes)
        records.append(record)
        if len(records) == 1 and _observation_incomplete(record):
            return records + [{} for _ in roots[1:]]
    return records


def _scope_differences(scopes: ScopeWatch) -> Tuple[Difference, ...]:
    """Each change of a name's scope in a kept function, as a difference of behaviour."""
    return tuple(
        Difference(f"/scope/{file}/{function}", "value", "every read keeps its scope", change)
        for file, functions in scopes.found
        for function, changes in functions.items()
        for change in changes
    )


def run_case(case: Case, mode: Mode, workspace: Path, *, call_seconds: float = 2.0) -> Outcome:
    """Refactor ``case`` in ``mode`` inside ``workspace`` and compare its behaviour before and after."""
    work = workspace.resolve()
    before, after = work / "before", work / "after"
    for root in (before, after):
        _write(root, case)
    original = _python_sources(before)
    unsupported = _uncompilable(original)
    if unsupported is not None:
        return Outcome(case, mode, "unsupported", f"This Python cannot compile {unsupported}")
    oracle: Optional[TypeOracle] = None
    if mode.types:
        try:
            choice = type_oracle_for_project(after)
        except CheckerNotInstalled as missing:
            return Outcome(
                case, mode, "unsupported", f"The configured checker is absent: {missing}"
            )
        if choice.tool is None:
            return Outcome(case, mode, "unsupported", f"No type checker: {choice.note}")
        oracle = choice.tool
    output = io.StringIO()
    scopes = ScopeWatch()
    try:
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            applied = _refactor(case, mode, after, oracle, scopes)
    except Exception:  # noqa: BLE001 - a crash is the finding, reported with its traceback
        return Outcome(
            case,
            mode,
            "failed",
            "Towel raised.",
            towel_output=output.getvalue() + traceback.format_exc(),
        )
    finally:
        if oracle is not None:
            oracle.close()
    refactored = _python_sources(after)
    change = _unified(original, refactored)
    towel_output = output.getvalue()
    if (applied > 0) != bool(change):
        detail = f"Towel reported {applied} change(s) applied, and the files say otherwise."
        return Outcome(case, mode, "failed", detail, applied, change, towel_output=towel_output)
    if not change:
        return Outcome(case, mode, "unchanged", towel_output=towel_output)
    broken = _uncompilable(
        {name: refactored[name] for name in refactored if refactored[name] != original.get(name)}
    )
    if broken is not None:
        detail = f"The refactored code does not compile: {broken}"
        return Outcome(case, mode, "failed", detail, applied, change, towel_output=towel_output)
    observed_before, observed_after = _observe(case, (before, after), work, call_seconds)
    if _observation_incomplete(observed_before):
        detail = "The original program exceeds its observation budget: " + json.dumps(
            {
                key: value
                for key, value in observed_before.items()
                if key in {"observer_timeout", "timed_out", "observer_resource", "observer_memory"}
            }
        )
        return Outcome(
            case, mode, "inconclusive", detail, applied, change, towel_output=towel_output
        )
    changes = _scope_differences(scopes) + behaviour_changes(
        observed_before, observed_after, cross_module=mode.cross_module
    )
    return Outcome(
        case,
        mode,
        "different" if changes else "equivalent",
        applied=applied,
        refactoring=change,
        changes=changes,
        towel_output=towel_output,
        observation_limited=_observation_incomplete(observed_after),
    )
