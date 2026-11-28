# Performance

With default settings, Towel 2.0 took 3.5 seconds on Python’s `difflib.py`,
5 minutes 43 seconds on its own source, and 1 hour 41 minutes on NetworkX.
The number of changes matters as well as the size of the input.

On this page:

- [How long it takes](#how-long-it-takes)
- [Keeping a run short](#keeping-a-run-short)
- [Memory](#memory)
- [Why some projects take longer](#why-some-projects-take-longer)
- [Earlier measurements](#earlier-measurements)

## How long it takes

Each cell gives wall time for one complete `towel dry` run with the published
2.0 wheel. Relaxed mode with types is the default.

| Target | Python lines | Relaxed, types | Relaxed, `--no-types` | Strict, types | Strict, `--no-types` |
| --- | ---: | ---: | ---: | ---: | ---: |
| `difflib.py` | 2,056 | 3.5 s | 1.5 s | 3.3 s | 1.4 s |
| boltons | 17,391 | 35.9 s | 13.2 s | 25.6 s | 10.4 s |
| Click | 12,727 | 29.3 s | 17.1 s | 24.8 s | 12.0 s |
| Towel 2.0 (`src/towel`) | 81,938 | 5m 43s | 3m 07s | 3m 19s | 1m 40s |
| Pygments | 128,213 | 2m 42s | 1m 03s | 1m 15s | 39.6 s |
| NetworkX | 197,750 | 1h 41m 37s | 42m 19s | 1h 07m 05s | 30m 56s |
| Sphinx | 87,712 | 18m 29s | 1m 32s | 12m 01s | 1m 05s |

The 28 runs used a shared Apple M5 Max (18 cores, 128 GiB) with macOS 26.5.1
and CPython 3.13.7. They ran one at a time. Each wrote to a fresh directory or
file, with formatting enabled, automatic worker selection and cross-module
extraction off. Size counts physical lines in the target’s Python files.
The five upstream projects used their v2.0 release-manifest revisions.
NetworkX includes its in-package tests. Pygments used the manifest’s
`--exclude examplefiles` to skip deliberately invalid fixtures.

On NetworkX both relaxed runs applied 793 refactorings across 266 files.
The typed run also started under heavier host load, so the difference in
wall time includes more than the cost of checking. On Sphinx, the typed
runs applied 42 refactorings in relaxed mode and 27 in strict mode. Both
untyped runs applied zero. Ruff rejected helpers missing return annotations.

## Keeping a run short

- **`--no-types`** skips type checking. Use it where the project does not
  require verified types. It can change which helpers Towel accepts.
- **`--time-limit SECONDS`** gives up after that long, writes nothing and exits
  124. Writing, once started, always finishes.
- **`--max-refactorings N`** stops after `N` changes; review, commit and run again.
- **A smaller target**: one package, or `--exclude` for tests and generated code.
- **`towel preview --quick`** lists likely candidates in seconds, without the
  checks; it is a sketch, not the result.

A complete `preview` does all the work of `dry` and then discards it. If you
mean to keep the result, run `dry` into a copy or on a branch instead of
previewing first.

## Memory

The largest memory sample in these runs was 15.8 GiB for NetworkX in strict
mode without types. The main process alone peaked at 2.1 GiB. The measurement
summed resident memory across the process tree every 250 ms, so it counts
shared pages more than once and can miss short peaks. Towel forks up to eight
analysis workers by default. On a smaller machine, use `--jobs 1` or
`TOWEL_WORKERS=1` to reduce memory use.

## Why some projects take longer

Towel compares blocks within each file pairwise, so a few large modules full
of near-identical methods cost more than many small ones. `--min-lines` raises
the smallest block considered, and `--max-pairs` caps the pairs one analysis
compares, leaving out the largest groups of similar blocks with a warning.
Within a single function, Towel retains up to 1,024 blocks that could
match another block of the function. This bounds the work on
long runs of similar statements. Use `--explain` to locate a limited search.

After each change, Towel analyzes the changed files again because one
extraction can expose another. In a typed project it also checks the change.
Relaxed mode often finds more to extract and repeats this work more often.
For example, on NetworkX with types enabled, strict mode accepted 537
refactorings and finished about 35 minutes sooner than relaxed mode.

## Earlier measurements

In a pre-2.0 native run at `8cb8b8c`, Towel took 35 seconds on its own source
with type checking and formatting disabled. Native timings use macOS;
the release-corpus timing below uses a Docker Linux VM.

The Sphinx-only rerun at `29454ab` took 5,660 s (about 94 minutes) and changed
55 files. It ran alone in a Docker Linux VM with 18 cores and 8 GB of memory,
using Python 3.12, `TOWEL_WORKERS=1`, `--cross-module`, and default typing
(mypy and Pyright both strict). These are measured conditions, not minimum
resource requirements or time guarantees.

The [performance measurements through 1.949](maintainers/PERFORMANCE_HISTORY.md#historical-end-to-end-timings)
record both the run on Towel’s own source and the Sphinx rerun.

[Documentation index](README.md)
