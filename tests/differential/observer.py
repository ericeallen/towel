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

"""Observe what a program does: import its modules, describe them, run probes, write JSON.

Usage: ``python -P observer.py PROJECT_ROOT SPEC_JSON OUT_JSON PEAK_OUT``

The runner starts this script in a fresh interpreter, the one under test,
once for the original project and once for the refactored copy. It imports
only the standard library and never Towel, so what it records is the
program's own behaviour. ``-P`` keeps this directory off ``sys.path``; the
project root goes first instead.

It records everything a program could observe that Towel promises to keep:

- for each import, in order: whether it succeeded, what it printed to
  stdout and stderr, the warnings it raised, and the project modules it
  loaded;
- for every loaded project module, before the probes and again after them
  (so state written at run time is compared too): its names and ``dir()``,
  and each function's signature, qualified name, module, defaults,
  annotations and docstring, and each class's qualified name, MRO,
  metaclass, ``__dict__`` keys, ``dir()``, members and dataclass fields;
- for each probe (see :mod:`tests.differential.cases`): stdout, stderr and
  warnings, then the value's ``repr`` and a ``pickle`` round trip of it, or
  the exception's type and message. A call probe records each call on its
  own, with its arguments after the call.

Towel's helpers (``*_extracted_func_N``) are left out of every list of
names, and memory addresses and the project's path are normalized out of
every text. A call that runs longer than the spec's ``call_seconds`` is
interrupted and recorded as a timeout, and nothing after it is observed:
the program's state is no longer one the original could reach.

Captured streams stop at 20,000 characters each. Memory exhaustion and output
overflow escape observation helpers and become resource records. Full repr and
pickle construction run within the runner's memory and wall-time budgets;
truncating the resulting text alone would not bound their allocations.
The observer creates ``PEAK_OUT`` before running case code to signal that the
runner can sample its RSS. At exit it writes its peak resident memory in bytes.
"""

from __future__ import annotations

import atexit
import contextlib
import copy
import faulthandler
import importlib
import inspect
import io
import json
import os
import pickle
import re
import resource
import signal
import sys
import types
import warnings
from typing import Any, Callable, Dict, Iterator, List, Mapping, Optional, Sequence, Set, Tuple

HELPER_NAME = re.compile(r"_extracted_func(_\d+)?$")
"""A name Towel gave a helper it wrote, mangled or not."""

_ADDRESS = re.compile(r"0x[0-9a-fA-F]+")
_TEXT_LIMIT = 20_000
_REPR_LIMIT = 2_000
_UNDESCRIBED_MODULE_KEYS = frozenset(
    {
        "__builtins__",
        "__file__",
        "__cached__",
        "__loader__",
        "__spec__",
        "__path__",
        "__name__",
        "__package__",
        "__doc__",
    }
)
_UNDESCRIBED_CLASS_KEYS = frozenset(
    {
        "__dict__",
        "__weakref__",
        "__module__",
        "__qualname__",
        "__firstlineno__",
        "__static_attributes__",
    }
)

Record = Dict[str, Any]


class CallTimeout(BaseException):
    """A probe call ran past its budget. Not an ``Exception``, so the program cannot catch it."""


class OutputLimit(BaseException):
    """Captured output exceeded the observation budget."""


_RESOURCE_RECORDS: Mapping[str, bytes] = {
    exhausted: json.dumps({"observer_resource": exhausted}).encode("utf-8")
    for exhausted in ("memory", "output")
}
"""The record written when a budget runs out, encoded before any budget applies.

Writing one with ``os.write`` allocates nothing, so it succeeds even when the
observed program still holds all the memory the budget allows.
"""


class _BoundedOutput(io.StringIO):
    def write(self, text: str) -> int:
        if self.tell() + len(text) > _TEXT_LIMIT:
            raise OutputLimit()
        return super().write(text)


