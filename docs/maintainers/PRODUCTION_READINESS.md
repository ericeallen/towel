# Production readiness

[Maintainers' records](README.md) · [Documentation index](../README.md)

The [October 2 preservation decision](../design/DECISIONS.md#2026-10-02-reflection-and-self-instrumentation-are-outside-the-preservation-contract)
removes reflection and self-instrumentation guarantees. Validation and repair
records below retain the source, contract and results of their dated runs;
they are not evidence of those retired protections in the current code.

For completed validation and publication records, see the
[GitHub release history](https://github.com/ericeallen/towel/releases).
The dated preparation and publication checkpoints below retain their original
source identities, measurements and validation scope.

## 2.0.2 preparation, November 30, 2026

The [2.0.2 changelog](https://github.com/ericeallen/towel/blob/main/CHANGELOG.md#202)
lists the three fixes reviewed for this patch. Its release campaign runs the
corpus with every row pinned to a full commit, and accepts a corpus failure
that predates Towel only under the
[standing rule](RELEASING.md#corpus-failures-that-predate-towel).

## 2.0.1 preparation, November 26, 2026

The [2.0.1 changelog](https://github.com/ericeallen/towel/blob/main/CHANGELOG.md#201)
lists the seven fixes reviewed for this patch. Its release campaign tests the
versioned source with main's updated CI workflow and dependency lock.

## 2.0 preparation checkpoint, November 18, 2026

**2.0** makes relaxed mode the default: Towel assumes a program does not
depend on when Python frees objects, on side effects of reading values, or on
module names being rebound while a helper runs, and in return extracts more
and writes plain calls. `--strict` keeps 1.949's guarantees. 2.0 also supports
Python 3.14 and 3.15, on which strict mode's lifetime proofs are not certified
and it declines what they cover.

The release campaign validates both modes: the full suite and coverage on
Python 3.11–3.15, the full suite with `--towel-strict` on 3.13 and 3.15, both
differential fuzz families in both modes, ten clean-wheel smokes, self-dogfood
in both modes, and the 141-project corpus twice, relaxed and strict. Following
the maintainer's ruling of November 15, 2026, a corpus project whose tests
relaxed mode changes is not a release blocker if such projects are rare and
each is traced to a named assumption of relaxed mode, with strict mode leaving
its suite unchanged in the same run; the harness's `RELAXED_ASSUMPTION`
verdict records that review. Any other change is a defect.

At this checkpoint the candidate had passed integration testing only (three
full runs on `1bf3da59` without failures, and a full `--towel-strict` run on
Python 3.13 one test-only commit before the final integration candidate
`eabb9d47`). The release candidate adds the repairs for the failures found on
Python 3.11 and 3.12 and the documentation audit's corrections. The release
campaign on that candidate, remote CI and publication had not started. Their
results are recorded with the release, not in this file.

## 1.949 published release, November 10, 2026

Towel **1.949** is published on [PyPI](https://pypi.org/project/code-towel/1.949/)
and [GitHub](https://github.com/ericeallen/towel/releases/tag/v1.949) from
`14dc1641b79e76cde8828c370eabad955a6b09f4`, tagged `v1.949`. Its runtime was
validated on campaign source `ae2e946d3030f985b872ea6b9fba0f25b2ce3dd4`. The
release commit changes only nine Markdown files, so both distributions were
rebuilt from it through the documented prose-only path, with the campaign's
pinned tools, and rechecked. The `ae2e946` archives were never published. The
repository evidence verifier accepted the combined local records, all five
[GitHub CI jobs](https://github.com/ericeallen/towel/actions/runs/42526205930)
passed on the release commit, and the live default-branch gate passed before
tagging.

| Python | Local passed / skipped (`ae2e946`, macOS) | GitHub CI passed / skipped (`14dc164`, Linux) | Passing subtests in each run | Line coverage |
| --- | ---: | ---: | ---: | ---: |
| 3.11 | 11,277 / 335 | 11,206 / 337 | 45 | 93% |
| 3.12 | 11,479 / 203 | 11,409 / 205 | 45 | 94% |
| 3.13 | 11,466 / 223 | 11,392 / 225 | 45 | 94% |

Native quality and strict typing, Bandit, dependency audits, strict Twine,
distribution-content and credential-pattern checks passed. Installed-wheel macOS
integration passed 188 tests locally and in CI. Six clean-wheel smoke checks
covered bare and formatter/checker-extra installations across Python 3.11–3.13.
The exact rebuilt source archive passed 133 documentation tests, and all five
Mermaid diagrams rendered. Differential grammar and scope fuzzing on Linux, from
fresh seeds, completed 10,340 runs: 4,798 equivalent, 5,511 unchanged,
31 inconclusive and zero failures. Self-dogfood applied five refactorings across
five files and passed strict typing and the Python 3.13 suite. All 111 generated
runtime files were unchanged by testing.

All **141 corpus projects completed** on Linux under the default typing policy:
**75 PASS, 61 NO_CHANGE and five reviewed import-ambiguity refusals (invoke,
isort, towel-v1.414, towel-v1.618 and towel-main)**. Docker reported
`OOMKilled=false`. This is not a claim that all upstream suites were clean:
20 projects had pre-existing baseline failures, and three explicit no-types
fallbacks were reviewed separately. 1.948's two warning-location limitations no
longer occur: Beautiful Soup passes and Pluggy is unchanged. Fewer projects
change than under 1.948 because of the new usefulness check. The weekly
Ecosystem workflow on the release commit reported the same five refusals and
three failures before Towel ran, as it did on 1.947. Those three projects are
Black, Werkzeug and python-dateutil, whose reviewed dependency pins and timezone
archive that workflow does not yet apply.

PyPI received the validated distributions on November 10, 2026, at 02:56 UTC.
Both downloaded files matched the validated SHA-256 hashes
(`a008bc93a2b9aa938b5dec5c8cc9b30d6cb221a6ca21e6c641cc6ca333372b10` for the wheel,
`b9065b8d7bdbbeff1b7595254557c72569a7ac808671c5ed11e3ee5388aa85e9` for the sdist),
and so did the assets of the GitHub release, created November 13, 2026, at
00:31 UTC. PyPI's description matched the frozen README, all 14 README
documentation links resolved at the tag, and a fresh PyPI installation passed
its CLI checks. No performance claim is made for this release.

## 1.949 preparation checkpoint, November 8, 2026

Towel **1.949** is an unpublished candidate. The product-experience and maturity
fixes are implemented: complete rendered-helper usefulness checks, concise and
structured CLI results, bounded runs, cancellation reporting, copy-first naming,
a runnable adoption tutorial, a documented compatibility contract and focused
installed-wheel macOS CI. See the [changelog](https://github.com/ericeallen/towel/blob/main/CHANGELOG.md#1949).

Local testing is in progress. This checkpoint does not claim a completed
exact-candidate release campaign, new runtime benchmarks, remote CI or
publication. Earlier passing tests and measurements retain their own source and
version identities. Freeze the final candidate and complete the
[release procedure](RELEASING.md) before publication; retain final outcomes and
artifact identities outside the shipped source. **1.948 remains the latest
published release.**

## 1.948 published release, November 7, 2026

Towel **1.948** is published on [PyPI](https://pypi.org/project/code-towel/1.948/)
and [GitHub](https://github.com/ericeallen/towel/releases/tag/v1.948) from
`31c6a79fc3dfe71f58a5d5ba80bb58eeb8e8b512`, tagged `v1.948`. That commit corrects
the shipped README, security policy and guides of the November 5 freeze `a246c06`,
which still described 1.948 as unpublished. Because those files ship in both
distributions, the complete release campaign ran again on `31c6a79` and its
rebuilt artifacts; `a246c06` was never published. The repository evidence
verifier accepted the complete local records, all four
[GitHub CI jobs](https://github.com/ericeallen/towel/actions/runs/42404340696)
passed on that exact commit, and the live default-branch gate passed before
tagging.

| Python | Local passed / skipped | GitHub CI passed / skipped | Passing subtests in each run | Line coverage |
| --- | ---: | ---: | ---: | ---: |
| 3.11 | 11,096 / 337 | 11,098 / 335 | 45 | 93% |
| 3.12 | 11,299 / 205 | 11,301 / 203 | 45 | 94% |
| 3.13 | 11,282 / 225 | 11,284 / 223 | 45 | 94% |

Native quality and strict typing, dependency audits, strict Twine,
distribution-content and credential-pattern checks passed. Six clean-wheel smoke
checks covered bare and formatter/checker-extra installations across Python
3.11–3.13. The exact source archive passed 129 documentation tests, and all five
Mermaid diagrams rendered. Differential grammar and scope fuzzing completed 9,400
runs: 4,326 equivalent, 5,030 unchanged, 44 inconclusive and zero failures.
Self-dogfood applied 28 refactorings across 19 files and passed strict typing and
the Python 3.13 suite; all 108 generated runtime members were unchanged by testing.

All **141 corpus projects completed**: **90 PASS, 44 NO_CHANGE, five reviewed
import-ambiguity refusals (invoke, isort, towel-v1.414, towel-v1.618 and
towel-main) and two BROKEN_KNOWN warning-location limitations (Pluggy and
Beautiful Soup)**. Docker reported `OOMKilled=false`. This is not a claim that all
upstream suites were clean: 20 projects had pre-existing baseline failures, and
three explicit no-types fallbacks were reviewed separately. Every outcome matched
the reviewed run on `a246c06`, whose runtime source is identical.

PyPI received the validated distributions on November 7, 2026. Both downloaded
files matched the validated SHA-256 hashes
(`980da6fc5fce3c4470651c7d0a1908a0a9b65b8f5129e0eeec51bacc37afa394` for the wheel,
`352fc5fabb2b66fd20ea1873cfc344aed02d768703311aa814e5e1028af0e9b2` for the sdist),
PyPI's description matched the frozen README, all 23 README documentation links
resolved at the tag, and a fresh PyPI installation passed its CLI checks. No
performance-restoration claim is made for this release.

## 1.948 preparation checkpoint, November 5, 2026

Towel **1.948** is prepared for validation and is not yet published. It repairs
four silent `dry` miscompilations in 1.947 and corrects CLI help, cost reporting
and progress behavior; see the [changelog](https://github.com/ericeallen/towel/blob/main/CHANGELOG.md#1948).

The final versioned source still requires the complete Python 3.11–3.13
suites and coverage, quality and dependency checks, differential fuzzing,
clean-wheel and source-archive checks, diagrams, self-dogfood, credential scan,
141-project corpus and consumer/performance review. The evidence gate,
exact-commit remote CI and publication checks also remain pending. Results
from earlier source trees do not certify this candidate. Record completed
outcomes externally with the exact artifacts so validation does not change
the source being validated; see the [release procedure](RELEASING.md).

## 1.947 published release, October 26, 2026

Towel **1.947** is published on [PyPI](https://pypi.org/project/code-towel/1.947/)
and [GitHub](https://github.com/ericeallen/towel/releases/tag/v1.947) from
`8a853126f5499eb11dfa04fbe304dc332dc5ef73`, tagged `v1.947`.
The existing repository evidence verifier accepted the complete local release
records before publication. All four
[GitHub CI jobs](https://github.com/ericeallen/towel/actions/runs/40312460216)
then passed on that exact commit.

| Python | Local passed / skipped | GitHub CI passed / skipped | Passing subtests in each run | Line coverage |
| --- | ---: | ---: | ---: | ---: |
| 3.11 | 11,034 / 337 | 11,036 / 335 | 45 | 93% |
| 3.12 | 11,237 / 205 | 11,239 / 203 | 45 | 94% |
| 3.13 | 11,220 / 225 | 11,222 / 223 | 45 | 94% |

Native quality and strict typing, Linux typing, dependency audits, strict Twine
and distribution-content checks passed. Six clean-wheel smoke checks covered
bare and formatter/checker-extra installations across Python 3.11–3.13.
The exact source archive passed 126 documentation tests, and all five Mermaid
diagrams rendered. Differential grammar and scope fuzzing completed 9,400 runs:
4,361 equivalent, 5,009 unchanged, 30 inconclusive and zero failures.
Self-dogfood applied 28 refactorings across 19 files, reached a fixed point,
and passed strict typing and the Python 3.13 suite; all 108 generated runtime
members were unchanged by testing.

All **141 corpus projects completed**: **89 PASS, 45 NO_CHANGE, five reviewed
import-ambiguity refusals and two BROKEN_KNOWN warning-location limitations**.
There were no timed-out or signal-terminated phases, and Docker reported
`OOMKilled=false`. This is not a claim that all upstream suites were clean:
19 projects had pre-existing baseline failures. Three explicit no-types
fallbacks were reviewed separately from type-verified transformations:
prompt-toolkit and typing_extensions preserved their original test outcomes,
while Trio made no changes.

The five refusals were invoke, isort, towel-v1.414, towel-v1.618 and towel-main.
Each exited with status 1, changed zero files, and produced a refusal log
identical to the prior 1.946 gate at the same consumer revision. The Towel
entries expose a harness coverage limitation: the executing candidate occupies
the same installed package name as the separate target checkout, so import
analysis refuses the ambiguity. These entries do not demonstrate successful
self-refactoring; the separate self-dogfood result above does. Pluggy and
BeautifulSoup introduced only their manifest-listed warning-filename failures.

The corpus used one project worker and one Towel worker, six CPUs, 6 GiB RAM
and no swap. Sphinx passed its 2,389 tests and 36 skips before and after
45 refactorings in 16 files; refactoring took 5,738.25 seconds. PrettyTable
retained all 338 passing tests with 47.82 seconds of refactoring, and Croniter
retained all 248 with 1,246.14 seconds. The last live memory peak observation
was 5.67 GiB, not a final lifetime peak: final cgroup counters were unavailable
after shutdown. The final container state and completed phase results establish
that this campaign finished without an OOM termination. The interrupted host
collector's records were recovered from the completed container without
rerunning the workload.

The [controlled full-CLI comparison](PERFORMANCE_HISTORY.md#1947-published-release-comparison)
with 1.946 observed mean increases of 2.58% for Click, 8.84% for Rich and 1.25%
for Voluptuous. All distinct generated outputs matched their original consumer
test outcomes. Two samples per version on a shared host do not establish
statistical significance or a general speed improvement.

Both services' downloaded distributions matched these validated SHA-256 hashes:

```text
11c0a735b9730db6d0b635d3440a22891d79e881bb4dd7682c99210b367a2bd4  code_towel-1.947-py3-none-any.whl
1feed54607c7fcb108e7664eb7e193fdd22a0d9a5b5763f79b36c50115efe45b  code_towel-1.947.tar.gz
```

PyPI's description matches the frozen README. A fresh uncached PyPI installation
verified the installed runtime bytes, CLI preview, an actual refactoring and
preserved executable behavior. All 22 version-pinned README documentation URLs
and their fragments resolved at the tag. The immutable tagged documents retain
their preparation checkpoints; this default-branch record adds the completed
outcomes. Publication initially left the default branch at 1.792; that stale
GitHub front page did not alter the tag or either distribution. The subsequent
documentation correction adds a default-branch publication gate.

## 1.947 preparation checkpoint, October 24, 2026

Candidate `877b37578b79434c1eb473a49f0ae54516679276` completed its Linux
Python 3.11–3.13 full suites and coverage, 9,400 differential runs with zero
failures, six wheel smoke checks, 126 sdist documentation checks and self-dogfood
validation. Its dependency audit also passed with filelock 4.2.4. Those results
remain evidence for that exact source.

After the corpus workspace permissions were repaired without changing the
candidate, the resumed corpus stopped at PrettyTable's refactor timeout. It had
86 completed reports: 60 `PASS`, 23 `NO_CHANGE`, one `BROKEN_KNOWN`, one `CRASH`
and one `TIMEOUT`. PrettyTable's baseline passed 338 tests; no transformed-suite
result was available from the timed-out run. The corpus is incomplete and does
not clear release acceptance.

The [bounded investigation](PERFORMANCE_HISTORY.md#1947-prettytable-warning-classifier-repair)
identified repeated parsing caused by an overly conservative warning classifier.
Its narrow runtime correction requires a fresh candidate and complete release
gates. The isolated completed diagnostic does not transfer earlier gate results
or establish a controlled performance ratio. Consumer/performance review,
exact-commit remote CI and publication remain pending at this checkpoint;
final validation outcomes are retained externally with the exact artifacts.

## 1.947 preparation checkpoint, October 23, 2026

The single-pass-loop scope-oracle correction required no runtime change. Its
replacement candidate `575abcc` completed the Linux Python 3.11–3.13 matrix
and artifact checks, then stopped in grammar fuzzing on binding-form seed
`10060797319587863840408861851`. Both original and transformed programs grow
the iterated list without bound, before extracted code is reached; each
independently exhausted a 256 MiB container. This identifies a harness
containment defect, not evidence of a Towel behavior change.

The harness now bounds observation memory/output and runs the original first,
skipping the transformed observer when the original cannot finish. Controls
retain detection of transformed-only exhaustion and unexpected exits. The
[release procedure](RELEASING.md#1947-preparation-checkpoint-october-23-2026)
records the limits and platform qualifications. This correction requires a new
freeze and fresh validation; the preceding results do not certify the replacement.
The full corpus, consumer/performance review, exact-commit remote CI and
publication remain pending. Final validation outcomes are retained externally.

## 1.947 preparation checkpoint, October 22, 2026

The interrupted `0695378` grammar campaign reported a scope difference at
binding-form seed `94085730748536952`. Bounded reproduction confirmed an oracle
defect: names read by attribute/subscript comprehension targets were treated as
comprehension bindings. This rejected a valid retained local and could hide real
scope changes involving those reads. The corrected oracle distinguishes the
target's actual bindings; regressions cover accepted correspondence and changed
receivers/bindings. The case's executed observations agree before and after
refactoring. No runtime source change was needed.

The development dependency refresh and differential harness correction require
a replacement freeze. Completed `0695378` checks retain their original identity;
full release validation, consumer/performance review, exact-commit remote CI and
publication remain pending for the replacement candidate. See the
[release procedure](RELEASING.md#1947-preparation-checkpoint-october-22-2026).

## 1.947 candidate 59aafb1: corpus stop

Frozen source `59aafb189f1d3feb2f97c433dabbf77815bb5a36`, numbered **1.947**,
completed the following Linux checks before its corpus exposed a runtime
performance defect:

| Python | Passed | Skipped | Passing subtests | Line coverage |
| --- | ---: | ---: | ---: | ---: |
| 3.11.17 | 10,735 | 318 | 45 | 93% |
| 3.12.15 | 10,919 | 205 | 45 | 94% |
| 3.13.16 | 10,902 | 225 | 45 | 94% |

That source also completed 9,400 differential runs with zero failures: 4,471
transformed/equivalent, 4,890 unchanged and 39 inconclusive. It passed six
bare/extras wheel smoke checks and 126 sdist documentation checks. Self-dogfood
applied 28 refactorings across 19 files; the generated source passed strict
mypy and 10,902 tests. These results retain their exact source identity; they
do not transfer to the runtime repair described below.

The 141-project corpus was intentionally stopped after **eight completed
project results**. Its exit status 143 is an intentional termination, not an
out-of-memory result. More-itertools's completed refactor took 474.037 seconds
and retained all 914 consumer tests. Diagnostics traced repeated lexical scans
to the definition-time builtin-mapping guard: 2,988 calls over five exact
source strings, 99.8327% repeated. The independently verified published 1.946
wheel completed the same case with byte-identical Python output. Partial
profiles identify the cause but do not establish a production speed ratio.
See the [performance investigation](PERFORMANCE_HISTORY.md#1947-large-module-builtin-guard-repair).

The repaired guard conservatively covers all explicit module/global fallback
reads and implicit import/class lookups under possible mapping replacement,
including wildcard imports exporting `__builtins__` through `__all__` and
ordinary `receiver.__builtins__` stores/deletions anywhere in the analyzed
program. One fresh analysis-owned boolean carries the program-wide hazard;
excluded runnable files count, and unknown input cannot establish absence.
See the [evaluation-scope policy](../design/GENERATED_CODE_RULES.md#arguments-and-evaluation).
A separate source-local memo reuses only the immutable source/parser-dependent
builtin-mapping verdict within a weakly owned scope analyzer, with one source and an 8 MiB source-storage budget per
analyzer. Warning-capable sources and disabled
memoization retain ordinary computation; no AST or block fact is retained.
The global lexical cache limits and behavioral contract are unchanged. At
this repair-preparation checkpoint, the changed runtime still required a fresh
freeze and complete release validation. All `59aafb1` results and stopped-corpus
diagnostics remain in `/private/tmp/towel-release-1947-final-validation/`,
separate from final
source/artifact acceptance and publication outcomes recorded externally.

## 1.947 preparation checkpoint, October 19, 2026

This source targets **1.947**, selected for the seven audit repairs after
published 1.946. At this preparation checkpoint the final versioned candidate
had not been frozen, its release gates remained pending, and no 1.947 tag or
publication was claimed. Final outcomes are recorded externally with the exact
artifacts, CI and PyPI. See the [release procedure](RELEASING.md#1947-preparation-checkpoint-october-19-2026).

The preceding repair source was
`2027689f263ff781a9172320a3afa9f6080d0911`, with **1.946 metadata**:

| Repair check | Source-bound result | Scope limit |
| --- | --- | --- |
| Linux Python 3.13.16 `just ci` | 10,901 passed, 226 skipped, 45 passing subtests; 94% line coverage; quality, installed-pins audit and wheel/sdist build passed | Not the final 1.947 source or its complete interpreter matrix |
| Native macOS focused regression matrix | 194 passed, zero skips each on Python 3.11.14, 3.12.12 and 3.13.7 | Scoped regressions, not full native suites |
| Fresh bare repair wheel | 33 cases passed, 11 per interpreter; all 107 tracked runtime files matched `2027689` byte for byte | Local wheel still numbered 1.946; no extras or publication claim |
| Seeded differential sample | Seeds 20261019–20261118; 370 runs: 114 transformed/equivalent, 254 unchanged, two inconclusive, zero failures | Unchanged/inconclusive runs are not transformed-program coverage; not the required full release fuzz campaigns |

The complete Linux suite included the watchdog tests with a functioning process
observer. Native macOS watchdog observation remained blocked by the environment's
`ps` permission; the assertion was retained. Coverage was 30,723 statements with
1,982 missed, above the unconditional 85% floor. No known dependency
vulnerabilities were reported by that source's installed-pins audit.

The local repair wheel comparison above is distinct from publication identity:
the independently downloaded **published 1.946** wheel has SHA-256
`090c158f8dbd6795dbbe7e18d0bcffbbb884141f16d04100663c8d4ccc45c0cd`,
and its 107 runtime files match **`a1355ab`**. Its runtime is not `2027689`.
GitHub's `v1.946` ref resolves to
`4b95c0ae1bef211574f747775b49e3422b08e5ce`; runtime-file matching alone does
not identify all packaging and documentation bytes with the audited source.

Repair-session native singleton measurements (Python 3.13.7, one worker,
pair budget one) were 0.00527, 0.01021 and 0.01768 seconds for 160, 320 and
640 statements, with zero proposals. Eligible two-function observations improved
1.657 → 0.226 seconds at 160 and 11.092 → 1.116 seconds at 320. These are host
observations, not portable thresholds or new full-command release benchmarks.
Ten eligible comparisons and the retained Rich 15.0.0 `rich/panel.py` fixture
preserved ordered pairs, proposals and rendered bytes at engine source
`631b6fd`; later repair commits changed renaming, headers and Ruff recovery.
The Rich fixture had 86 ordered pairs, one proposal and two replacements; it
stayed serial even with the workers setting at two.

The final 1.947 full Python 3.11–3.13 matrix and coverage, complete corpus,
consumer/performance review, exact artifact checks and completed release
verification remained pending at this checkpoint. Earlier 1.946/1.792 evidence
below cannot satisfy those gates for changed release contents. The standing
never-push rule also blocked exact-commit remote CI, remote tagging and the
publication sequence; local preparation did not bypass those steps.

## Current publication status, October 18, 2026

This dated checkpoint retains its historical preparation status. The October 19
verification above establishes publication of 1.946, without relabelling these
older source-bound measurements as final 1.947 results.

The maintainer extended 1.946 to include per-analysis source-correspondence
memoization and requested fresh Python 3.11–3.13 suites and cache-on/off output
comparisons. The implementation reuses only successful proofs for explicitly
owned immutable trees; caller trees and materialization remain fresh, and
optional immutability checking detects a changed warmed owner. Earlier profiles,
including Rich +7.6% at `0b3494c`, predate this change. No speedup is claimed.

The completed local matrix and output checks are recorded below, including
the corrected navigation failure and the blocked watchdog observer. The historical
results below retain their source identities. Publication remains unverified
pending live PyPI/GitHub and uploaded-artifact readback. See the
[publication checkpoint](RELEASING.md#1946-publication-checkpoint-october-18-2026)
and [October 18 profile](RELEASE_1_946.md#where-the-remaining-time-goes-profiled-on-0b3494c).

## Scoped source-proof memo: local validation, October 18, 2026

The memo is implemented in the prepared 1.946 source. It shares only successful
source-correspondence proofs for explicitly registered immutable analysis trees,
with source and parser-limit identity. Caller trees remain uncached. Function
and suite identity checks remain independent, as does materialization. Optional
AST immutability checking rejects changes to a warmed owned tree.

The complete native suites ran under coverage, with the pinned development
dependencies and one Towel worker, on macOS:

| Python | Passed | Skipped | Passing subtests | Line coverage |
| --- | ---: | ---: | ---: | ---: |
| 3.11.14 | 10,655 | 315 | 45 | 93% |
| 3.12.12 | 10,838 | 202 | 45 | 94% |
| 3.13.7 | 10,825 | 222 | 45 | 94% |

**These full runs each exited with two failures.** One was a stale documentation
anchor introduced during reconciliation. Both references were corrected, and all
8 navigation tests then passed separately on each interpreter. The remaining
`test_workers_exit_after_the_parent_is_killed` failure is an observer limitation:
this environment refuses execution of `ps` with `PermissionError: Operation not
permitted`, before the test can observe the workers. That test is unchanged and
remains unverified here. No all-green full-suite or complete release-gate result
is claimed. It needs a run in an environment that permits its process observer.

Coverage combined successfully and exceeded the unconditional 85% gate for all
three interpreters: 28,433/30,512 statements on 3.11, 28,530/30,512 on 3.12 and
28,531/30,512 on 3.13. Black checked all 543 files, Flake8 passed, strict mypy
passed all 531 source files, and the declared Bandit medium/high-severity gate
passed. Tools were pytest 9.1.1, coverage 7.16.0, mypy 2.3.1, pyright 1.1.414
and Black 26.5.1.

The new real-engine control reduced four source-proof requests to one underlying
computation; the next analysis proves its source again. Existing caller-mutation
tests were retained unchanged. New controls exercise owner mutation checking,
foreign trees/functions, source and parser changes, warning behavior, disabled
memoization, nested scopes, cleanup and fresh materialization verification.

Four complete CLI branch cases compare identical generated bytes with all
memoization enabled versus disabled, on each supported interpreter. A separate
complete typed/formatted CLI comparison ran over all 28 Python files in
`test_examples`: 23 files changed, and all generated Python bytes matched with
the new proof memo enabled and disabled. The original input remained unchanged;
both runs recorded 113 verified signature attempts and zero signature refusals.
The original type-check baseline contained one error, preserved by both runs.
No new timing benefit, fresh 141-project corpus or remote CI result is claimed.

Raw suite, coverage and example-comparison logs are retained locally under
`/private/tmp/towel-1946-proof-memo.0iBHiS/`. Publication remains unverified;
see the [publication checkpoint](RELEASING.md#1946-publication-checkpoint-october-18-2026).

**Contents**

- [1.947 published release](#1947-published-release-october-26-2026)
- [1.947 candidate 59aafb1 corpus stop](#1947-candidate-59aafb1-corpus-stop)
- [1.947 preparation and prior-source repair checks](#1947-preparation-checkpoint-october-19-2026)
- [1.946 preparation and audited source](#1946-preparation-and-audited-source-october-10-2026)
- [1.792 published release](#1792-published-release-october-8-2026) · [1.792 preparation](#1792-release-preparation) · [Previous published release](#previous-published-release)
- [1.772 release validation](#1772-release-validation-september-26-2026) · [Earlier 1.772 candidate](#earlier-1772-candidate-validation-september-19-2026)
- [1.732 validation](#historical-1732-validation-september-19-2026) · [1.732 candidate](#historical-1732-candidate-run-september-19-2026)
- [September 17–18 corpus](#historical-141-project-corpus-september-1718-2026)
- [1.414 report](#the-1414-report-september-1215-2026) · [Readiness criteria](#what-production-ready-means-here)
- [1.414 repairs](#defects-found-and-repaired-in-this-pass) · [Consumer evidence](#consumer-evidence) · [Ecosystem check](#ecosystem-check)
- [1.414 verification gates](#verification-gates-on-the-1414-tree) · [Historical limitations](#historical-1414-limitations-and-outstanding-work)
- [Measurement environment](#measurement-environment)

## 1.946 preparation and audited source, October 10, 2026

Version **1.946**, named for ln(7) ≈ 1.945910149, is being prepared locally.
The latest full audit applies to frozen source
`9d57b0d25f3ee743e0ce0035ed13df65b2344164`, whose metadata and tested wheel
still said **1.792**. It does not certify the subsequent versioned 1.946
source or distributions. Fresh source-bound release gates, the required
interpreter matrix and corpus, exact-commit CI and publication verification
remain to be completed under the [release procedure](RELEASING.md). No 1.946
tag, upload or publication is recorded here.

The subsequent versioned candidate `a53e351` completed quality, distribution,
six clean-install checks, differential behavior, the Linux Python 3.11–3.13
matrix and self-dogfood gates. Its 141-project corpus stopped after 31 complete
outcomes (20 PASS, 10 NO_CHANGE and one manifest-listed Pluggy difference)
when Voluptuous exposed a material performance defect. The campaign is
incomplete and rejected as release acceptance. All owned workers closed;
the raw partial observations and exact-source gate results are retained under
`~/Knowledge/handoffs/towel/20261010T113508Z-codex-1946-release-validation/`.

A separate bounded replay proved repeated native parsing of the same
warning-free source. The preceding raw-regex guard repair was frozen as
`a6dc6ed` with versioned 1.946 artifacts. Fresh quality, strict typing, exact
archive/RECORD and Twine
checks passed; the complete Voluptuous canary retained 182/182 passes and
40 applications across four files. These checks do not complete release
acceptance or inherit `a53e351`'s matrix/corpus results.

Two completed R,F,F,R cohorts then compared `a6dc6ed` with published `44d7795`:
Voluptuous averaged 90.984 → 87.569 seconds (−3.75%); Click averaged
47.165 → 58.195 seconds (+23.39%). There were two shared-host observations
per source per workload under 2 CPUs, 6 GiB RAM and 12 GiB combined RAM+swap.
Original pairs, 24 displayed Click failure payloads, repeated per-arm outputs
and owned-worker closure matched. Per-CLI CPU is unavailable. Rich has zero
actual samples in this campaign; its fresh cohort and all remaining full
source-bound release gates are pending. Restoration remains unresolved. The
[current record](https://github.com/ericeallen/towel/blob/main/tests/release_evidence/1.946-warning-guard/README.md)
preserves all eight samples and telemetry limits; the earlier comparison below
remains historical. A subsequent backslash-parity repair changes runtime bytes
again: complete paired backslashes no longer cause the guard refusal, while
native diagnostic and cache boundaries remain fixed. Its scoped checks do not
inherit the `a6dc6ed` timings or certify a release. A new final freeze, fresh
complete gates and new source-bound timing evidence remain pending. See the
[parity addendum](PERFORMANCE_HISTORY.md#october-10-backslash-parity-repair) and the [investigation](PERFORMANCE_HISTORY.md#october-10-voluptuous-regression-investigation).

At that audit freeze, the complete canonical suite passed **10,583 tests and
45 subtests**, with 32 skips and eight warnings. Coverage was **93.478046%**
(28,422 of 30,405 statements). Configured strict mypy over 530 files, Black,
Flake8 and the selected medium/high Bandit checks passed. The bounded
credential-shape scan reported no matches; it cannot prove that no secret
exists. The independent behavior lane retained 4,501 equivalent observations,
57 inconclusive observations and 4,842 unchanged cases, with no observed
difference or failed case. Inconclusive and unchanged cases do not establish
transformed-program coverage.

Six fresh pinned Linux consumers used the actual installed default CLI and
unchanged original before/after test commands. Their environment, full
dependency maps, input Git bytes, wheel RECORD, 107 runtime payloads and
531 generated Python outputs matched the retained references. There were
56 local refactoring applications across 30 files. No typing fallback,
confirmation substitution, retry-to-green or oracle waiver was accepted.
These six consumers are a bounded audit, not a new 141-project corpus or
Sphinx validation.

| Consumer | Matching original and transformed suite | Local applications / changed files | Python outputs |
| --- | --- | ---: | ---: |
| attrs | 1,490 passed, one baseline failure, seven skipped, one xfailed | 1 / 1 | 13 |
| Click | 2,035 passed, 24 baseline failures, 24 skipped, one xfailed, 31,000 deselected | 5 / 3 | 17 |
| Packaging | 62,435 passed, 427 deselected | 4 / 4 | 22 |
| Pygments | 5,330 passed, 16 skipped | 26 / 12 | 343 |
| Rich | 948 passed, eight baseline failures, 25 skipped | 15 / 7 | 100 |
| Starlette | 1,247 passed, two baseline failures, two xfailed | 5 / 3 | 36 |

Matching outcomes retain **35 known baseline failure records**, not uniformly
green upstream suites. Failure IDs, reported exception/assertion details and
all retained visible payloads matched. Nine records contain pytest-truncated
hidden portions—one attrs record and eight Rich records—which remain
unverified. The audit independently matched all 2,644 tracked files to Git
before and after, and its owned workers closed. Installed identity snapshots
and actual CLI invocation evidence have their recorded process boundaries;
a separate import probe is not evidence of an import in the CLI process.

The subsequent eight-sample production assessment used the same audited
source and released source `44d7795`, with wheels still numbered 1.792.
Mean complete CLI time was 46.527→56.693 seconds on Click (**21.85% slower**)
and 99.773→177.699 seconds on Rich (**78.10% slower**), with two samples per
source per workload in release/audited/audited/release order. All original
pairs, visible payloads and output references matched, with every runtime
CPU shortfall retained. This is shared-host evidence, not isolated-host
certification; the performance-restoration target remains unmet. All eight
owned containers and measurement workers closed, and source and frozen
instrument bytes stayed unchanged. See [performance details](PERFORMANCE_HISTORY.md#october-10-click-and-rich-assessment),
the [source-bound evidence guide](https://github.com/ericeallen/towel/blob/main/tests/release_evidence/1.946-preparation/README.md)
and [eight-sample record](https://github.com/ericeallen/towel/blob/main/tests/release_evidence/1.946-preparation/measurements.json).

The external raw audit and measurement records are retained under
`~/Knowledge/handoffs/towel/20261009-performance-recovery-01a11b7c/`, including
`audit-r04/root-independent-readback.json` and
`observational-assessments-20261010-rich-r03/combined-independent-final-readback.json`.
The repository evidence guide records that provenance. Earlier rejected
source rounds and failed resource/instrument attempts remain historical;
they were not adopted as acceptance for this freeze.

## 1.792 published release, October 8, 2026

Version 1.792 was published from `44d779563578a32e24f8213fba96f43c6698ab43`.
The [public release record](https://github.com/ericeallen/towel/releases/tag/v1.792)
retains the completed gate results and reviewed artifact hashes. Exact-commit
CI passed all four jobs; the Python 3.11–3.13 matrix passed with 93% line
coverage on each interpreter. The completed 141-project corpus contains 88
matching PASS outcomes, 46 NO_CHANGE outcomes, two known reflection differences
and five controlled zero-write refusals. PASS means matching observed outcomes,
including selected-environment baseline failures, rather than uniformly green
consumer suites. Runtime-only typing fallbacks do not certify typing parity.

The final complete default typed/formatted Packaging comparison used four
samples per version: 39.356 seconds mean for published 1.772 and 39.714 seconds
for 1.792. The 0.91% difference is within approximately 2.8% sample variation;
neither a meaningful speedup nor slowdown is established on this workload.
The dated preparation results below retain their original identities and do
not describe this final release. Subsequent source fixes and proposal work
belong to the prepared 1.946 version and require their own release validation
before publication.

## 1.792 release preparation

This section preserves historical preparation checkpoints. Its pending-stage
statements apply at those checkpoints; the completed release is recorded above.

At the October 7 preparation checkpoint, the parameter, placement and
checker-cache audit follow-ups passed the
complete native Python 3.13.7/macOS suite at `04d2710`: **9,697 passed**, 20 skipped
and 26 passing subtests, with **93%** combined line coverage. Black, flake8,
strict mypy, Bandit and the pinned third-party dependency audit pass. Every
source byte stayed unchanged throughout the native run. Documentation/evidence
updates preserve its runtime and executable-test bytes.

The complete typed/formatted block-memo comparison measures 56.72s without the
memo and 56.70s with it, with identical outputs. No wall-clock improvement is
established. [Retained evidence](https://github.com/ericeallen/towel/blob/main/tests/release_evidence/1.792-parameter-audit-fixes/README.md)
records scope and failed attempts. This does not clear interpreter-matrix,
corpus, final source-bound artifact/evidence or exact-commit CI gates. A fresh
validation campaign was authorized at that checkpoint; its later completed
release results are recorded above.

The campaign's Python 3.11 checks exposed two test assumptions: a starred call
can retain a temporary argument tuple past function return, and a nested list
comprehension can capture a parameter in a cell. Cleanup tests now distinguish
direct and starred calls, retaining original-versus-transformed effects in both;
the comprehension test checks the compiled cell requirement and preserves the
ownership refusal. These corrections leave the runtime guards unchanged.

The inner rendered-variant checker-refusal memo is removed after a changed
stub provider exposed incomplete checker-input closure. Every submitted variant
gets a new project-check request. The separately qualified outer completed-
proposal rehearing cache remains; earlier timing and validation records predate
this removal and do not measure or validate it.

The October 6 audit and performance changes alter runtime behavior after the
October 5 validation. Their native checks and bounded performance experiments
are development evidence. The full matrix and corpus remain release gates for
the final candidate. The dated results below do not clear the changed source
for release.

At `1e87842`, the complete native Python 3.13 suite passed **9,671 tests and
26 subtests**, with 20 skips and **93% combined coverage**. Black, Flake8,
mypy and Bandit passed. The before/after full source inventories matched;
the run changed no source, fixture, test or documentation bytes. The
[retained native evidence](https://github.com/ericeallen/towel/blob/main/tests/release_evidence/1.792-october6-native/README.md)
binds the runtime tree `87bd254a7948b5611b334e85856c2aec94d13207`, identical
to the October 6 installed-wheel optimization comparison at `8626d50`.

Version **1.792** carries the [post-1.772 changes](https://github.com/ericeallen/towel/blob/main/CHANGELOG.md#1792):
checked fixed-point preview, caller-narrowing preservation, Pyright reveal
batching, broader safe duplicate discovery, generated-helper reuse and inert
precise annotations, plus the [scoped function opt-out](../CLI_GUIDE.md#protect-a-function).
[Design decisions](../design/DECISIONS.md) and intent-bearing tests
record the preservation contract.

The October 5 audit repairs preserve opaque factory-result lifetimes and
finalizer order, conservatively account for aliased and custom suppressing
context managers, and treat optional naming metadata failures as warnings
after successful publication. At `c5311b4`, native tests passed 9,320 cases;
the full Linux Python 3.11–3.13 matrix passed with 93–94% coverage. Archives
and six installed-wheel CLI checks also passed. These results belong to that
audit-fix commit, not to a later documentation commit or a published release.
The [release log](RELEASE_LOG.md#2026-10-05-1792-audit-repairs) records their
scope. Final auxiliary checks and release evidence remain external to the
source tree so their identities cannot refer circularly to their own commit.

At documentation/source snapshot `00b4f4f`, the fresh 141-project corpus
completed and its raw outcomes were reviewed. It followed the completed
Python 3.11–3.13 matrix; runtime and test trees were independently unchanged
from the earlier audit-fix and auxiliary validations.

| October 5 corpus disposition | Projects |
| --- | ---: |
| PASS | 96 |
| NO_CHANGE | 35 |
| Known reflection differences (`BROKEN_KNOWN`) | 5 |
| Import-origin refusals (harness label `CRASH`) | 5 |

Sphinx passed, with 25 changed files. The known reflection differences are
Beautiful Soup, Boltons, Pluggy, Pyparsing and typing_extensions; they introduce
only the manifest-listed failures, not ordinary-behavior regressions accepted
under a broad waiver. Import refusals are Isort, Invoke and Towel's main,
1.414 and 1.618 corpus entries. All five refused before a transformed suite;
an independent read-only check matched 256 tracked package files to Git and
confirmed no output directory. They are not successful refactorings.

python-prompt-toolkit, Trio and typing_extensions used the explicit untyped
fallback, establishing untyped parity only; typing_extensions retains its
listed reflection differences. Nineteen projects had baseline test failures
in this run's environment, whose identities the review retained. NO_CHANGE
and refusals do not establish transformed-suite coverage. The only verdict
change from the preceding candidate's corpus was python-dotenv, PASS to
NO_CHANGE. No new runtime regression outside the pinned reflection
expectations was found in this completed corpus.

The [October 5 complete CLI comparison](PERFORMANCE_HISTORY.md#october-5-repaired-candidate-comparison)
measured the repaired runtime at **43.43 seconds versus 38.80 seconds** for
published 1.772, **11.9% slower**, on the controlled typed, formatted Packaging
fixture. Four fresh-process observations per arm were repeatable under the
recorded background activity. The candidate applied 20 refactorings versus
18; this is not an identical-transformation comparison or a whole-corpus
speedup. The measured runtime was unchanged since `c5311b4`; the October 6
repairs and optimizations have separate [paired installed CLI measurements](PERFORMANCE_HISTORY.md#october-6-optimization-experiments).
All three bounded optimization comparisons produced identical outputs and
established no complete-command speedup. They do not compare the changed
October 6 source with published 1.772 or clear a release gate.

The [retained documentation evidence](https://github.com/ericeallen/towel/blob/main/tests/release_evidence/1.792-audit-fixes/README.md)
preserves original performance records and corpus summaries/review, with
their source and archive identities. It is a subset of the external raw
release evidence, not a complete publication bundle. Final source-bound
evidence assembly, verification by the unmodified repository release gate,
exact-commit remote CI, the maintainer's performance disposition and
publication remained pending at this preparation checkpoint. No `just release`
success was claimed for it. Updating
these documents requires release archives containing the updated text and
successful archive documentation checks; existing observations keep their
original identities.

The October 2 follow-up removes reflection-specific protections and shares
immutable source, narrowing and subtype evidence. The current preservation
requirement covers programs that do not use reflection or self-instrumentation,
including through their callees. Ordinary behavior within that scope must be
preserved or the transformation refused; reflection is not detected to refuse
programs.

The [October 2 complete CLI comparison](PERFORMANCE_HISTORY.md#october-2-complete-cli-comparison)
measured the controlled typed, formatted Packaging fixture at 36.24 seconds
versus 41.59 seconds for published 1.772, about 13% faster. It used runtime
commit `000d751`, applied one more refactoring than 1.772 and preserved the
preceding candidate's output bytes. Two fresh-process samples per arm establish
that checkpoint's improvement, not a whole-corpus speedup or a claim about the
repaired release candidate. The October 5 comparison above was the latest
recorded published-version comparison at that preparation checkpoint; it does
not measure the later audit follow-ups or the final release comparison above.

The [completed development validation](../design/proposals/next-validation-final.md)
identifies its exact frozen source, three Linux interpreter runs, native
transformed-source suite, 141-project corpus and reviewed exceptions.
The earlier [published-wheel comparison](../design/proposals/published-1772-comparison.md)
established a large first-reveal gain for Sphinx and no meaningful complete-CLI
gain for Packaging at its development snapshot. Those measurements
have their own platform, load and timing boundaries; the historical default
conditions below do not override them.

That earlier validation belongs to development artifacts still numbered 1.772;
it does not validate the October 2 runtime changes. Release
1.792 therefore required building and validation at its own frozen commit, with the full raw
results, review and exact-commit CI retained alongside its distributions.
The [release procedure](RELEASING.md) and repository-owned verifier enforce the
local evidence boundary. No pending run or historical success establishes
completion of that final release validation.

The October 3 remediation filters verification probes to each checker's
configured file scope. Cheroot's own check and one typed extraction passed in
the same development environment after that correction. The completed corpus
validation retains its original identity. The required fresh audit-fix corpus
is complete at `00b4f4f`, as recorded above: the earlier skip decision preceded
the runtime repairs and is superseded. No older corpus result is relabelled
as a run on the changed runtime.
The earlier development corpus's Cheroot, Trio
and typing_extensions fallbacks establish untyped parity only. Conservative
import-origin refusals and listed frame/traceback-reflection differences retain
their explicit scope in the pinned corpus manifest and review.

## Previous published release

**1.772 was released on September 26, 2026, from `audit-1772`.** It repays
the defects that four audit rounds found in 1.732's design. Helpers are shared
within one module unless `--cross-module` is given. Import names come only
from the program's own imports. A typed run is judged against the project's
own check, error by error, where the original's errors stood. Code under a
decorator that rewrites bodies stays where it is. Type anti-unification, the
change the September 19 candidate carried, is part of it. The
[changelog](https://github.com/ericeallen/towel/blob/main/CHANGELOG.md#1772---2026-09-26) lists every change.

Release evidence is valid only for the exact source it was taken from. The
historical 1.772 validation below names its commits; the qualified runtime
comparison in that section applies only to those historical states.
Passing the sampled tests does not establish equivalence for arbitrary Python
programs; review generated changes and the
[known limitations](../KNOWN_LIMITATIONS.md).

## Measurement environment

Every time, memory and disk figure in the historical sections below was measured on an Apple
M5 Max with 18 cores and 128 GiB of memory, writing to an APFS internal
volume. Unless a figure says otherwise it was taken with the machine
otherwise idle and with Towel's CLI defaults, and a figure that names a
commit was taken at it.

Where a figure concerns a project Towel was checking, the checker is that
project's own rather than Towel's: the Sphinx measurements run mypy 1.19.1
and pyright 1.1.407 from Sphinx 9.1.1 at `e44a40e`, and the mypy costs they
describe belong to that version.

## 1.772 release validation (September 26, 2026)

`src/towel` is the same at every commit named here from `2b399ef` to the
release, except for one docstring corrected in the engine's constructor;
the other later commits touch only documentation, tests, the corpus
manifest and the corpus harness. GitHub CI passed the full suite on the
release commit itself.

**Tests**, the full suite on each interpreter at `2b399ef`, with
`just check` (lint, types, security, licence headers) passing:

| Python | Passed | Skipped | Subtests passed |
|---|---:|---:|---:|
| 3.11 | 7,751 | 74 | 24 |
| 3.12 | 7,882 | 13 | 24 |
| 3.13 | 7,899 | 3 | 24 |

The 3.11 skips are fixtures in syntax 3.11 does not parse (PEP 695, PEP 701),
stored as `.pynew`.

The first CI run of the release candidate failed ten tests on every
interpreter that pass the table's run, for two reasons that only CI's
conditions reach. Under `coverage run`, `COVERAGE_RCFILE` names Towel's own
configuration, and test projects took its exclusions. On Linux, uv links an
install to its cache, so the ecosystem harness's tamper test wrote through
into the cached candidate. Both are fixed at `c3d062a`: the suite clears the
variable for each test, and the harness installs the candidate by copy. The
full suite then passed as CI runs it, under `coverage run`, with bytecode
written and uv in its Linux link mode: the same 7,751, 7,882 and 7,899.

**Distributions.** The wheel and sdist, built from a clean clone, agree with
each other and with `src/towel` file for file (96 files). Both pass
`twine check --strict`, and the wheel installs and imports on 3.11, 3.12 and
3.13, bare and with both extras. Their hashes are recorded in the release
tag's annotation, since recording them here would change the sdist.

**The 141-project corpus**, run in a disposable Docker container on Python
3.12, typed by default and with `--cross-module` for every project. The
container is a Linux VM on the same M5 Max, given all 18 cores and 8 GB of
memory, with `TOWEL_WORKERS=1` per project. The full corpus ran four projects
at a time; the Sphinx-only rerun ran alone. For
part of the full run a test gate shared the machine; the sphinx-only run did
not. Its times are not the idle macOS figures this report otherwise gives.

| Verdict | Projects |
|---|---:|
| PASS | 90 |
| NO_CHANGE | 45 |
| Refused, import problem | 6 |

- **PASS** means the project's suite gave the same outcome for every test
  before and after, with 384 files changed across the 89 projects of the
  full run. sphinx, whose typed run took 94 minutes, ran again alone with a
  three-hour budget and passed, with 55 files changed.
- **The six refusals** are the import-problem rule at work, each naming its
  remedy:
  - anyio: a stale `build/lib` copy;
  - invoke: test configuration files named `invoke.py`;
  - isort: a vendored `stdlibs` that is also a declared dependency;
  - Towel's own 1.414, 1.618 and `main`: the candidate installed beside them.
- **Four projects took the untyped path** because their checker could not
  run as configured: blinker, cheroot, trio and typing_extensions.
- **rsa's `test_sign_different_key` failed once** in an earlier run of the
  same code. It fails 2 of 40 times on the original tree and 2 of 40 on the
  refactored one, because it generates random keys.
- **Wheels:** `b599053a…` for the full run at `2b399ef`, and `ee3f7db6…` for
  sphinx at `29454ab`. Both were built from the same `src/towel`.

**Performance.** The corpus found yapf and sphinx over their time budgets.
The Sphinx-only rerun at `29454ab` took 5,660 s (about 94 minutes) and changed
55 files. It ran alone in a Docker Linux VM with 18 cores and 8 GB of memory,
using Python 3.12, `TOWEL_WORKERS=1`, `--cross-module`, and default typing
(mypy and Pyright both strict). These are measured conditions, not minimum
resource requirements or time guarantees.

Resolving which typing form a name denotes grew exponentially with the
functions that alias a name to itself. yapf's `--cross-module` fixed point
took 2,083 s; with the resolution kept per name and depth it takes 5 s, with
byte-identical output (native macOS on the M5 Max, Python 3.12.13, one
worker, `--no-types --no-format`; the slow run shared the machine with one
other).

**Audits.** Round three found 22 P1s and round four about 26, across the
real-code, semantic, verification and reading dimensions. All are fixed and
pinned by tests, except those the owner ruled out of scope. Those are
reflection over a namespace, a callee rebinding a name between two reads,
and pytest's overlapping `testpaths`, and each is documented in
KNOWN_LIMITATIONS (DECISIONS, 2026-09-25). A fifth round was not run before this
release; DECISIONS records why ("1.772 ships without a clean audit round").
Its semantic P1s were checked against 1.618, which shows them too.

**Not covered:**
- no fifth audit round;
- Windows: the local gates and native timings ran on macOS, GitHub CI ran the
  full suite on Linux for 3.11, 3.12 and 3.13, and the corpus ran in a Linux
  container, on Python 3.12 only; no run was made on Windows;
- `placement._dispatches_on` still re-walks each method per candidate pair,
  about a quarter of sphinx's untyped analysis. Memoizing it is deferred to
  the next release, where `TOWEL_CHECK_AST_IMMUTABLE=1`, which verifies that
  analysis leaves each module's AST untouched, is how the memo is shown
  sound.

## Earlier 1.772 candidate validation (September 19, 2026)

The completed source matrix on the release candidate recorded (`src/towel`
unchanged from `ba539d4`; the added tests cover the release harness):

| Python | Passed | Skipped | Subtests passed | Coverage |
|---|---:|---:|---:|---:|
| 3.11 | 2,756 | 45 | 34 | 93% |
| 3.12 | 2,800 | 1 | 34 | 93% |
| 3.13 | 2,801 | 0 | 34 | 93% |

The 3.11 skips exercise PEP 695 syntax that requires Python 3.12 or later. All
three runs completed without warnings, each under `TOWEL_WORKERS=1` with its own
coverage data file, combined before reporting against the unconditional 85%
gate. On Python 3.13, Black, Flake8, strict mypy over 228 source files, and
Bandit all passed. The dependency audit exported 64 installed third-party
distributions from the frozen environment and found no known vulnerabilities
(`pip-audit` 2.10.1, `--strict --no-deps --disable-pip`).

A credential-shape scan covered the tracked working tree and every blob in all
432 tracked commits, and reported no matches. Its instrument was checked in both
directions: the history traversal finds known strings in old commits, and the
pattern matches planted sample credentials. A shape-based scan cannot establish
the absence of secrets.

### Consumer evidence for the generic path

Towel on its own source at `ba539d4`, with types and formatting enabled, applied
13 refactorings across 8 files. The transformed tree passed Towel's complete
suite: 2,796 passed, 1 skipped, 34 subtests passed, matching the untransformed
baseline exactly. Strict mypy reported no issues in 228 source files.

The same run under the released 1.732 produces a **byte-identical** transformed
tree, so this project exercises no behavior new in 1.772 and establishes only
that the release changes nothing here.

Towel configures mypy for its own source and does not configure Pyright. Run
anyway, Pyright reports one diagnostic on the transformed tree that it does not
report on the original: an extracted type guard leaves its argument unnarrowed
for the code that followed the block. The diagnostic is identical under 1.732.
Since the verification work later in 1.772, an extraction that separates a
narrowing test from an expression it leaves at the call site is refused where
the proposal is built, with or without type checking, so the transformation
this diagnostic describes is one Towel no longer proposes; the entry is kept
because the evidence was gathered before that change.
This is the documented scope of the guarantee rather than a defect: Towel
verified with the checker this project configures, and that checker accepted
the change, in part because its own narrowing of `Mapping[str, object]` through
`isinstance(_, dict)` yields `dict[Any, Any]`. Projects wanting both checkers
to hold should configure both. See [known limitations](../KNOWN_LIMITATIONS.md).

Sphinx at `e44a40eb2f` supplies the typed evidence. It configures both mypy and
Pyright in strict mode, and its complete original baseline is clean: mypy
reports no issues across 432 source files once its declared type stubs are
installed. Towel accepted that baseline and produced a generic instance method
in `sphinx/transforms/i18n.py`, where three sites in `Locale.apply` differ only
in the docutils node class they match:

```python
_TowelT0 = TypeVar('_TowelT0', 'docutils.nodes.footnote_reference',
                   'docutils.nodes.reference', 'docutils.nodes.citation_reference')

def _extracted_func_1(self, __param_0: 'NodeMatcher[_TowelT0]', __param_1: 'str'
                     ) -> 'tuple[list[_TowelT0], list[_TowelT0]]':
```

The binder occurs in three positions. An independent union over the three node
classes would not record that the matcher's element type is the element type of
both returned lists. Both checkers verified the complete prospective project
before the change was committed, because the project configures both.

Independently checked afterwards, the transformed project is clean under both:
mypy reports no issues in 432 source files and Pyright reports no errors and no
warnings across 432 files. Sphinx's own suite run serially is unchanged by the
transformation, at 2,385 passed and 34 skipped on both sides, with the same six
pre-existing upstream failures and no difference in their identities. Run under
`pytest -n 8`, three further tests failed on the transformed side; each passes
in isolation on both sides, and the serial full-suite confirmation above shows
the difference is that project's parallel-execution interference rather than an
effect of the change. The run was a bounded fixed point stopped after 3 h 21 min
with 20 helpers applied across four modules, not a complete one: each candidate
re-verifies the whole project with two checkers. It was interrupted cleanly,
leaving no recovery journal behind.

### 141-project behavioral corpus

A complete run of all 141 pinned projects on this candidate, explicitly
`--no-types`, in a container with only the frozen source and a work directory
mounted. Two entries needed an isolated rerun, and both are recorded here rather
than folded silently into the totals:

| Verdict | Count |
|---|---:|
| PASS | 119 |
| NO_CHANGE | 19 |
| BROKEN_KNOWN | 3 |

The first run reported 117 PASS with one CRASH and one HARNESS_ERROR. Neither
was a property of the project under test:

- **astroid** crashed because Towel refused to begin a transaction while another
  was pending at an ancestor of its targets. A one-module project's output file
  sat directly in the shared work directory, so peewee's journal covered every
  other project running beside it at `--workers 4`. The refusal was correct;
  the harness has been fixed to give each project its own output directory, with
  regressions in `tests/test_ecosystem_work_isolation.py`. Rerun alone, astroid
  is `PASS` over 12 changed files.
- **sphinx** failed while copying its source: `copytree` reported `ENOENT` for
  `sphinx/locale/zh_TW.Big5`, a directory that exists. The work directory was a
  macOS bind mount into a Linux container, and that mount's metadata is not
  coherent under four concurrent workers; the Sphinx tree contains no
  case-colliding paths. Rerun with the work directory on a container-native
  volume, sphinx is `PASS` over 108 changed files. Such an artifact can only
  manufacture a spurious failure, never a spurious pass.

`BROKEN_KNOWN` remains the documented glom, Lark and pyparsing frame, traceback
and generated-source observations. A `NO_CHANGE` result validates no
transformation, and matching outcomes mean agreement with the baseline rather
than clean upstream suites.

### What this evidence does not cover

The 141-project behavioral corpus runs with `--no-types`, so it measures runtime
equivalence and not this release's inference. No release performance claim is
made for the generic path. Across the two typed projects examined, no extracted
helper ended up carrying the same multi-alternative union in two or more
signature positions, so the preference for an ordinary signature over a generic
one cost no measurable precision here; that preference is recorded in
[known limitations](../KNOWN_LIMITATIONS.md) and is not a general result.

## Historical 1.732 validation (September 19, 2026)

The results in this section belong to the 1.732 runtime `1d246075` and its
validated source `2e4ebe6`. They are retained as that release's evidence.

The completed source matrix at `2e4ebe6` recorded:

| Python | Passed | Skipped | Subtests passed | Coverage |
|---|---:|---:|---:|---:|
| 3.11 | 2,534 | 11 | 34 | 93% |
| 3.12 | 2,545 | 0 | 34 | 93% |
| 3.13 | 2,545 | 0 | 34 | 93% |

The 3.11 skips exercise PEP 695 syntax that requires Python 3.12 or later.
All three runs completed without warnings. Black, Flake8, strict mypy, Bandit,
and the lockfile check also passed. Commands, tool versions and full logs are
retained in the accompanying September 19 audit evidence archive.

The audit fixes cover generic binding scopes and builtin shadowing, ordered
imports, helper renaming, checker isolation and cleanup, coherent project
verification, and termination after permanent application refusals. The
[1.732 changelog](https://github.com/ericeallen/towel/blob/main/CHANGELOG.md#1732---2026-09-19) records the changes and
their regressions; type-parameter inference remains deferred. Eight final
regression cases cover missing corpus dependencies, PLY's import origin, and
full-suite confirmation after isolated reruns. The original faulty manifest
and an isolated-only harness mutation fail the corresponding negative controls.

The 141-project consumer evidence requests `--no-types` explicitly. Its
manifest installs runtime test dependencies, not each project's complete
configured typing environment. It measures consumer behavior in that mode;
it does not establish that these projects pass Towel's default typed path.

The complete **r6** run recorded 117 `PASS`, 19 `NO_CHANGE`, three
`BROKEN_KNOWN`, and two `BASELINE_ERROR` outcomes, and correctly exited with
failure. Cheroot lacked declared test plugins; PLY's test command changed
directories and invalidated its relative import path. A third environment
correction supplies SimPy's declared benchmark fixture, allowing ten test
bodies that previously errored to run. Separate complete before/refactor/after
runs of these three projects used the same Towel runtime and upstream pins.
The combined coverage is **119 `PASS`, 19 `NO_CHANGE`, and three
`BROKEN_KNOWN`**, covering all 141 entries. This is the initial full run plus
three corrected-environment runs, not a replacement of the original records.

PLY passes all 73 tests on both sides. Cheroot retains the same 30 failures
among 216 tests; SimPy retains the same two benchmark assertion failures among
151 tests. These `PASS` comparisons mean matching outcomes, not clean upstream
suites. Bottle's initial differing outcome was independently checked with three
paired complete-suite reruns, all 363 tests passing on both sides each time.
The three documented known limitations concern glom, Lark, and pyparsing's
frame, traceback, or generated-source observations. A `NO_CHANGE` result does
not validate a transformation.

The frozen r6 producer predates the final harness corrections. Independent
adjudication checks complete outcomes, exact failure identities, conserved test
counts, full-suite confirmation after isolated agreement, and actual changed
source files. The audit archive retains original and supplemental reports,
source hashes, commands, exit statuses, and complete logs separately.

The typed path has separate integration coverage. With an available checker,
Towel checks the complete original project before inference or output copying.
Existing errors abort with diagnostics and a request to fix them or explicitly
use `--no-types`; checker crashes and timeouts remain distinct failures.
A clean baseline stays active while all prospective changes are checked with
unchanged consumers, including copied outputs and calls to existing functions.
Reused signatures are preserved. The harness never silently retries a typed
refusal with checking disabled.

A separate positive typed-consumer check used Tomli at
`5a77b12a7a9f052ce5a20c335d2825658f6aea52`, Python 3.13.7, and its declared
mypy 1.19.1 in an isolated environment. Towel accepted the complete original
baseline; independent configured mypy checks passed before and after two
actual extractions. Both helpers have concrete annotations without `Any`,
and all 36 existing parser signatures are unchanged. Tomli's full unittest
command passed before and after: 18 methods with one Python 3.15-only skip,
including 228 valid and 505 invalid TOML parsing cases. This was a bounded
two-extraction run, not a full fixed point; optional formatters were absent.
The accompanying audit evidence retains the environment, source comparison,
fixture inventory, and complete logs. This supplements the typed integration
tests without extending the r6 corpus's typing claims.

Exact wheel and source-distribution hashes and their installation-check
results are retained in the accompanying audit and release evidence, separately
from these source-gate results.

## Historical 1.732 candidate run (September 19, 2026)

The reported totals below belong to `347d62b`, before the later audit fixes.
They are preserved as historical evidence, not as results for the current
candidate. The older harness could accept incomplete or unrecognized test
runs; its recorded verdicts have not been retroactively reclassified under
the stricter current gate.

The release gate for 1.732 ran on commit `347d62b` from a detached
worktree snapshot, macOS, Python 3.13.7 for the harness, the refactoring
and every project's environment, rebuilt in a fresh work directory. (The
previous directory's environments mixed Python 3.12 and 3.13, some without
a `pyvenv.cfg`, and macOS's daily cleanup of `/tmp` had deleted `HEAD`,
`config` and `index` from 39 of its clones.) Three projects ran at a time
with Towel's default forked workers, and the defaults were on: formatting
through Black, isort and ruff, annotations inferred through mypy and
verified by every checker the project configures, mypy or pyright or both,
the first to reject settling a candidate so the others are not asked.
An external sampler recorded the memory of every refactor's process tree
every two seconds.

**Totals: PASS 118, NO_CHANGE 19, BROKEN_KNOWN 4, BROKEN 0.** Against the
`938d351` run: dpath now changes and passes; pluggy and trio, previously
known-broken, pass because nothing their known tests watch differs; rich's
documented traceback test now differs and is known-broken as the manifest
records; and pyparsing is newly known-broken. The module-name rule admits
six of its blocks that end in `raise ParseException(...)`, and
`ParseException.explain(depth=1)` counts traceback frames, so the helper's
frame shows (the traceback-shape limitation, as for glom; the manifest
names only that test). The four known-broken projects are glom, lark,
pyparsing and rich.

Two earlier candidate runs that day found five defects, each fixed before
this run, with a regression test:

- oauthlib: a same-file pair's helper hosted in a shared ancestor class
  defined in another module read `BearerToken` bare, and 55 tests raised
  `NameError` (`52a754f`, fixture xf15).
- typing_extensions: blocks that call its own `_caller()`, which reads
  `sys._getframe(depth + 1)`, were extracted, and six `TypeAliasType`
  pickling tests failed; calls to a module's own caller-frame readers now
  count as frame reads (`09ba025`, fixture r146).
- pyright ran as `python -m pyright` from the module's directory, which
  put the project's own packages ahead of the standard library, so sphinx's
  `locale` package was executed and pyright produced nothing for flask,
  pytest, structlog, sphinx, trio and werkzeug; it now runs with
  `python -P` (`0bb2075`).
- mypy's finished builds piled up as uncollected reference cycles, and
  sphinx's refactor reached 40 GB in one process; collecting them every ten
  builds brought the same refactor, run alone, to 1.76 GB and 1,140 s
  (`e42ed4f` and its follow-up). That collection no longer exists: in 1.772
  each mypy build runs in a forked child of the worker which exits when it
  has answered, so nothing it allocates outlives it and the worker stays near
  60 MB however many builds it serves.
- The candidate-pair budget's default of 2,000,000 cut networkx (9.25
  million pairs) and sphinx (8.45 million) on every pass, and their changed
  files fell from 105 to 73 and from 101 to 87; the default is now
  20,000,000 (`b68c9c8`), and sphinx changes 107 files.

**Memory.** The machine's used memory peaked at 34.1 GB of 128 GB, and free
memory never fell below 66.8 GB, with three projects in flight. The median
refactor's largest process peaked at 153 MB and no single refactor process
exceeded 1.65 GB (sphinx). Summed over forked workers, the largest trees
were sphinx 22.6 GB, croniter 15.6 GB and networkx 10.8 GB, but forked
workers share their pages copy-on-write, so those sums overstate what the
machine held.

**Time.** The run took 77 minutes, 61 of them sphinx, whose refactor now
checks every accepted change with pyright as well as mypy (its configuration asks
for both) and is no longer cut by the budget. Per-project refactor times in
this run are not a clean comparison with `938d351`: other refactors ran on
the same machine during it while the defects above were being measured.
Measured alone on the final commit, sphinx's refactor takes 1,140 s
(2,058 s at `938d351`) and applies 440 refactorings across 107 files, and
Towel's own source takes 13.3 s against 12.8 s at `5ff2458` (Python 3.13,
one core, the defaults).

The subsequent timing-only changes, through the reviewed `83f4d8a` checkpoint,
left the exactness baselines byte-identical, and click and jinja2 produced
identical output with and without the last of them. The historical 1.732 validation
above records the later audit fixes separately from these historical timing checks.

## Historical 141-project corpus (September 17–18, 2026)

On September 17, 2026 the corpus grew from 91 to 141 projects: 47 more
libraries (mistune, blinker, pycparser, invoke, python-fire, bottle,
waitress, gunicorn, wsproto, hpack, hyperframe, h2, pyupgrade,
python-dotenv, backoff, schedule, traitlets, soupsieve, beautifulsoup4,
mkdocs, chardet, pyasn1, ecdsa, rsa, ply, inflect, unidecode, texttable,
docopt-ng, yapf, mccabe, flake8, jsonpointer, rfc3986, uritemplate,
tomli-w, wheel, installer, pyproject-hooks, simpy, termcolor,
typing_extensions, cheroot, sly, environs, apispec, webargs) and Towel
itself at `v1.414`, `v1.618`, and current `main`, refactored by the
candidate engine and then run through Towel's own test suite. The run was
made with the development tree's defaults of the time, which after 1.618
had come to include the reuse redirect, Black or ruff formatting of inserted code, and type annotations
on helpers inferred and verified through mypy (the harness environments
have Black and mypy installed, so both were exercised on every project).

The first full run of the 141 found six projects broken and the
follow-up runs found four more defects, every one now fixed with a
regression test:

- pycodestyle's own dog-food test failed on an 86-character generated call:
  Black's default line length was used although the project declares 79
  in `setup.cfg`. The formatter now follows the line length the project
  declares in any tool section (`49af7c5`).
- tornado: `memoryview[int]`, copied from tornado's own signatures, was
  written bare and raised `TypeError` at import on an interpreter where
  `memoryview` is not generic. A subscripted annotation is now written
  bare only when it evaluates at definition time (`33ea6d2`).
- Towel on itself (`v1.618` and `main`): a union of two forward references
  was written `'A' | 'B'`, a `TypeError` at definition. The union is now
  quoted as one string (`9b4062f`).
- sphinx: with the output directory beside the original clone
  (`sphinx-cleaned` next to `sphinx`), the cycle guard resolved the
  package's own absolute imports against the original, where the helper
  import that closed the cycle did not exist, and `sphinx.transforms`
  broke on import. A package's own absolute imports are now resolved
  inside the tree being refactored (`9b4062f`, fixture `252c3db`).
- sphinx again: inconsistent subtype verdicts from mypy (some
  unanswerable) let every member of a union absorb every other, emptying
  it, and `_joined` raised `IndexError`. A member now absorbs another only
  on a definite `True` (`c3ddf01`).
- trio's `test_deprecate` asserts the exact line a warning is issued from
  inside the test module, which a helper inserted above it shifts. This is
  one of the silent kinds in KNOWN_LIMITATIONS and is marked
  `BROKEN_KNOWN` (`13d7eb2`). trio then crashed on the import sorter, which
  had reordered imports under `if TYPE_CHECKING:`: the guard now allows
  nested reordering and keeps the file as assembled when a sorter does
  anything else (`4a58da2`).
- beautifulsoup4 and invoke: a helper hosted in a submodule that reaches
  back into its package with `from . import name` was imported by the
  package initializer, which the submodule then imported half-initialized.
  The cycle guard now treats that import as an edge to `__init__` and
  searches from the host's package initializers (`7fadbbc`).
- h2: with Black on, a forwarding helper wrapped over the three-line
  minimum paired with another of its shape and extracted a third, without
  end. The trivial-helper filter now recognizes assign-then-return and
  unpack-then-return forwarders (`98aa37b`); mypy's module names for a
  non-identifier directory (`h2 - H2Stream`) are kept out of annotations
  by the same commit.
- rfc3986: a reuse target preceded by `@overload` stubs was verified
  against the first stub; the last definition is the runtime binding
  (`bc55b75`).
- gunicorn: a helper hosted in `workers/gtornado.py`, which raises at
  import unless tornado is installed, made `workers/sync.py` import it.
  That is a limitation, not a defect (Towel does not know a module's
  import-time requirements): it is recorded in KNOWN_LIMITATIONS and the
  harness installs tornado for gunicorn.

The release-gate run is on commit `938d351c7ac2613237686248c3c1b420b220a688`, macOS, Python 3.13, from a
detached worktree snapshot of that commit (the harness imports Towel's
source live, so a commit made mid-run would have changed what later
projects were tested with), three projects at a time. Sphinx's
refactoring took 2058 s against 2513 s under 1.618 on the same
revision, with more files changed (1938 s in a re-run on an otherwise
idle machine; during this run the machine was also running a code audit);
networkx took 309 s against 352 s, with 105 files changed against 67.

| Project | Commit | Verdict | Changed files | Refactor s | Before | After |
|---|---|---|---|---|---|---|
| anyio | `9e2b5924e5` | PASS | 10 | 42 | 8 failed, 3926 passed, 337 skipped, 5 xfailed | 8 failed, 3926 passed, 337 skipped, 5 xfailed |
| apispec | `bfac55c9bf` | PASS | 3 | 2 | 618 passed, 6 skipped | 618 passed, 6 skipped |
| arrow | `2224255c4a` | PASS | 2 | 5 | 1902 passed | 1902 passed |
| astroid | `6011e6c31e` | PASS | 11 | 61 | 3 failed, 2135 passed, 90 skipped, 15 xfailed, 35 subtests passed | 3 failed, 2135 passed, 90 skipped, 15 xfailed, 35 subtests passed |
| attrs | `8f76777632` | PASS | 2 | 2 | 5 failed, 1402 passed, 4 skipped, 1 xfailed | 5 failed, 1402 passed, 4 skipped, 1 xfailed |
| backoff | `d82b23c42d` | PASS | 3 | 0 | 2 failed, 120 passed, 1 error | 2 failed, 120 passed, 1 error |
| beautifulsoup4 | `c772c5e6b3` | PASS | 21 | 78 | 900 passed, 7 skipped | 900 passed, 7 skipped |
| bidict | `61e98274c4` | NO_CHANGE | 0 | 0 | 1 failed, 7 passed, 2 errors |  |
| black | `acd6198877` | PASS | 7 | 12 | 2 failed, 479 passed, 3 skipped, 8 subtests passed | 2 failed, 479 passed, 3 skipped, 8 subtests passed |
| bleach | `f0355a7af0` | PASS | 9 | 169 | 436 passed, 1 skipped, 3 xfailed | 436 passed, 1 skipped, 3 xfailed |
| blinker | `c336405966` | NO_CHANGE | 0 | 0 | 25 passed |  |
| boltons | `961dcff3f4` | PASS | 13 | 9 | 519 passed | 519 passed |
| bottle | `90bd4aa743` | PASS | 1 | 4 | 363 passed | 363 passed |
| cachetools | `4500e3d042` | PASS | 3 | 1 | 333 passed | 333 passed |
| cattrs | `5bf7c97293` | PASS | 18 | 12 | 2 failed, 1042 passed, 15 xfailed | 2 failed, 1042 passed, 15 xfailed |
| cerberus | `65e977de08` | PASS | 8 | 20 | 248 passed, 1 skipped | 248 passed, 1 skipped |
| chardet | `e9603fad69` | PASS | 5 | 6 | 11936 passed, 6 deselected, 12 xfailed | 11936 passed, 6 deselected, 12 xfailed |
| cheroot | `edef8ff862` | PASS | 1 | 2 | ImportError: Error importing plugin "pytest_cov": No module named 'pytest_cov' | ImportError: Error importing plugin "pytest_cov": No module named 'pytest_cov' |
| click | `6aabf099bf` | PASS | 5 | 29 | 2058 passed, 25 skipped, 31000 deselected, 1 xfailed | 2058 passed, 25 skipped, 31000 deselected, 1 xfailed |
| colorama | `841634ed2a` | PASS | 5 | 3 | 38 passed, 14 skipped | 38 passed, 14 skipped |
| croniter | `3dd4d14e97` | PASS | 3 | 295 | 248 passed, 92 subtests passed | 248 passed, 92 subtests passed |
| decorator | `2322c7bfdb` | NO_CHANGE | 0 | 0 | 26 passed |  |
| deepdiff | `79e4379278` | PASS | 5 | 6 | 7 failed, 1256 passed, 44 skipped, 1 error | 7 failed, 1256 passed, 44 skipped, 1 error |
| django-forms | `8cbdd4a814` | PASS | 3 | 3 | OK (skipped=2) | OK (skipped=2) |
| django-utils | `8cbdd4a814` | PASS | 6 | 2 | OK (skipped=21) | OK (skipped=21) |
| docopt-ng | `587f41a614` | NO_CHANGE | 0 | 0 | 615 passed |  |
| dpath | `26b77325f5` | NO_CHANGE | 0 | 0 | 79 passed |  |
| ecdsa | `bff40c6cf2` | PASS | 20 | 77 | 2039 passed, 5 skipped | 2039 passed, 5 skipped |
| environs | `4e57a32ffe` | PASS | 1 | 1 | 135 passed | 135 passed |
| feedparser | `a22c5521cb` | PASS | 9 | 2 | 4297 passed, 8 skipped | 4297 passed, 8 skipped |
| filelock | `4efd93e048` | PASS | 3 | 3 | 1456 passed, 54 skipped | 1456 passed, 54 skipped |
| flake8 | `efe6750405` | PASS | 2 | 2 | 466 passed, 1 xfailed | 466 passed, 1 xfailed |
| flask | `d73fa1cdcb` | PASS | 2 | 5 | 494 passed | 494 passed |
| funcy | `5419a8f879` | PASS | 1 | 0 | 219 passed | 219 passed |
| glom | `fd70d3051a` | BROKEN_KNOWN | 8 | 4 | 1 failed, 201 passed | 11 failed, 191 passed |
| gunicorn | `afc7d2fd5d` | PASS | 32 | 33 | 2072 passed, 534 skipped | 2072 passed, 534 skipped |
| h11 | `62c5068c97` | PASS | 6 | 17 | 78 passed | 78 passed |
| h2 | `bc239af1d1` | PASS | 4 | 10 | 1662 passed | 1662 passed |
| hpack | `d05cff4cd4` | PASS | 1 | 1 | 502 passed | 502 passed |
| html5lib | `fd4f032bc0` | PASS | 20 | 140 | 972 passed, 28 skipped | 972 passed, 28 skipped |
| httpx | `b5addb64f0` | PASS | 7 | 14 | 10 failed, 1407 passed, 1 skipped | 10 failed, 1407 passed, 1 skipped |
| humanize | `3201e702ed` | NO_CHANGE | 0 | 0 | 724 passed, 74 skipped |  |
| hyperframe | `632e309bf6` | PASS | 1 | 1 | 114 passed, 1 skipped | 114 passed, 1 skipped |
| idna | `cd1739200f` | PASS | 1 | 1 | 6445 passed, 1 skipped, 56 subtests passed | 6445 passed, 1 skipped, 56 subtests passed |
| inflect | `262a247d2d` | PASS | 1 | 2 | 214 passed, 16 xfailed | 214 passed, 16 xfailed |
| inflection | `88eefaacf7` | NO_CHANGE | 0 | 0 | 467 passed |  |
| installer | `59f0a65af9` | NO_CHANGE | 0 | 0 | 150 passed |  |
| invoke | `6a71e680c5` | PASS | 20 | 36 | 114 failed, 859 passed, 11 skipped | 114 failed, 859 passed, 11 skipped |
| isort | `131f4adcd5` | PASS | 7 | 15 | 2 failed, 623 passed, 1 skipped | 2 failed, 623 passed, 1 skipped |
| itsdangerous | `672971d66a` | PASS | 2 | 3 | 297 passed | 297 passed |
| jinja2 | `5ef70112a1` | PASS | 3 | 59 | 911 passed | 911 passed |
| jmespath | `2812594e69` | PASS | 5 | 1 | 998 passed, 1 skipped | 998 passed, 1 skipped |
| jsonpatch | `d8e1a6e244` | PASS | 1 | 1 | 110 passed | 110 passed |
| jsonpointer | `5998f951dc` | NO_CHANGE | 0 | 0 | 23 passed |  |
| jsonschema | `15f8613be5` | PASS | 9 | 77 | 7826 passed, 703 skipped | 7826 passed, 703 skipped |
| lark | `9a4fb9c745` | BROKEN_KNOWN | 9 | 11 | SKIPPED [1] tests/test_parser.py:1033: start/end values work differently for the basic lexer | FAILED tests/__main__.py::TestStandalone::test_transformer - NameError: name ... |
| loguru | `48acf77ac2` | PASS | 4 | 2 | 1615 passed, 53 skipped | 1615 passed, 53 skipped |
| mako | `411b4ac6cf` | PASS | 9 | 9 | 517 passed, 53 skipped | 517 passed, 53 skipped |
| markdown | `819fff96b0` | PASS | 13 | 8 | FAILED (errors=364, skipped=110) | FAILED (errors=362, skipped=110) |
| markdown-it-py | `a5950caef3` | PASS | 14 | 5 | 1000 passed, 1 skipped | 1000 passed, 1 skipped |
| markupsafe | `b2e4d9c768` | NO_CHANGE | 0 | 0 | 39 passed, 41 skipped |  |
| marshmallow | `c54aa7292a` | PASS | 2 | 3 | 1190 passed | 1190 passed |
| mccabe | `292b5c71c3` | NO_CHANGE | 0 | 0 | 1 failed, 15 passed |  |
| mistune | `a1b50bc12e` | PASS | 19 | 8 | 1158 passed, 6 subtests passed | 1158 passed, 6 subtests passed |
| mkdocs | `2862536793` | PASS | 2 | 3 | FAILED (failures=2, skipped=4) | FAILED (failures=2, skipped=4) |
| more-itertools | `9ed3dbb0ae` | PASS | 2 | 6 | OK (skipped=5) | OK (skipped=5) |
| natsort | `e2328c20b6` | PASS | 1 | 1 | 355 passed | 355 passed |
| networkx | `8977f1cfba` | PASS | 105 | 309 | 9282 passed, 58 skipped, 741 xfailed | 9282 passed, 58 skipped, 741 xfailed |
| nox | `fe279740b7` | PASS | 2 | 6 | 906 passed, 47 skipped, 1 xpassed | 906 passed, 47 skipped, 1 xpassed |
| oauthlib | `40b0ab56da` | PASS | 19 | 7 | 703 passed, 2 skipped, 21 subtests passed | 703 passed, 2 skipped, 21 subtests passed |
| outcome | `03ed6218b0` | NO_CHANGE | 0 | 0 | 3 failed, 7 passed |  |
| packaging | `10590c194e` | PASS | 9 | 17 | 62434 passed, 1 skipped, 427 deselected | 62434 passed, 1 skipped, 427 deselected |
| parsimonious | `eb79639859` | PASS | 3 | 3 | 84 passed, 2 skipped | 84 passed, 2 skipped |
| parso | `7f5b142b54` | PASS | 5 | 4 | 1985 passed | 1985 passed |
| pathspec | `f0fb3f4aaa` | PASS | 3 | 3 | 215 passed, 372 skipped, 280 subtests passed | 215 passed, 372 skipped, 280 subtests passed |
| peewee | `2866df242d` | PASS | 1 | 68 | OK (skipped=176) | OK (skipped=176) |
| platformdirs | `c5ef1edbb4` | PASS | 2 | 1 | 1229 passed, 106 skipped | 1229 passed, 106 skipped |
| pluggy | `0744fd993b` | BROKEN_KNOWN | 3 | 1 | 169 passed | 1 failed, 168 passed |
| ply | `9d7c40099e` | PASS | 2 | 10 | ModuleNotFoundError: No module named 'ply' | ModuleNotFoundError: No module named 'ply' |
| prettytable | `2a6cd4fb41` | PASS | 1 | 22 | 338 passed | 338 passed |
| pyasn1 | `8003397013` | PASS | 7 | 7 | 1261 passed, 65 subtests passed | 1261 passed, 65 subtests passed |
| pycodestyle | `d6c38543a9` | PASS | 1 | 1 | 770 passed, 5 skipped | 770 passed, 5 skipped |
| pycparser | `f93324c195` | PASS | 3 | 54 | 132 passed, 6 skipped | 132 passed, 6 skipped |
| pyflakes | `52cb7296b4` | PASS | 9 | 29 | 748 passed, 25 skipped | 748 passed, 25 skipped |
| pygments | `38f426a6b1` | PASS | 60 | 26 | 5330 passed, 16 skipped | 5330 passed, 16 skipped |
| pyjwt | `b9f6a9d79c` | PASS | 2 | 4 | 456 passed, 4 skipped | 456 passed, 4 skipped |
| pyparsing | `efd56db4e5` | PASS | 4 | 12 | 2140 passed, 27 skipped, 2041 subtests passed | 2140 passed, 27 skipped, 2041 subtests passed |
| pyproject-hooks | `184c9f56a8` | PASS | 1 | 1 | 42 passed | 42 passed |
| pyrsistent | `0c0b7aec8c` | PASS | 5 | 1 | 536 passed, 102 skipped | 536 passed, 102 skipped |
| pytest | `99ab2acccf` | PASS | 23 | 93 | 4535 passed, 126 skipped, 12 xfailed, 1 xpassed, 1 error | 2 failed, 4533 passed, 126 skipped, 12 xfailed, 1 xpassed, 1 error |
| python-dateutil | `48bd1af97e` | PASS | 8 | 7 | 41 failed, 1991 passed, 47 skipped, 17 xfailed | 41 failed, 1991 passed, 47 skipped, 17 xfailed |
| python-dotenv | `a00cb2eed0` | PASS | 1 | 1 | 1 failed, 251 passed, 1 skipped | 1 failed, 251 passed, 1 skipped |
| python-fire | `716bbc23d7` | PASS | 15 | 49 | 273 passed | 273 passed |
| python-prompt-toolkit | `583b3412c7` | PASS | 28 | 65 | 156 passed | 156 passed |
| python-slugify | `fee5aa338d` | NO_CHANGE | 0 | 0 | 104 passed, 30 subtests passed |  |
| pyupgrade | `fbad673bb8` | PASS | 9 | 2 | 1100 passed, 1 skipped, 4 xfailed | 1100 passed, 1 skipped, 4 xfailed |
| rfc3986 | `2248a185cb` | PASS | 5 | 8 | -- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html | -- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html |
| rich | `9d8f9a372c` | PASS | 17 | 24 | 8 failed, 948 passed, 25 skipped | 8 failed, 948 passed, 25 skipped |
| rsa | `42b0e14ffb` | PASS | 4 | 2 | 1 failed, 99 passed | 1 failed, 99 passed |
| schedule | `82a43db1b9` | PASS | 1 | 3 | 40 passed, 41 skipped | 40 passed, 41 skipped |
| schema | `310a1239b6` | PASS | 1 | 1 | 124 passed | 124 passed |
| simpy | `f43816490c` | PASS | 2 | 1 | 141 passed, 10 errors | 141 passed, 10 errors |
| six | `c8e394065c` | NO_CHANGE | 0 | 0 | 184 passed, 16 skipped |  |
| sly | `09c2ba30df` | PASS | 1 | 3 | 15 passed | 15 passed |
| sniffio | `6996e05d9b` | PASS | 1 | 0 | 3 passed, 1 skipped | 3 passed, 1 skipped |
| sortedcontainers | `3ac358631f` | PASS | 3 | 18 | 366 passed | 366 passed |
| soupsieve | `4caaf89344` | PASS | 3 | 3 | 398 passed, 1 skipped | 398 passed, 1 skipped |
| sphinx | `e44a40eb2f` | PASS | 101 | 2058 | 7 failed, 2383 passed, 35 skipped | 7 failed, 2383 passed, 35 skipped |
| sqlparse | `60cdc64972` | PASS | 2 | 1 | 506 passed, 2 xfailed, 1 xpassed | 506 passed, 2 xfailed, 1 xpassed |
| starlette | `03f12b7fcf` | PASS | 6 | 5 | 1249 passed, 2 xfailed | 1249 passed, 2 xfailed |
| structlog | `73393f34b4` | PASS | 3 | 18 | 4 failed, 880 passed, 37 skipped | 4 failed, 880 passed, 37 skipped |
| tabulate | `268615a5c2` | PASS | 1 | 1 | 323 passed, 60 skipped | 323 passed, 60 skipped |
| tenacity | `3e58094d3b` | PASS | 2 | 2 | 183 passed, 1 skipped, 15 subtests passed | 183 passed, 1 skipped, 15 subtests passed |
| termcolor | `4ce05dda98` | NO_CHANGE | 0 | 0 | 43 failed, 46 passed |  |
| texttable | `b4c00a6862` | NO_CHANGE | 0 | 0 | 15 passed |  |
| tomli | `5a77b12a7a` | PASS | 1 | 1 | 17 passed, 1 skipped, 744 subtests passed | 17 passed, 1 skipped, 744 subtests passed |
| tomli-w | `1210bb6f57` | NO_CHANGE | 0 | 0 | 269 passed, 2 xfailed |  |
| tomlkit | `4b38becd75` | PASS | 6 | 25 | 1058 passed | 1058 passed |
| toolz | `568c2b8393` | PASS | 6 | 13 | 1 failed, 185 passed | 1 failed, 185 passed |
| tornado | `85b6917d05` | PASS | 40 | 297 | 473 failed, 746 passed, 189 skipped, 86 subtests passed | 473 failed, 746 passed, 189 skipped, 86 subtests passed |
| towel-main | `6c08ff2942` | PASS | 13 | 24 | 1181 passed, 34 subtests passed | 1181 passed, 34 subtests passed |
| towel-v1.414 | `4bb390b8a4` | PASS | 14 | 25 | 1257 passed, 34 subtests passed | 1257 passed, 34 subtests passed |
| towel-v1.618 | `21500b5bf6` | PASS | 13 | 24 | 1181 passed, 34 subtests passed | 1181 passed, 34 subtests passed |
| tqdm | `9cf5a12b1f` | PASS | 8 | 3 | 168 passed, 11 skipped | 168 passed, 11 skipped |
| traitlets | `c4f1247774` | PASS | 2 | 5 | 710 passed, 1 skipped | 710 passed, 1 skipped |
| trio | `59d94d7ae0` | BROKEN_KNOWN | 37 | 239 | 9 failed, 536 passed, 62 skipped, 1 xfailed | 10 failed, 535 passed, 62 skipped, 1 xfailed |
| typer | `a80f6e5ecd` | PASS | 7 | 18 | 409 failed, 956 passed, 35 skipped, 2 xfailed | 409 failed, 956 passed, 35 skipped, 2 xfailed |
| typing_extensions | `3ae9b7553a` | PASS | 1 | 1 | FAILED (failures=1, skipped=11) | FAILED (failures=1, skipped=11) |
| unidecode | `158ec2c7e7` | NO_CHANGE | 0 | 0 | 66 passed |  |
| uritemplate | `e7a947e738` | NO_CHANGE | 0 | 0 | 58 passed, 66 subtests passed |  |
| virtualenv | `e13bb213aa` | PASS | 6 | 4 | 385 passed, 69 skipped | 385 passed, 69 skipped |
| voluptuous | `44593ce7c3` | PASS | 4 | 40 | 182 passed | 182 passed |
| waitress | `016eea527d` | PASS | 4 | 2 | 819 passed, 10 skipped, 45 subtests passed | 819 passed, 10 skipped, 45 subtests passed |
| wcwidth | `17986f51dd` | PASS | 3 | 3 | 1 failed, 1363 passed, 10 skipped | 1 failed, 1363 passed, 10 skipped |
| webargs | `abe0d763ae` | PASS | 2 | 1 | 503 passed, 4 skipped | 503 passed, 4 skipped |
| werkzeug | `6a604e005d` | PASS | 15 | 52 | 1024 passed | 1024 passed |
| wheel | `b25c3c2ef5` | PASS | 2 | 2 | 74 passed | 74 passed |
| wrapt | `f1586a5e48` | PASS | 3 | 2 | 1 failed, 1222 passed, 8 skipped | 1 failed, 1222 passed, 8 skipped |
| wsproto | `5e0685d074` | PASS | 2 | 2 | 230 passed | 230 passed |
| xmltodict | `6e29fba282` | NO_CHANGE | 0 | 0 | 134 passed |  |
| yapf | `1200509529` | PASS | 7 | 4 | 611 passed | 611 passed |

Totals: BROKEN_KNOWN 4, NO_CHANGE 20, PASS 117; no project unsupported, broken, crashed, or timed out.
The `BROKEN_KNOWN` verdicts are pluggy and glom (frame-relative), lark
(source-observing), and trio (line-relative), each requiring every newly
failing test to match a failure the manifest names. Towel's own three
revisions pass their suites after being refactored by the candidate, with
annotated helpers inserted into an annotated, strictly type-checked
codebase. The suite at `938d351` was 1,181 tests; at `5ff2458` (September
19, 2026) it collects 2,182.

## The 1.414 report (September 12–15, 2026)
At this historical checkpoint, publication remained a separate maintainer
decision; see [RELEASING.md](RELEASING.md). Unattended use was not claimed: the first three
batches of new projects each found new defect classes (see below), but the
fourth and fifth batches of ten previously unseen projects each passed clean,
meeting the stopping rule of two consecutive defect-free batches. The failure
rate on an unfamiliar project is low but not zero.

Work was done on `audit/open-source-2026-09-12` in the audit checkout on
September 12–14, 2026, starting from `97fe0a2` (the 1.1.0a1 candidate). The
original checkout was not touched. No push, tag, upload, or visibility change
occurred.

## What "production-ready" means here

A refactoring tool cannot prove behavioral equivalence for arbitrary Python;
reflection, frame inspection, and concurrent mutation are outside any static
model. The bar applied instead:

1. The transformation is a faithful generalization of every block it
   replaces, verified per proposal, not assumed from the algorithm.
2. Evaluation order, count, and conditionality of every expression are
   preserved by construction, or the proposal is rejected.
3. Every remaining limitation is stated in
   [KNOWN_LIMITATIONS.md](../KNOWN_LIMITATIONS.md), together with the rejections
   that enforce it.
4. Failures are loud: a generated file that does not compile or a call that
   does not bind aborts the batch and rolls back.
5. Real projects with real test suites pass before and after, under the
   command-line defaults, without editing their tests.

## Defects found and repaired in this pass

Executable counterexamples were written before reading the fix paths;
each is now a fixture executed by `tests/test_hostile_battery.py` or
`tests/test_hostile_crossfile_battery.py`. The full table is in
[ADVERSARIAL_REVIEW.md](ADVERSARIAL_REVIEW.md#second-review--production-readiness-september-13-2026).
In summary:

- Unification consistency: a name unified as equal at one position and
  parameterized at another was substituted everywhere. Repaired by the
  instantiation check, which subsumes the unifier's internal rules.
- Argument hoisting: attribute, subscript, operator, and call arguments were
  evaluated once at the call site. Repaired by the eager/thunk policy. A
  later review of that policy removed list and set displays from the eager
  set (fresh object per evaluation) and barred assignment expressions from
  parameterization (a thunk would bind in the wrong scope).
- Closure cells, deletion, `except ... as`, `global` declarations, and match
  captures each produced a helper that rebinds or reads the wrong variable.
  Repaired by new guards and scope-analysis support.
- Slices parameterized into unparseable thunks; opaque decorators produced
  method helpers with the wrong arity; clustering produced overlapping
  replacements; a second fixed-point pass reused a generated parameter name.
  Each was found by a consumer project and repaired with a visible check.
- Flit-packaged projects were refused; Flit layouts are now inferred.
- Live variables returned from a helper were ordered independently per
  call site, so a second caller could unpack them in the wrong order; a
  block with an early return plus live variables was rendered as an
  assignment; a cross-module import landed inside a docstring; and helper
  names collided across modules. All four came from boltons and are repaired
  with checks that fail visibly.
- The ecosystem check found eight more: two local classes with one name
  treated as one; tab-indented classes; free variables and name arguments
  bound only on some path read eagerly; direct `warnings.warn(stacklevel=)`
  in a block; stale proposals aborting a batch; a function nested inside a
  method dispatched as a method; an annotated assignment not counted as a
  binding; and a block starting at an `elif` rendered as a sibling of its
  `if`. Each is a fixture; the last one had also been recorded in a golden
  output, which is regenerated.

## Consumer evidence

All runs used the command-line defaults (`towel dry PKG PKG --non-interactive`,
minimum block of three lines) on a disposable copy, on macOS with Python
3.13.7, with the project's own full suite run identically on the original and
the transformed copy. Tests were neither selected nor edited. Upstream
revisions are the checked-out commits on September 13, 2026.

| Project (revision) | Transformation | Suite before | Suite after |
|---|---|---|---|
| tabulate `268615a` | 1 file, 11 insertions, 12 deletions, 6 s | 366 passed, 17 skipped | 366 passed, 17 skipped |
| toolz `568c2b8` | 18 extractions across 5 files, 350 s | 185 passed, 1 failed (`test_has_version`, needs installed metadata) | identical: 185 passed, same 1 failure |
| markdown-it-py `a5950ca` (Flit) | 2 files, 14 insertions, 23 deletions, 93 s | 1000 passed, 1 skipped | 1000 passed, 1 skipped |
| pyparsing `efd56db` | 5 files, 80 insertions, 87 deletions, 62 s | 2140 passed, 27 skipped, 2041 subtests | 2140 passed, 27 skipped, 2041 subtests |
| more-itertools `9ed3dbb` (Flit, directory mode) | 1 file, 41 insertions, 49 deletions, 30 s | unittest OK, 5 skipped | unittest OK, 5 skipped |
| boltons `961dcff` (Flit) | 13 files, 318 insertions, 343 deletions, 148 s | 519 passed | 519 passed |
| humanize `3201e70` (Hatch) | no proposal at the default minimum; with a two-line minimum through the API, one cross-file extraction in `number.py` and `time.py`, 5.8 s | 798 passed | 798 passed |

Under earlier engines in this pass, pyparsing raised `TypeError` in twelve
test modules, boltons crashed with `SyntaxError` and then `IndexError` and
later failed 56 tests, toolz failed on overlapping replacements, and the two
Flit projects were refused. Those are the consumer-found defects above.

## Ecosystem check

`scripts/ecosystem_check.py` (run as `just ecosystem --run-untrusted-code`,
and weekly in CI; it executes the projects' own code with the caller's
privileges, refuses without that opt-in, and belongs on a disposable
machine) clones each project in `scripts/ecosystem/manifest.toml` at the
commit pinned there, runs its suite,
refactors a copy with the CLI defaults, runs the suite again, and compares
exit status and the normalized test outcomes, ignoring the warning tally,
and reruns any test whose result differs to tell a flaky difference from a
regression. The table is the final run on commit `a00511e0e0e0`, macOS,
Python 3.13, September 15, 2026, three projects at a time with two forked
workers each; the report, per-project JSON, and all logs are archived with
the release evidence. Platform and resource requirements are in
[KNOWN_LIMITATIONS.md](../KNOWN_LIMITATIONS.md#resources-and-platform).

| Project (revision) | Verdict | Files changed | Refactor s | Suite |
|---|---|---|---|---|
| anyio `f695900` | PASS | 12 | 34 | identical: 8 failed, 3926 passed, 337 skipped, 5 xfailed |
| arrow `2224255` | PASS | 2 | 2 | identical: 1902 passed |
| astroid `5d1a0a2` | PASS | 13 | 67 | identical: 3 failed, 2135 passed, 90 skipped, 15 xfailed, 35 subtests passed |
| attrs `8f76777` | PASS | 4 | 5 | identical: 4 failed, 1400 passed, 7 skipped, 1 xfailed |
| bidict `61e9827` | NO_CHANGE | 0 | 0 | no proposal at the default minimum |
| black `20622e1` | PASS | 2 | 14 | identical: 2 failed, 479 passed, 3 skipped, 8 subtests passed |
| bleach `f0355a7` | PASS | 10 | 197 | identical: 436 passed, 1 skipped, 3 xfailed |
| boltons `961dcff` | PASS | 13 | 18 | identical: 519 passed |
| cachetools `4500e3d` | PASS | 3 | 2 | identical: 333 passed |
| cattrs `5bf7c97` | PASS | 17 | 9 | identical: 2 failed, 1042 passed, 15 xfailed |
| cerberus `65e977d` | PASS | 8 | 36 | identical: 248 passed, 1 skipped |
| click `6aabf09` | PASS | 5 | 16 | identical: 2058 passed, 25 skipped, 31000 deselected, 1 xfailed |
| colorama `841634e` | PASS | 5 | 7 | identical: 38 passed, 14 skipped |
| croniter `3dd4d14` | PASS | 5 | 1101 | identical: 248 passed, 92 subtests passed |
| decorator `2322c7b` | NO_CHANGE | 0 | 0 | no proposal at the default minimum |
| deepdiff `79e4379` | PASS | 5 | 12 | identical: 7 failed, 1256 passed, 44 skipped, 1 error |
| django-forms `850e026` | PASS | 4 | 5 | identical: OK (skipped=2) |
| django-utils `850e026` | PASS | 6 | 5 | identical: OK (skipped=21) |
| dpath `26b7732` | NO_CHANGE | 0 | 0 | no proposal at the default minimum |
| feedparser `a22c552` | PASS | 9 | 4 | identical: 4297 passed, 8 skipped |
| filelock `4efd93e` | PASS | 2 | 3 | identical: 1456 passed, 54 skipped |
| flask `d73fa1c` | PASS | 3 | 2 | identical: 494 passed |
| funcy `5419a8f` | NO_CHANGE | 0 | 0 | no proposal at the default minimum |
| glom `fd70d30` | BROKEN_KNOWN | 5 | 7 | frame-relative: test_error.py asserts literal traceback frames, and the helper adds one |
| h11 `62c5068` | PASS | 6 | 26 | identical: 78 passed |
| html5lib `fd4f032` | PASS | 19 | 205 | identical: 972 passed, 28 skipped |
| httpx `b5addb6` | PASS | 12 | 8 | identical: 10 failed, 1407 passed, 1 skipped |
| humanize `3201e70` | NO_CHANGE | 0 | 0 | no proposal at the default minimum |
| idna `cd17392` | PASS | 1 | 1 | identical: 6445 passed, 1 skipped, 56 subtests passed |
| inflection `88eefaa` | NO_CHANGE | 0 | 0 | no proposal at the default minimum |
| isort `131f4ad` | PASS | 5 | 12 | identical: 2 failed, 623 passed, 1 skipped |
| itsdangerous `672971d` | PASS | 3 | 0 | identical: 297 passed |
| jinja2 `5ef7011` | PASS | 6 | 43 | identical: 911 passed |
| jmespath `2812594` | PASS | 5 | 1 | identical: 998 passed, 1 skipped |
| jsonpatch `d8e1a6e` | PASS | 1 | 1 | identical: 110 passed |
| jsonschema `865c27f` | PASS | 8 | 190 | identical: 7826 passed, 703 skipped |
| lark `9a4fb9c` | BROKEN_KNOWN | 8 | 20 | source-observing: lark.tools.standalone copies marked regions of named source files into one artifact, so a helper moved to another file is absent from it |
| loguru `48acf77` | PASS | 3 | 2 | identical: 1615 passed, 53 skipped |
| mako `411b4ac` | PASS | 10 | 21 | identical: 517 passed, 53 skipped |
| markdown `0d6afd1` | PASS | 10 | 9 | identical: FAILED (errors=364, skipped=110) |
| markdown-it-py `a5950ca` | PASS | 2 | 7 | identical: 1000 passed, 1 skipped |
| markupsafe `b2e4d9c` | NO_CHANGE | 0 | 0 | no proposal at the default minimum |
| marshmallow `c54aa72` | PASS | 2 | 1 | identical: 1190 passed |
| more-itertools `b2f3aff` | PASS | 1 | 4 | identical: OK (skipped=5) |
| natsort `e2328c2` | PASS | 1 | 0 | identical: 355 passed |
| networkx `4e74880` | PASS | 67 | 352 | identical: 9282 passed, 58 skipped, 741 xfailed |
| nox `fe27974` | PASS | 3 | 3 | identical: 906 passed, 47 skipped, 1 xpassed |
| oauthlib `40b0ab5` | PASS | 22 | 22 | identical: 703 passed, 2 skipped, 21 subtests passed |
| outcome `03ed621` | NO_CHANGE | 0 | 0 | no proposal at the default minimum |
| packaging `10590c1` | PASS | 10 | 14 | identical: 62434 passed, 1 skipped, 427 deselected |
| parsimonious `eb79639` | PASS | 3 | 3 | identical: 84 passed, 2 skipped |
| parso `7f5b142` | PASS | 3 | 5 | identical: 1985 passed |
| pathspec `f0fb3f4` | PASS | 6 | 2 | identical: 215 passed, 372 skipped, 280 subtests passed |
| peewee `2866df2` | PASS | 1 | 107 | identical: OK (skipped=176) |
| platformdirs `5921065` | PASS | 2 | 1 | identical: 1229 passed, 106 skipped |
| pluggy `0a49741` | BROKEN_KNOWN | 3 | 0 | frame-relative: _verify_all_args_are_provided warns with stacklevel through the extracted helper |
| prettytable `2a6cd4f` | PASS | 1 | 25 | identical: 338 passed |
| pycodestyle `d6c3854` | NO_CHANGE | 0 | 1 | no proposal at the default minimum |
| pyflakes `52cb729` | PASS | 10 | 111 | identical: 748 passed, 25 skipped |
| pygments `38f426a` | PASS | 45 | 89 | identical: 5330 passed, 16 skipped |
| pyjwt `b9f6a9d` | PASS | 2 | 3 | identical: 456 passed, 4 skipped |
| pyparsing `efd56db` | PASS | 5 | 12 | identical: 2140 passed, 27 skipped, 2041 subtests passed |
| pyrsistent `0c0b7ae` | PASS | 4 | 1 | identical: 536 passed, 102 skipped |
| pytest `53bc06b` | PASS | 16 | 32 | identical: 1 failed, 4515 passed, 126 skipped, 12 xfailed, 1 xpassed, 1 error |
| python-dateutil `48bd1af` | PASS | 6 | 12 | identical: 41 failed, 1991 passed, 47 skipped, 17 xfailed |
| python-prompt-toolkit `583b341` | PASS | 27 | 297 | identical: 156 passed |
| python-slugify `fee5aa3` | NO_CHANGE | 0 | 0 | no proposal at the default minimum |
| rich `9d8f9a3` | PASS | 15 | 62 | identical: 8 failed, 948 passed, 25 skipped |
| schema `310a123` | PASS | 1 | 1 | identical: 124 passed |
| six `c8e3940` | NO_CHANGE | 0 | 0 | no proposal at the default minimum |
| sniffio `6996e05` | PASS | 1 | 0 | identical: 3 passed, 1 skipped |
| sortedcontainers `3ac3586` | PASS | 2 | 21 | identical: 366 passed |
| sphinx `e44a40e` | PASS | 96 | 2513 | identical: 7 failed, 2383 passed, 35 skipped |
| sqlparse `60cdc64` | PASS | 2 | 2 | identical: 506 passed, 2 xfailed, 1 xpassed |
| starlette `03f12b7` | PASS | 5 | 5 | identical: 1249 passed, 2 xfailed |
| structlog `73393f3` | PASS | 6 | 3 | identical: 4 failed, 880 passed, 37 skipped |
| tabulate `268615a` | NO_CHANGE | 0 | 1 | no proposal at the default minimum |
| tenacity `3e58094` | PASS | 2 | 1 | identical: 183 passed, 1 skipped, 15 subtests passed |
| tomli `5a77b12` | PASS | 1 | 1 | identical: 17 passed, 1 skipped, 744 subtests passed |
| tomlkit `4b38bec` | PASS | 6 | 19 | identical: 1058 passed |
| toolz `568c2b8` | PASS | 5 | 40 | identical: 1 failed, 185 passed |
| tornado `7ed8156` | PASS | 40 | 380 | identical: 1173 passed, 157 skipped, 86 subtests passed |
| tqdm `9cf5a12` | PASS | 8 | 5 | identical: 168 passed, 11 skipped |
| trio `59d94d7` | PASS | 37 | 158 | identical: 9 failed, 536 passed, 62 skipped, 1 xfailed |
| typer `a80f6e5` | PASS | 5 | 27 | identical: 409 failed, 956 passed, 35 skipped, 2 xfailed |
| virtualenv `ca4025d` | PASS | 5 | 3 | identical: 356 passed, 31 skipped |
| voluptuous `44593ce` | PASS | 4 | 51 | identical: 182 passed |
| wcwidth `1e6b48d` | PASS | 3 | 4 | identical: 1 failed, 1364 passed, 10 skipped |
| werkzeug `6a604e0` | PASS | 15 | 15 | identical: 1024 passed |
| wrapt `f1586a5` | PASS | 5 | 4 | identical: 1 failed, 1222 passed, 8 skipped |
| xmltodict `6e29fba` | NO_CHANGE | 0 | 0 | no proposal at the default minimum |
Totals: PASS 75, NO_CHANGE 13, BROKEN_KNOWN 3, and no project unsupported,
broken, crashed, or timed out. A `BROKEN_KNOWN` verdict requires
every newly failing test to match a failure the manifest names, so a
documented limitation cannot hide an unrelated regression; the three are
frame-relative (pluggy's `stacklevel`, glom's literal traceback assertions)
and source-observing (lark's standalone generator copies marked regions of
named source files). Suites that already failed before transformation
(attrs, python-dateutil, toolz, wcwidth, wrapt) fail identically after it;
those failures are missing package metadata or environment-specific.

The corpus is 91 projects: 39 libraries from the first batch, 20 larger
or application-shaped projects added on September 13, 2026, and 32 more on
September 14 in three batches (oauthlib, parso, rich, typer, structlog,
cattrs, isort, PyJWT, xmltodict, arrow, six, tornado, trio, h11, jmespath,
dpath, loguru, DeepDiff, MarkupSafe, sniffio, outcome, Mako, html5lib,
bleach, feedparser, Cerberus, croniter, PrettyTable, parsimonious,
inflection, pyrsistent, jsonpatch). The September 13 batch was: Flask,
Werkzeug, httpx, Starlette, anyio, jsonschema, virtualenv, nox, Markdown,
tqdm, lark, peewee, prompt_toolkit, astroid, networkx (refactored without
its 77,000 lines of tests, `exclude = ["tests"]`), pytest, Sphinx, Black,
and Django's utils and forms packages driven by Django's own test runner.
Networkx has a two-hour budget and Sphinx ninety minutes; both finish.

The second batch found eleven defect classes before it passed, each now a
fixture in `tests/hostile_cases` (r93 to r100) and a row in
[ADVERSARIAL_REVIEW.md](ADVERSARIAL_REVIEW.md): import aliases
parameterized as expressions and alpha-renamed by the checker; imports and
unpacked targets not counted as bindings; annotations in function bodies
treated as free variables; a helper inserted into one class's method while
a same-named method of another class called it; a clustered call site
outside the function that received the helper; a value-producing block
whose branches only sometimes returned, called as `return helper(...)`; and
a clustered site whose bound name was read after a conditional rebinding.
The last two silently changed results (networkx's `is_isomorphic` answered
False for isomorphic graphs) and were caught only because the project's
suite covered the transformed lines.

The September 14 additions came in two batches. The first of them found two
more engine defects: a base-class name resolved by matching any class of that
name across the project, so a helper for oauthlib's OAuth 2 endpoints was
inserted into the OAuth 1 base class; and a helper placed in a function looked
up by name landed in the wrong same-named method, so tornado's call sites
raised `NameError`. Both are fixed with fixtures and review rows. The second
batch of ten (trio through Mako) found no engine defect, the first clean
batch; the harness also gained a rerun of any test whose result differs
between the two trees, which reclassifies a flaky difference as a pass, and it
now ignores the pytest warning tally, which shifts with line numbers rather
than test outcomes. A third batch of ten (html5lib, bleach, feedparser,
Cerberus, croniter, PrettyTable, parsimonious, inflection, pyrsistent,
jsonpatch) was also clean, so two consecutive batches of previously unseen
projects found no defect and the stopping rule is met.

## Verification gates on the 1.414 tree

- Python 3.11, 3.12, and 3.13: 1,257 tests passed on each, plus 34 subtests.
  Coverage is 89% against the unconditional 85% gate.
- Black, Flake8, strict mypy, Bandit, and all pre-commit hooks pass. Hostile
  fixtures are excluded from formatting because their layout is what they
  test.
- 26 single-file golden outputs: 2 changed (attribute and arithmetic
  arguments became thunks), reviewed by hand and executed. 3 cross-file
  goldens were stale relative to their inputs and the committed insertion
  policy and were regenerated.
- Hostile batteries at 1.414: 84 single-file fixtures, of which 43 were
  transformed and 41 rejected, and 6 cross-file fixtures; all preserve
  program output. (At `5ff2458`, September 19, 2026: 129 single-file
  fixtures, 87 transformed and 42 rejected, and 12 cross-file fixtures, 11
  transformed.)
- Performance with the defaults: the 5,000-line `more.py` reaches a fixed
  point in 23 s. See KNOWN_LIMITATIONS.md for package-level timings.

## Historical 1.414 limitations and outstanding work

- Hosted Linux CI had not run at the 1.414 checkpoint; its local runs were
  macOS. This historical statement is not the status of later releases.
- No wheel or source distribution had been rebuilt at that 1.414 checkpoint;
  preparation and artifact-hash approval were still required.
- Security support policy, confidential reporting channel, and repository
  visibility remain maintainer decisions recorded in RELEASING.md.
- Thunked arguments read as `__param_0()`. An inlining pass passes a thunk
  eagerly when the helper evaluates it first, once, and unconditionally,
  which covers the common `x = E` opening; thunks used repeatedly or after
  an effect stay deferred. The `rename-helpers` workflow can name the rest.
- The ecosystem corpus was 91 projects at 1.414 and reached 141 in
  September 2026; the
  largest, networkx and Sphinx, are refactored within hours-long budgets.
  No measurement yet says how much of each transformed block its suite
  exercises. The stopping rule for calling the pass rate stable was two
  consecutive batches of ten previously unseen projects with no new engine
  defect; the fourth and fifth batches (September 14–15) each met it, after
  the first three batches found defects. The September 17 batch of fifty
  found defects again, all in the features added since 1.618 (formatting,
  annotations, reuse) and in the cycle guard, rather than in the extraction
  core. That is stability on the sampled corpus, not a guarantee for an
  arbitrary project, which is why unattended use is still not claimed.