class _Normalizer:
    """Rewrites text so that two runs from different directories compare alike."""

    def __init__(self, root: str) -> None:
        self._roots = sorted({root, os.path.realpath(root)}, key=len, reverse=True)

    def text(self, value: str, limit: int = _TEXT_LIMIT) -> str:
        for root in self._roots:
            value = value.replace(root, "<ROOT>")
        return _ADDRESS.sub("0xADDR", value)[:limit]

    def repr(self, value: object) -> str:
        try:
            shown = repr(value)
        except (MemoryError, OutputLimit):
            raise
        except BaseException as error:  # noqa: BLE001 - any repr may raise
            shown = f"<repr raised {type(error).__name__}: {error}>"
        return self.text(shown, _REPR_LIMIT)

    def exception(self, error: BaseException) -> Record:
        return {
            "type": f"{type(error).__module__}.{type(error).__qualname__}",
            "message": self.text(str(error), _REPR_LIMIT),
        }


@contextlib.contextmanager
def _captured(record: Record, normalize: _Normalizer) -> Iterator[None]:
    """Record into ``record`` what the enclosed code prints and warns."""
    out, err = _BoundedOutput(), _BoundedOutput()
    saved = sys.stdout, sys.stderr
    sys.stdout, sys.stderr = out, err
    try:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("default")
            yield
    finally:
        sys.stdout, sys.stderr = saved
        record["stdout"] = normalize.text(out.getvalue())
        record["stderr"] = normalize.text(err.getvalue())
        record["warnings"] = [
            {
                "category": warning.category.__name__,
                "message": normalize.text(str(warning.message), 500),
                "file": os.path.basename(str(warning.filename)),
            }
            for warning in caught
        ]


@contextlib.contextmanager
def _time_limit(seconds: float) -> Iterator[None]:
    """Raise :class:`CallTimeout` in the enclosed code once ``seconds`` have passed."""

    def expire(signum: int, frame: Optional[types.FrameType]) -> None:
        raise CallTimeout(f"no result within {seconds}s")

    previous = signal.signal(signal.SIGALRM, expire)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


class _Describer:
    """The structure of modules and classes, as plain data."""

    def __init__(self, normalize: _Normalizer) -> None:
        self.normalize = normalize

    def function(self, function: Any) -> Record:
        described: Record = {"kind": "function"}
        try:
            described["signature"] = self.normalize.text(str(inspect.signature(function)))
        except (TypeError, ValueError) as error:
            described["signature"] = f"<no signature: {type(error).__name__}>"
        for attribute in ("__qualname__", "__name__", "__module__", "__doc__"):
            described[attribute] = getattr(function, attribute, None)
        described["defaults"] = self.normalize.repr(getattr(function, "__defaults__", None))
        described["kwdefaults"] = self.normalize.repr(getattr(function, "__kwdefaults__", None))
        try:
            described["annotations"] = self.normalize.repr(
                getattr(function, "__annotations__", None)
            )
        except (MemoryError, OutputLimit):
            raise
        except BaseException as error:  # noqa: BLE001 - evaluating annotations may raise
            described["annotations"] = f"<raised {type(error).__name__}>"
        return described

    def member(self, value: Any) -> Record:
        if isinstance(value, (staticmethod, classmethod)):
            described = self.member(value.__func__)
            described["wrapper"] = type(value).__name__
            return described
        if isinstance(value, property):
            return {
                "kind": "property",
                "fget": self.member(value.fget) if value.fget else None,
                "fset": value.fset is not None,
            }
        if inspect.isfunction(value):
            return self.function(value)
        if inspect.isclass(value):
            return {"kind": "class", "qualname": value.__qualname__}
        return {"kind": type(value).__name__, "repr": self.normalize.repr(value)[:300]}

    def klass(self, cls: type, depth: int = 0) -> Record:
        try:
            keys = list(vars(cls))
        except TypeError:
            keys = []
        try:
            listed = dir(cls)
        except (MemoryError, OutputLimit):
            raise
        except BaseException as error:  # noqa: BLE001 - a metaclass may define __dir__
            listed = [f"<dir raised {type(error).__name__}>"]
        members: Record = {}
        for key in keys:
            if key in _UNDESCRIBED_CLASS_KEYS or HELPER_NAME.search(key):
                continue
            value = vars(cls)[key]
            nested = inspect.isclass(value) and depth < 2
            members[key] = self.klass(value, depth + 1) if nested else self.member(value)
        described: Record = {
            "kind": "class",
            "qualname": getattr(cls, "__qualname__", None),
            "module": getattr(cls, "__module__", None),
            "mro": [getattr(base, "__qualname__", "?") for base in getattr(cls, "__mro__", ())],
            "metaclass": type(cls).__qualname__,
            "dict_keys": [key for key in keys if not HELPER_NAME.search(key)],
            "dir": [key for key in listed if not HELPER_NAME.search(key)],
            "members": members,
        }
        try:
            described["signature"] = self.normalize.text(str(inspect.signature(cls)))
        except (TypeError, ValueError) as error:
            described["signature"] = f"<no signature: {type(error).__name__}>"
        fields = getattr(cls, "__dataclass_fields__", None)
        if fields is not None:
            described["dataclass_fields"] = list(fields)
        return described

    def module(self, module: types.ModuleType) -> Record:
        namespace = vars(module)
        names = sorted(name for name in namespace if not HELPER_NAME.search(name))
        try:
            listed = [name for name in dir(module) if not HELPER_NAME.search(name)]
        except (MemoryError, OutputLimit):
            raise
        except BaseException as error:  # noqa: BLE001 - a module may define __dir__
            listed = [f"<dir raised {type(error).__name__}>"]
        items: Record = {}
        for name in names:
            if name in _UNDESCRIBED_MODULE_KEYS:
                continue
            value = namespace[name]
            if inspect.isclass(value) and getattr(value, "__module__", None) == module.__name__:
                items[name] = self.klass(value)
            elif inspect.isclass(value):
                items[name] = {
                    "kind": "class-ref",
                    "qualname": getattr(value, "__qualname__", None),
                    "module": getattr(value, "__module__", None),
                }
            elif inspect.isfunction(value):
                items[name] = self.function(value)
            elif isinstance(value, types.ModuleType):
                items[name] = {"kind": "module", "name": value.__name__}
            else:
                items[name] = {"kind": type(value).__name__, "repr": self.normalize.repr(value)}
        return {
            "names": names,
            "dir": listed,
            "all": self.normalize.repr(namespace.get("__all__", "<none>")),
            "items": items,
        }


class _Observation:
    """One observation of one program: the imports, the modules, then the probes."""

    def __init__(self, root: str, spec: Mapping[str, Any]) -> None:
        self.normalize = _Normalizer(root)
        self.describe = _Describer(self.normalize)
        self.modules: List[List[str]] = list(spec["modules"])
        self.probes: List[Mapping[str, str]] = list(spec["probes"])
        self.call_seconds = float(spec.get("call_seconds", 2.0))
        self.prefixes = {name.split(".")[0] for _, name in self.modules}
        self.namespace: Dict[str, Any] = {}
        self.timed_out = False

    def project_modules(self) -> Set[str]:
        return {name for name in sys.modules if name.split(".")[0] in self.prefixes}

    def run(self) -> Record:
        record: Record = {"imports": [self.import_module(a, n) for a, n in self.modules]}
        record["modules"] = self.describe_project()
        record["probes"] = []
        for probe in self.probes:
            if self.timed_out:
                break
            record["probes"].append(self.probe(probe))
        record["timed_out"] = self.timed_out
        record["modules_after"] = {} if self.timed_out else self.describe_project()
        record["project_modules"] = sorted(self.project_modules())
        return record

    def import_module(self, alias: str, name: str) -> Record:
        before = self.project_modules()
        entry: Record = {"module": name}
        with _captured(entry, self.normalize):
            try:
                self.namespace[alias] = importlib.import_module(name)
                entry["ok"] = True
            except (MemoryError, OutputLimit):
                raise
            except BaseException as error:  # noqa: BLE001 - the program's own failure is data
                entry["exception"] = self.normalize.exception(error)
        entry["new_modules"] = sorted(self.project_modules() - before)
        return entry

    def describe_project(self) -> Record:
        described: Record = {}
        for name in sorted(self.project_modules()):
            try:
                described[name] = self.describe.module(sys.modules[name])
            except (MemoryError, OutputLimit):
                raise
            except BaseException as error:  # noqa: BLE001 - describing must not end the run
                described[name] = {"describe_raised": self.normalize.exception(error)}
        return described

    def attempt(self, entry: Record, produce: Callable[[], Any]) -> Tuple[bool, Any]:
        """Run ``produce`` under the time limit; record in ``entry`` how it failed, if it did."""
        try:
            with _time_limit(self.call_seconds):
                return True, produce()
        except CallTimeout:
            self.timed_out = True
            entry["timeout"] = True
        except (MemoryError, OutputLimit):
            raise
        except BaseException as error:  # noqa: BLE001 - the program's own failure is data
            entry["exception"] = self.normalize.exception(error)
        return False, None

    def outcome(self, entry: Record, produce: Callable[[], Any]) -> None:
        """Run ``produce`` and record its value, or how it failed, in ``entry``."""
        produced, value = self.attempt(entry, produce)
        if produced:
            entry["value"] = self.normalize.repr(value)
            entry["type"] = type(value).__qualname__
            entry["pickle"] = self.pickled(value)

    def pickled(self, value: object) -> Record:
        try:
            data = pickle.dumps(value)
        except (MemoryError, OutputLimit):
            raise
        except BaseException as error:  # noqa: BLE001 - unpicklable values are data
            return {"dumps": self.normalize.exception(error)}
        try:
            back = pickle.loads(data)  # noqa: S301 - the data was pickled just above
        except (MemoryError, OutputLimit):
            raise
        except BaseException as error:  # noqa: BLE001
            return {"dumps": "ok", "loads": self.normalize.exception(error)}
        return {"dumps": "ok", "loads": "ok", "repr": self.normalize.repr(back)}

    def probe(self, probe: Mapping[str, str]) -> Record:
        kind = probe["kind"]
        entry: Record = {"kind": kind}
        if kind == "calls":
            entry["target"] = probe["target"]
            entry["calls"] = self.calls(entry, probe["target"], probe["arguments"])
            return entry
        namespace = self.namespace
        with _captured(entry, self.normalize):
            if kind == "value":
                entry["expression"] = expression = probe["expression"]
                self.outcome(entry, lambda: eval(expression, namespace))  # noqa: S307
            else:
                entry["source"] = source = probe["source"]
                self.attempt(entry, lambda: exec(source, namespace))  # noqa: S102
        return entry

    def calls(self, entry: Record, target: str, arguments: str) -> List[Record]:
        """Each call of ``target`` with one of the argument tuples ``arguments`` evaluates to."""
        namespace = self.namespace
        with _captured(entry, self.normalize):
            found, function = self.attempt(entry, lambda: eval(target, namespace))  # noqa: S307
            listed, argument_sets = self.attempt(
                entry, lambda: list(eval(arguments, namespace))  # noqa: S307
            )
        if not (found and listed):
            return []
        calls: List[Record] = []
        for given in argument_sets:
            if self.timed_out:
                break
            passed = copy.deepcopy(given)
            call: Record = {"arguments": self.normalize.repr(passed)}
            with _captured(call, self.normalize):
                self.outcome(call, lambda: function(*passed))
            if not self.timed_out:
                call["arguments_after"] = self.normalize.repr(passed)
            calls.append(call)
        return calls


def observe(root: str, spec: Mapping[str, Any]) -> Record:
    """Observe the project at ``root`` as ``spec`` directs; run it with the root on ``sys.path``."""
    sys.path.insert(0, root)
    os.chdir(root)
    sys.dont_write_bytecode = True
    return _Observation(root, spec).run()


def _observe_into(descriptor: int, root: str, spec: Mapping[str, Any]) -> Optional[str]:
    """Observe under the memory budget and write the record to ``descriptor``.

    Return ``None`` when the record was written, or the budget that ran out.
    The exception is not kept, and this frame is gone by the time the caller
    writes the fallback, so the traceback cannot hold the observed program's
    allocations alive while the fallback is written.
    """
    # The memory budget is resident memory: the parent samples it to stop a
    # runaway early, and judges the peak this process reports as it exits.
    # Address space is only a safety cap, set well above the budget, that
    # bounds a runaway the sampler misses or a parent too stalled to sample:
    # an interpreter or a program may reserve address space it never touches.
    # Darwin's existing virtual mappings can already exceed a useful absolute
    # RLIMIT_AS, so the cap applies on Linux only.
    if sys.platform == "linux":
        cap = int(spec.get("address_space_bytes", 1024 * 1024 * 1024))
        resource.setrlimit(resource.RLIMIT_AS, (cap, cap))
    reserve = bytearray(1024 * 1024)
    try:
        record = observe(os.path.realpath(root), spec)
        _write_all(descriptor, json.dumps(record, indent=1, sort_keys=True).encode("utf-8"))
        return None
    except MemoryError:
        exhausted = "memory"
    except OutputLimit:
        exhausted = "output"
    del reserve
    return exhausted


def _peak_resident_bytes() -> int:
    """The most resident memory this interpreter has held, in bytes.

    Linux's ``ru_maxrss`` also counts the image ``exec`` replaced, a copy of
    the runner's memory, so Linux reads ``VmHWM``, which counts this image
    only. Darwin's ``ru_maxrss`` counts this image only, in bytes.
    """
    if sys.platform == "linux":
        with open("/proc/self/status", "rb") as status:
            for line in status:
                if line.startswith(b"VmHWM:"):
                    return int(line.split()[1]) * 1024
        raise OSError("/proc/self/status has no VmHWM")
    elif sys.platform == "darwin":
        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    else:
        raise RuntimeError(f"Cannot measure peak resident memory on {sys.platform}")


def _report_peak(descriptor: int) -> None:
    """Write the peak resident memory to ``descriptor``: registered first, so it runs last at exit."""
    try:
        _write_all(descriptor, str(_peak_resident_bytes()).encode("ascii"))
    finally:
        os.close(descriptor)


def _write_all(descriptor: int, data: bytes) -> None:
    view = memoryview(data)
    while view:
        view = view[os.write(descriptor, view) :]


def main(argv: Sequence[str]) -> int:
    root, spec_path, out_path, peak_path = argv
    # Diagnostics only: the runner sends SIGUSR1 just before it kills an
    # observer over its memory budget, to log where the program was. The
    # stack goes to this process's stderr file, never to what the program sees.
    faulthandler.register(signal.SIGUSR1, all_threads=True)
    # Report the peak after the program's own exit handlers, which may also
    # allocate. A failure here leaves the report empty, which the runner
    # treats as the observer failing.
    peak = os.open(peak_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
    atexit.register(_report_peak, peak)
    with open(spec_path, encoding="utf-8") as handle:
        spec = json.load(handle)
    # Open the output before the budget applies, so that recording an
    # exhausted budget needs no new descriptor, buffer or encoder.
    descriptor = os.open(out_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
    try:
        exhausted = _observe_into(descriptor, root, spec)
        if exhausted is not None:
            fallback = _RESOURCE_RECORDS[exhausted]
            os.ftruncate(descriptor, 0)
            os.lseek(descriptor, 0, os.SEEK_SET)
            if os.write(descriptor, fallback) != len(fallback):
                raise OSError(f"short write of the {exhausted} resource record")
    finally:
        os.close(descriptor)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
