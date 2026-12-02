# Changelog

All notable changes to Towel are recorded here. This file summarizes releases;
[docs/maintainers/RELEASE_LOG.md](docs/maintainers/RELEASE_LOG.md) keeps the detailed engineering log,
and [docs/maintainers/PRODUCTION_READINESS.md](docs/maintainers/PRODUCTION_READINESS.md) records the
ecosystem evidence behind each claim. The format follows
[Keep a Changelog](https://keepachangelog.com/). Versions are PEP 440
release numbers; see the
[version convention](docs/maintainers/RELEASING.md#version-number-convention).

## [Unreleased]

## [2.0.2]

### Fixed

- A `warnings.warn` call that Towel moves into a helper keeps naming the caller
  its `stacklevel` names: Towel raises the literal by one, and writes
  `stacklevel=2` where the call gave none. It decides what refers to
  `warnings` and `warn` from the module's bindings, not from their spelling,
  so a name bound only to `warn` (`_warn = warnings.warn`) is adjusted too.
  A block whose stacklevel it cannot keep that way is left alone with the new
  reason `unadjustable_stacklevel`: a computed level or `skip_file_prefixes`;
  a call in a lambda, comprehension or nested function; the `warnings` module
  or `warn` passed, stored or used other than by a direct call; a name bound
  to `warn` and to anything else, including a builtin, a dunder (Python binds
  some, such as `__annotate__`, with no statement to show it) and a private
  name under any spelling class name mangling gives it; a call that passes
  `stacklevel` on; a call of a same-module function, class or lambda that warns
  for its caller, or an attribute read of such a method or property; a helper
  in another module or an existing function. Where `warn` or such a function
  reaches a value other than a name, Towel moves no block of that module.
  [Known limitations](docs/KNOWN_LIMITATIONS.md#warnings) gives the exact
  conditions. The corpus pins for jsonschema, beautifulsoup4 and pluggy are
  gone.
- The remedy printed for `unproven_import`, and the reasons table on the
  website, link the published section on resolving import refusals instead of
  naming the repository file `docs/CROSS_MODULE.md`.
- A cross-module "Reuse" no longer counts the file that defines the reused
  function as changed: the console's "Would change N file(s)" and JSON
  `applied_by_file` name only files whose bytes the run rewrote, also when a
  run stops at its time limit.
- A helper can resume a generator that changes a caller's closure cell before
  the extracted code reads it. Since 2.0, both modes could pass the old value
  to the helper, even choosing the wrong exception handler. Pairs of blocks
  and later sites joining their helper now defer reads of closure cells and
  free variables, or leave the site alone. This also fixes early reads of
  module data in tuple arguments and at joining sites.
- Turning a deferred argument back into a value now preserves the order of
  reads, writes and exceptions in both modes. In relaxed mode a callback
  could run before the helper read module data or a builtin, or before it
  wrote a global. In either mode an argument that raised could skip a store
  the exception handler should have seen. The same rule covers assignment
  expressions and nonlocal stores. Relaxed mode still passes stable module
  functions, classes and imports by value and now recognizes class-private
  global declarations that can change such a binding.
- Choosing a unary expression as a by-value argument could move `~1.5`
  before a global store, or evaluate `-"a"` in a branch the program never
  took. Both modes now check the operator and its operand before moving it
  across a store or out of a branch.

### Validation

- Every ecosystem corpus row now names a full commit: the harness refuses a
  `rev` that is a branch, a tag or `HEAD`, and the release evidence check
  refuses a corpus run against such a manifest. `towel-main` had followed
  GitHub main, so a fresh clone in the 2.0.1 campaign tested a ~15,000-test
  suite that outran its 3,600-second limit in strict mode; it is pinned to
  that commit, `1c6a3615`, and its phase limit is raised to 7,200 seconds,
  because the pinned suite alone needs about an hour.

## [2.0.1]

2026-11-26

### Fixed

- `rename-helpers DIR --list --json` reads the before/after records beside
  individual output files. Each helper gets the records from its own file.
- A cross-module refactoring counts once toward `--max-refactorings`, the
  console total and JSON `applied`. JSON `applied_by_file` gives the count
  for each changed file.
- When a preview would change code, `--explain` identifies the staged source
  used for refusal line numbers. When the list reaches its limit, it shows
  how to trace declined pairs even for a single file.
- `# towel: no-extract` accepts a reason after whitespace. Both modes warn
  about an unrecognized or misplaced `# towel:` directive.
- With redirected stdin, bare `rename-helpers` prints the assistant prompt
  and exits successfully. On a terminal it explains how to submit or cancel.
- A member project reads its own checker, formatter, pre-commit and message
  extraction settings. Discovery stops at the nearest packaging or repository
  boundary. Verification still checks a member change under every enclosing
  Pyright configuration in the checkout, including consumers outside the member.
  Enclosing mypy configurations and applicable strict CI commands also get
  their own verification runs.

### Packaging

- With `SOURCE_DATE_EPOCH` set, two builds of one commit by the same tool
  versions now give byte-identical sdists, as they already gave identical
  wheels. The release evidence check requires it.

## [2.0]

Towel 2.0: a relaxed default that extracts far more, and plain calls in place
of strict mode's bookkeeping. The [documentation](https://ericeallen.github.io/towel/)
is now a site, and shows every command's output.

### Upgrade notes

- **Relaxed mode is the default.** Towel assumes a program does not depend on
  exactly when Python frees an object it no longer uses; that reading an
  attribute, indexing, comparing, arithmetic and truth tests have no side
  effects; and that module functions, classes and imports are not rebound
  while a helper runs. A lambda that uses only its own parameters may move
  into a helper, which changes its `__qualname__`. Objects that clean up
  something the program can still reach (temporary directories, open files
  and sockets, pools, memory maps, weak references) are kept alive, or the
  block is left alone (`resource_lifetime_unproven`). `--strict`, or
  `strict = true` under `[tool.towel]`, keeps 1.949's guarantees, though it
  extracts some shapes 1.949 did not and declines others
  ([relaxed and strict](https://github.com/ericeallen/towel/blob/v2.0/docs/RELAXED_AND_STRICT.md)).
  The Python API's default is relaxed too: pass `strict=True` to keep 1.949's.
- **Formatting follows the project.** Inserted code is formatted with Ruff or
  Black only when the project configures one (in its settings or a standard
  pre-commit format hook) or its analyzed files are already formatted by one;
  otherwise Towel says so and leaves formatting alone. A note names the choice:
  `Note: formatting generated code with Black (all analyzed files already
  formatted).` `--no-format` still turns formatting off. 1.949 ran Black
  regardless.
- **`preview --check` exits 3** when it would change code. Status 3 is new, and
  only `--check` returns it.
- **Abbreviated options are refused**: `--summ` is exit 2, `unrecognized
  arguments`. Scripts must spell options in full. `preview --quick` cannot be
  combined with `--json`, `--summary`, `--diff`, `--inventory`, `--stats` or
  `--check` (exit 2).
- **Console messages changed** throughout (for example, a declined prompt
  prints "Cancelled; nothing was written." and exits 1). Scripts should read
  `--json`, whose schema is the [compatibility contract](https://github.com/ericeallen/towel/blob/v2.0/docs/COMPATIBILITY.md).
- **`rename-helpers --llm` is deprecated**: it prints a warning and will be
  removed; the prompt is the same for every assistant.
- **`--time-limit` above 100,000,000 seconds is refused** (exit 2) instead of
  ending in a traceback.
- **Fewer workers by default**: at most eight, the core count and what fits in
  memory. `--jobs N` or `TOWEL_WORKERS` overrides it.
- **Progress defaults to `auto`**: a bar on a terminal, nothing in a pipe, and
  no warning when tqdm is missing.
- Unknown rename keys are refused with exit 2, and a rename without a project
  root needs `--complete-scope`.

### Added

- In relaxed mode, callers pass arguments as themselves wherever that cannot
  change what runs, and call helpers directly; `lambda:` remains only where an
  expression must run later, repeatedly or conditionally. Strict mode keeps
  1.949's form.
- Copies that differ in an attribute of a name the block itself binds become
  one helper with a callback (`lambda item: item.weight_kg`).
- A block of statements that duplicates the whole body of an existing
  function becomes a call to that function ("Reuse NAME"), where nothing can
  rebind the function while it runs; strict mode also needs the whole program
  in view (`--complete-scope`) and no handoff of objects to the function.
  Identical generated helpers become one. A repeated expression gets a new
  helper.
- Repeated multi-line expressions, blocks repeated inside one function, blocks
  that `await` (as `async def` helpers), differing f-string text and
  consistently renamed locals are extracted. With `--cross-module`, relaxed
  mode also lets a shared helper read builtins and common imports by name and
  take in equal literals, and a run that shares nothing between modules says
  what each pair lacked.
- When a function has more than 1,024 blocks that could match elsewhere in
  its own body, Towel retains up to 1,024 for comparison. The run
  reports the limit. `--explain` and JSON locate each affected function.
  All its blocks still participate in comparisons with other functions.
- Every run reports what it read (`Analysed 2 Python files (4 functions)`) and
  what it skipped. A run that extracts nothing says why, in a sentence per
  reason, with what you can do; after a run that extracted something,
  `--explain` includes the matches it declined. For each reason it shows up to
  20 distinct places, their closest matches and how many more places qualify.
  In relaxed mode, files that do not parse are skipped with a warning;
  `--strict` still refuses them.
- An empty search says when it could not see everything: `No repeated code
  found in the code Towel examined in 12 files.`, then `12 files hold
  module-level code or early-return guards that Towel does not examine;
  --explain lists them.` Once Towel finds similar code, including matches it
  declines, these coverage details appear only with `--explain`, which names
  each file and what to do about it. JSON always has the full
  `analysed.not_examined` list (`path`, `module_statements`,
  `early_return_guards` and, when the per-function block limit is reached,
  `limited_functions`). An empty search that omitted code reports
  `not_fully_examined`.
  Exit statuses are unchanged.
- A relaxed run first notes code that may depend on when objects are freed
  (`__del__`, weak-reference callbacks and the like), naming each place.
  `--quiet` hides the note; `--json` reports it in `relaxed_findings`.
- `[tool.towel]` in `pyproject.toml` sets defaults (`--no-config` ignores it);
  a `towel-check` pre-commit hook; `--quiet`; `--jobs`; `--include-ignored`;
  `--complete-scope` on `dry` and `preview`; `dry --no-helper-metadata`;
  `rename-helpers --format`; `-V`; `python -m towel`.
- `rename-helpers --preview` prints a unified diff, and the naming prompt
  shows each helper's whole source and a call site. `recover` says what it
  restored.
- In relaxed mode, a typed project whose configured checker is missing, or
  whose own check cannot run or fails to finish (a timeout, for example), runs
  unverified with a warning that names the failure, and unannotated changes
  proceed past unresolved imports. Strict mode still refuses.
- JSON results gain `mode`, `types`, `config_path`, `outcome`, `analysed`
  (with `skipped` and `not_examined`), `left_alone` and `relaxed_findings`,
  and an incomplete preview's `partial_diff` and `finally_confirmed`
  (schema 1, additive).
- New reasons for leaving code alone: `generator_block`,
  `coroutine_exception_boundary`, `resource_lifetime_unproven`,
  `repeated_statement_group` and, in strict mode, `truth_test_repeated` and
  `lifetime_order_uncertified`.
- Python 3.14 and 3.15. Strict mode's lifetime guarantees are certified for
  3.11 to 3.13; on later versions it leaves alone what they cover, so install
  on 3.13 to use `--strict` (`uv tool install --python 3.13 code-towel`).

### Changed

- `dry` asks once, after the analysis, naming the files it will change, and
  warns about uncommitted changes in place; `towel dry PATH` alone explains
  that it needs an output.
- Help lists options in four groups, states each default and fits the terminal.
- Helpers keep the source's parameter order, spelling and indentation.
- A helper that would only bundle independent repetitions of one operation,
  such as a whole run of asserts or a signature made of repeated groups of
  inputs, is not proposed, in either mode (`repeated_statement_group`).
  Dependent computations remain eligible.
- Strict mode extracts the value of an assignment it declines to extract
  whole.
- Files Git ignores, and `build/`, `dist/`, `site-packages/` and `*.egg-info`,
  are not analyzed.
- `preview` and `dry` help say when declined matches appear. The first naming
  example lists helpers, an import cycle no longer suggests adding an import,
  typed warnings show one severity label, and the formatter note names
  `code-towel[format]`.
- Within a run, Towel reads the project's declared Python versions once, and
  reuses syntax, comment and block-only checks for code a rewrite left
  unchanged. Memory stays bounded on large projects: relaxed mode follows
  re-exports, cyclic star imports included, only to a fixed depth, and Towel
  keeps only the declined matches it can show. Relaxed mode still takes much
  longer than strict mode on large, repetitive code, because it applies more
  refactorings and analyzes again after each
  ([performance](https://github.com/ericeallen/towel/blob/v2.0/docs/PERFORMANCE.md)).

### Fixed

- A crash on a namespace package whose modules mypy renamed.
- After `--time-limit` exits with status 124, later commands and API calls in
  the same process use their own skipped files and exclusions.
- `--time-limit` in a process that inherits a running interval timer exits 1
  with `Error: --time-limit conflicts with an already active interval timer`,
  and leaves that timer running. With `--json`, Towel emits one error result.
- On Python 3.11 and 3.12, a symlink loop met during project discovery is a
  normal command-line error, with valid JSON under `--json`.
- A strict parse refusal also says when the running Python is below the
  project's declared minimum.
- The guide links in an installed command's help point to the built guides.
- Ctrl-C, SIGTERM or a `--time-limit` that arrived while Towel was drawing
  progress or talking to a type checker could leave the command hung instead
  of exiting (130, 143 or 124). One signal now stops it, on every supported
  Python, including 3.14.
- Group SIGINT and SIGTERM exit 130 and 143, respectively, even when workers
  die first.
- When a deadline poll expires just before its alarm fires, Towel finishes
  progress cleanup and reports `time_limit` with exit status 124.
- `preview` no longer fails on a file that does not decode.
- Negative counts and huge time limits give argument errors, not tracebacks.
- Inserted helpers keep section comments with the code they belonged to;
  helpers shared across modules get two blank lines; `rename-helpers --list`
  keeps method indentation; mixed line endings are preserved; `dry` warns
  about inputs it could not copy.

### Maintenance

- The documentation is a site built with Zensical (`just docs`); maintainers'
  records moved to `docs/maintainers/` and design records to `docs/design/`.
- The release gates refuse wording in the README, SECURITY.md, CONTRIBUTING.md,
  the documentation index and the quick start that says whether their own
  version is published.
- Ecosystem harness: a refusal the manifest reviews (`expected_refusal`) is
  `REFUSED`, which passes only while it lists exactly the reviewed problems;
  any other refusal or crash still fails. The manifest pins the reviewed
  watchdog 6.0.0 (Werkzeug) and pytest 9.1.1 (Black), and the Ecosystem
  workflow stages python-dateutil's timezone archive, so the weekly run
  measures what the release campaign measures.
- Ecosystem harness: refactors run in the requested mode (`--strict` for the
  strict corpus). When relaxed mode changes a project's tests, the harness
  refactors it again in strict mode and tests that; a change a reviewed
  `relaxed_assumption` traces to a named assumption, with the strict suite
  unchanged, is `RELAXED_ASSUMPTION`, a project for strict mode. Release
  evidence covers the corpus in both modes.

## [1.949]

Product-experience and maturity improvements. See the
[release history](https://github.com/ericeallen/towel/releases) for completed
validation and publication records. The dated
[preparation checkpoint](docs/maintainers/PRODUCTION_READINESS.md#1949-preparation-checkpoint-november-8-2026)
retains the status of its original candidate.

- Select extractions using the complete helper and every rendered caller,
  including ownership boxes and deletions. Larger bodies and control flow no
  longer bypass the usefulness check. Small safe transformations remain available
  through the existing Python API opt-out; semantic verification is unchanged.
- Show one concise summary and diff in complete preview. Add `--summary`,
  `--diff`, `--inventory`, versioned preview/dry `--json` results, and `--explain`
  for source-located decline reasons. Human-readable output has changed; scripts
  should use the documented JSON schema instead of parsing console text.
- Return failure for declined confirmation or closed interactive input; send
  human errors consistently to stderr. Explicit interruption returns 130.
- Add `--time-limit SECONDS` to preview and dry. An expired run exits 124 before
  publishing output. Final publication and cleanup finish safely even when that
  extends beyond the time limit. Structured errors distinguish unknown dry
  publication state from a confirmed absence of output.
- Put installation and a complete copy, extract, rename, test and adopt tutorial
  first. Preserve historical release evidence in its own guide. Naming a copied
  complete project no longer requires adopting it first.
- Define CLI, JSON and library compatibility commitments; expose supported
  library entry points through `towel.api`. Warn on newer Python interpreters
  outside the validated 3.11–3.13 range and add installed-wheel macOS CI.
- Allow documentation-only release amendments to reuse unchanged runtime
  evidence while independently checking rebuilt archive contents, tool versions,
  installation smokes and documentation. Runtime, configuration, version and
  harness changes still require fresh complete validation.

## [1.948]

Correctness and CLI repairs after 1.947. See the
[release history](https://github.com/ericeallen/towel/releases) for completed
validation and publication records. The dated
[preparation record](docs/maintainers/PRODUCTION_READINESS.md#1948-preparation-checkpoint-november-5-2026)
retains the status of its original checkpoint.

- Require the live GitHub default branch to contain the validated release and
  present its version and documentation before publication. A release-event
  workflow rechecks that public view. Refresh the default-branch documentation
  with the completed 1.947 publication and validation results.
- Repair four silent miscompilations of 1.947 found from the Gemini review of
  October 31 ([report](docs/maintainers/reviews/gemini-2026-10-31/REPORT.md)):
  - A method's bare read and a method's `nonlocal` now resolve past the class
    body to the enclosing function, as Python resolves them, so a variable
    another function rebinds is no longer passed eagerly because a class
    attribute shares its name.
  - A statement after a semicolon on a block's last line counts as a later
    read, and the orphan check uses the method that holds each block rather
    than the last method of that name.
  - A comprehension in a nested function's default, decorator or annotation,
    or in a class's bases, runs in the enclosing frame (PEP 709), and now
    declines a thunk whose cell it would empty.
  - A name a `while` test binds and the loop body or `else` clause deletes is
    no longer taken as bound after the loop, so a renamed binder keeps the
    name `UnboundLocalError` reports.
- `towel --help` shows `rename-helpers` with the target it requires; the
  example without one was refused.
- The interactive cost note names only a type checker the run will start, and
  is left out when none will; it counts the files the run analyzes, without
  environments or `--exclude`d directories.
- Under the default `--progress tqdm` without tqdm installed, the apply phase
  draws the inline bar the analysis phases already drew, and the warning says
  so. `--progress detail` logs each pass of a single-file `dry` or `preview`,
  as it does for a directory, instead of nothing.

## [1.947]

Audit repairs after published 1.946; see the [1.947 overview](docs/maintainers/RELEASE_1_947.md).
Published October 26, 2026 from `8a853126f5499eb11dfa04fbe304dc332dc5ef73`.
The [GitHub release](https://github.com/ericeallen/towel/releases/tag/v1.947)
records the completed validation, known corpus limitations, performance
comparison and exact distribution hashes. Earlier dated preparation records
retain the state of their original candidates.

- Parameter renaming follows Python's class-private binding identity through
  nested classes, methods and closures, preserving unrelated private references
  and rejecting destinations that would capture a mangled binding.
- Helper renaming matches Unicode identifiers by Python's normalized identity
  and edits their original token spans, including definitions and keyword calls.
- Functions without a structural partner skip block enumeration. Eligible
  intervals reuse per-suite prefix facts instead of repeatedly scanning the
  same statements; pair budgets and ordering are preserved. Singleton blocks
  no longer inflate the budget warning's block count.
- Possible `__builtins__` replacement conservatively declines explicit reads
  that can fall back from globals to the captured mapping, including custom
  names and currently module-bound names, plus implicit import and class-building
  lookups. `--parameterize-builtins` does not bypass this rule. Explicit local,
  parameter and cell reads, compiler-constant `__debug__` and mapping-independent
  blocks retain their ordinary rules. Scope analysis follows evaluated definition
  heads and generator outer iterables, with conservative coverage of inlined
  list/set/dict comprehensions. Wildcard exports and enclosing-scope assignments
  in callable defaults/annotations are included. Any ordinary attribute store
  or deletion of `receiver.__builtins__` in the analyzed program makes every
  module's mapping uncertain, including through unknown receiver aliases and
  excluded runnable files. Warning-free inputs reuse the
  source-only guard verdict within an analysis, avoiding repeated lexical scans
  while preserving native warning replay and parser-limit checks. See the
  [captured-mapping policy](docs/design/GENERATED_CODE_RULES.md#arguments-and-evaluation).
- Local refreshes preserve incremental candidate pairing when the project root
  and builtin-mapping hazard are unchanged. Changing which files a refresh
  visits no longer triggers a full re-pair; genuine dependency changes and
  missing historical observations still invalidate conservatively.
- Generated code uses each modified file's formatter and configuration. Ruff
  import sorting recognizes standalone, extended and nested configurations
  through native effective settings and honors disabled/per-file rules.
  Transient configuration-query failures are reported and retried rather than
  cached as disabled sorting. File-specific policies share one Black worker per
  formatter factory and one isort worker per directory import-sorter factory,
  avoiding a retained process for every selected file. Each request retains
  its file's settings and exclusions; separate factories remain independent.
- Rename definition selection is separate from project-wide consumer analysis.
  Batches needing edits outside the target refuse atomically; unmarked CLI
  projects require an explicit `--complete-scope` declaration.
- Ordinary raw-regex brace escapes and comments no longer prevent reuse of
  warning-free module facts merely because an earlier source fragment resembles
  a formatted-string prefix. Token checks prove each affected escape belongs to
  an ordinary raw string or comment; uncertain and warning-capable inputs retain
  fresh native parsing. This repairs the repeated parsing behind the PrettyTable
  corpus timeout without changing cache bounds or source-correspondence proofs.
- On Python 3.12 and later token streams, warning-free raw formatted-string
  literal segments can reuse parsing facts even when a backslash precedes a
  replacement field. Admission follows the innermost string and excludes
  replacement fields and format specifications. Nested nonraw strings and
  warning-capable syntax retain native diagnostics; Python 3.11 remains
  conservative for these escapes.
- The corpus harness distinguishes an expired deadline from a process killed by
  a signal. A killed refactor remains a hard failure and cannot trigger an
  untyped retry or adoption of partial output. The harness and `just ecosystem`
  default to one project worker so consumer tests and checker processes do not compete
  with another project for the same container memory budget.

## [1.946]

Named for ln 7, approximately 1.945910149. PyPI publication was verified on
October 19, 2026. The historical preparation record below retains its original
sources, measurements and incomplete candidate gates. The maintainer had
requested scoped source-proof reuse, fresh supported-interpreter suites and
cache-on/off output comparisons; see the dated
[publication checkpoint](docs/maintainers/RELEASING.md#1946-publication-checkpoint-october-18-2026).
Changes since released 1.792 are described together in the
[1.946 overview](docs/maintainers/RELEASE_1_946.md).

The completed development audit at `9d57b0d` passed 10,583 tests and 45
subtests, with 32 skips and 93.478% coverage. Six consumer original-command
pairs and their 531 generated Python outputs matched the retained references.
At that preparation checkpoint, the versioned 1.946 source and artifacts still
needed their own release gates.
The latest completed versioned cohorts use `a6dc6ed` (1.946) versus published
`44d7795` (1.792): Voluptuous means were 90.984 → 87.569 seconds (−3.75%),
and Click means were 47.165 → 58.195 seconds (+23.39%), with two shared-host
samples per source per workload. Rich has zero actual samples in this new
campaign; its measurements and fresh full release gates remain pending.
The [current eight-sample record](tests/release_evidence/1.946-warning-guard/README.md)
retains original pairs, repeated outputs and closure. Profiling `0b3494c`
on 2026-10-18 (shared native host, interleaved samples) measured Rich at
+7.6% and attributed it to the fresh source-correspondence proof for `if`
outputs, which the 2026-10-10 decision keeps uncached. Click's larger
difference mostly pays for its fifth extraction. The regression ships
documented; see [where the remaining time goes](docs/maintainers/RELEASE_1_946.md#where-the-remaining-time-goes-profiled-on-0b3494c).

On the earlier `9d57b0d` eight-sample shared-host comparison, complete cold CLI
means were 46.53 → 56.69 seconds for Click (+21.85%) and 99.77 → 177.70
seconds for Rich (+78.10%) versus released 1.792. These are two samples per
version per workload, not an isolated-host or general speed claim. See the
[performance evidence](docs/PERFORMANCE.md) and
[readiness report](docs/maintainers/PRODUCTION_READINESS.md).

### Improvements and repairs

- Reuse successful whole-module source-correspondence proofs only for explicitly
  owned immutable trees during one analysis. Keys retain source and parser-limit
  identity. Caller trees, warning-capable sources, disabled memoization and
  materialization keep fresh proofs. Optional AST immutability checking detects
  changes to a warmed owner. Each analysis releases its proof entries.

- Account for every candidate pair with `--stats` (`dry` and the complete
  `preview`). Each pair of the run's last whole analysis is counted once:
  declined, a duplicate of an earlier pair's proposal, dropped for overlapping
  a kept proposal, or emitted. The run's helper signatures are counted as
  verified or refused by the type checker. `RunReport` carries the same counts.
  The flag only reports, so output files are identical with and without it.
  This completes the user-facing part of the post-1.772 loss statistics.

- Admit ordinary raw-regex brace escapes to the existing typing-fact cache
  when they precede every possible formatted-string start. Repeated queries
  reuse immutable module facts; warning-capable formatted strings still take
  the fresh native parsing path. This repairs a reproduced performance defect
  without changing warning filters, cache bounds or parser-limit keys.

- Distinguish complete even backslash runs from unmatched odd escapes before
  formatted-string braces. Paired literal backslashes no longer cause this
  warning-guard refusal; potentially warning-capable odd escapes keep the
  native diagnostic path and all existing token checks. Repeated eligible
  queries reuse the existing immutable facts without new caches or bounds.
  The seven-file focused battery passed 479 tests with 221 version skips;
  3,719 external controls per native Python 3.11–3.14 passed. These are scoped
  correctness/cost controls, not timing or full-release evidence. Fresh final
  gates remain pending; the earlier numeric measurements retain their sources.

- Share warning-free raw f-string literal analyses on Python 3.12. Distinguish
  literal text from replacement fields while retaining native warning checks
  for raw format specifications and nonraw nested strings.

- Limit source-cache keys to native strings/bytes so subclass methods cannot
  change cache behavior. Include parser limits in typing-form and namespace
  syntax cache keys, and keep warning-capable parses on the native path.

- Reuse immutable lexical warning classifications while scheduling IF proofs
  within one owned analysis, including sources larger than the process cache's
  character limit. Bound retained source storage and keep every ownership
  check, native diagnostic fallback, and admission proof fresh.

- Snapshot bounded-cache keys during iteration so standard mapping item and
  value views tolerate reads that promote entries in the LRU order. Keep
  ordinary lookups, eviction and explicit ownership release unchanged.

- Postpone fresh IF source proofs until binding, shape and unification checks
  pass within an engine-owned analysis of ordinary original source. Keep
  both the initial admission and aligned-output proofs before helper construction,
  with the existing early order for direct and warning-capable calls.

- Release bounded-cache entries and weight bookkeeping on explicit cleanup
  even while memoization is disabled, so analysis scopes can always drop owners.

- Reuse immutable later-read statement facts within one engine source-analysis
  scope. Preserve traversal and diagnostic records, calculate lifetime outputs
  on every call and return fresh sets; keep direct, disabled and mismatched-owner
  queries lazy and release the bounded function cache at scope exit.

- Consult the bounded lexical eligibility cache before searching repeated
  warning-free source text; preserve native diagnostics, disabled and oversized
  bypasses, source storage limits and fork-safe bookkeeping.

- Reuse IF binding and flow facts from private original-source syntax within
  one bounded analysis context. Keep every accepted current-module comparison,
  function identity and selected-suite ownership check fresh; preserve native
  warning behavior and the uncached path when memoization is disabled.
- Reuse immutable instability and runtime byte-value facts per original source
  statement during analysis. Release the summaries with that context, recompute
  direct library calls and keep generated-helper literal checks fresh.

- Reject impossible IF binding transfers from local syntax, binding and flow
  facts before parsing, comparing or mapping the whole module. Keep graph
  checks cycle-safe and require fresh exact module identity and ownership
  for every admitted certificate and aligned-output reproof.
- Keep captured comprehension targets that share an outer free binding at
  their original sites. Moving the comprehension can change compiler cell
  restoration on Python 3.12 and 3.13, altering later reads and exceptions.
  Preserve ordinary uncaptured and independently bound comprehension cases.
- Recover fresh local outputs from contiguous blocks inside IF-only suites.
  Certify the original source, branch location and definite initialization;
  return every later-read or lifetime-required value in the existing cleanup
  order. Reprove the aligned outputs without caching the verdict. Keep
  unsupported ancestry, rebinding, captures and existing ownership guards
  restrictive, and reject ineligible sites before whole-module validation.
- Order eligible leading thunk parameters by their certified evaluation sequence
  before eager inlining. Reorder only contiguous eligible slots within each
  positional signature segment; preserve other parameters, the positional-only
  boundary and every caller's immutable-result proof. Pair and cluster
  reconstruction use the same pass.
- Preserve narrowing obligations when generated predicates stay deferred;
  decline helpers whose separate values or thunks lose those proofs before
  annotation fallback. Keep proven return types when an unannotated caller
  adds no declared constraint.
- Keep Optional-aware result thunks eligible. A read of a tested subject does
  not itself require narrowing; use the checker's rejected operand and original
  caller correspondence before weakening helper annotations. Cover named
  arguments, reflected comparisons and Pyright Optional-operand and receiver
  diagnostics while leaving ambiguous operands unresolved.
- Preserve declared return and assignment refinements, including fixed tuple
  components, before helper annotations can widen to `Any`. Require the original
  caller's matching obligation; a provisional helper signature must not reject
  valid nullable returns.
- Match those declared obligations across early returns, repeated branch returns,
  nested annotated assignments and fixed tuple assignments. Preserve exact
  getter correspondence and unchanged local aliases before refusing `Any`
  fallback; unrelated returns do not erase a matching declaration.
- Keep thunks deferred when their result lifetime is unknown. Eager evaluation
  requires an immutable result proof from every caller as well as the existing
  evaluation-order proof; preserve temporary release and exception cleanup.
- Unify differing constant occurrences without changing equal literals at other
  positions. Reuse a parameter only when its complete typed column agrees across
  callers; preserve caller literal pools, syntax pins and the existing budget.
- Preserve useful shared f-string helpers by passing common exact-string
  fragments from their original callers; retain formatting effects, literal
  identities and the complete helper argument budget.
- Preserve compiler-pooled literal identities: pass complete literal expressions
  when replacing their parts would rebuild objects, and pass shared non-global
  literals from their original callers within the existing interface budget.
  Keep unproved folded floating arithmetic and lexically private single-byte
  literals at their original sites; retain safe shared helpers.
- Reuse whole-body ownership certificates and immutable source/compiler facts
  under exact source, syntax, location and parser-context keys; preserve runtime
  guards and independently reprove each certificate during materialization.
- Handle malformed non-table Poetry configuration during cross-module import
  analysis without losing valid PEP 621 dependency restrictions.
- Certify readonly lookup suppliers in the independent scope oracle without
  exempting generated names or unrelated caller bindings; retain the exact
  grammar/binding regressions and adversarial negative controls.
- Review the proposal backlog against the released implementation and separate
  remaining research from completed, superseded and retired ideas.
- Clarify completed 1.792 release validation separately from its historical
  preparation records.

## [1.792]

Named for ln 6, approximately 1.791759469. Changes since 1.772.
The measurements below retain their original development-source identities;
release verification binds the final versioned source to its own evidence.

- Explain why independently mutable class aliases keep lookup suppliers, and
  why an unread ownership holder preserves original argument lifetimes.
  Distinguish shared spellings from shared bindings and document equal
  higher-order literal promotion as an explicit API opt-in.
- Decline tiny straight-line helpers whose complete interface and call wrappers
  outweigh their shared work under the documented initial calibration.
- Place a helper according to its completed runtime receiver/class-frame needs
  and account for the actual receiver and lifetime holder in its budget.
- Reuse immutable block free-variable facts only within one unification, copy
  mutable results for callers and clear the facts on reset or release.
- Remove the inner rendered-variant checker-refusal memo. Every variant submitted
  to project checking is checked again; configuration and known-error matches
  cannot certify changed, absent or external stub providers. The outer exact
  completed-proposal rehearing cache remains separately qualified by its
  candidate, revision and recognized context requirements.
- Refresh CLI defaults, scoped opt-out boundaries and release status. The latest
  development audit follow-ups passed 9,697 native tests and the 93% coverage gate.
  Matrix, corpus and final release gates were pending at that checkpoint; earlier results retain their
  original identities. The block memo halves repeated work in its bounded
  control, with no measured complete-command wall benefit.
- Add `# towel: no-extract` immediately after a function signature's final
  colon to protect that definition and its nested bodies on every pass.
  Unmarked code remains eligible. This protects the definition, not its
  absolute line position, module namespace or unmarked callers and callees;
  see [the scoped opt-out](docs/CLI_GUIDE.md#protect-a-function).
- The soundness requirement is to preserve the behavior of programs that do
  not use reflection or self-instrumentation, including through their callees.
  Violations within that scope must be fixed or the transformation refused.
  Reflection and self-instrumentation are outside the preservation guarantee,
  including source/AST/bytecode/frame/namespace observations and body or class
  transformations applied by decorators, ordinary calls or hooks. Towel no
  longer scans or refuses code to protect those behaviors. Ordinary
  nonreflective semantics remain covered. The October 2 decision supersedes
  the recognized-instrumentation and source-reader protections recorded in
  historical development and release records; their validation facts retain
  their original source and policy scope.
- Preview now runs the same checked, formatted fixed-point pipeline as dry in
  private output and shows its final diff and helper inventory. Use explicit
  `--quick` for a partial structural listing. Input files remain unchanged.
- Reuse equivalent helpers introduced earlier in the current run where the
  call and host are proved compatible, avoiding redundant forwarding chains
  while preserving existing functions' independent bindings.
- Generated helper signatures omit free names used only inside caller-side
  thunks; differing attribute lookups no longer spend unused child parameters.


### Fixed

- Retain block-bound results of ordinary factories and other calls across
  helper return, preserving observable resource and finalizer lifetimes,
  including aliases and the relative cleanup order of multiple results.
- Preserve caller ownership of opaque values returned by properties,
  subscription, operators, iterators and context-manager enter protocols.
  Count nested bindings at their actual source positions and refuse unsafe
  exceptional ownership transfers to an outer handler or context manager.
- Preserve cleanup relative to caller-held values on normal and exceptional
  exits. Refuse unsafe partial frame splits; certify whole-body argument
  transfer on CPython only when original bindings and cleanup order are proved.
- Spell lifetime-only caller bindings with hygienic underscore names when no
  outside code reads, rebinds or deletes them, preserving configured lint checks.
- Discover Ruff without importing project-owned modules; run Black and isort in
  persistent isolated workers with bounded replies and parent-exit cleanup.
- Reject malformed Pyright diagnostics before changing stored checker errors;
  abandon the warm session and require the normal cold-check fallback.
- Quote executable recovery remedies, including paths with spaces and shell
  metacharacters, and use portable permission-command option ordering.
- Preserve known tuple-element types when another retained result is `Any`.
- Treat all context managers as potentially suppressing exceptions, keeping
  conditional reads of possibly unbound locals at their original sites.
- Report optional naming-sidecar write failures as warnings after successful
  source publication, with a successful command exit and preserved collisions.

### Changed

- Generated annotation imports use the immutable guard `if 0 > 1:`. They stay
  inert when ordinary code changes `typing.TYPE_CHECKING`; existing guards
  retain their behavior. Both mypy and Pyright still validate the imported types.
- Cross-module bare builtin reads now decline by default, except `__debug__`.
  `--parameterize-builtins` preserves caller-side lookup timing with thunks;
  their inferred annotations retain the callable result type. Other callable
  module bindings also retain their original lookup timing.

- The README is a short introduction, with a documentation index and separate
  guides for CLI use, typing, generated code, naming, cross-module extraction,
  resources and performance. Long references have contents lists. Navigation
  regressions check guide discovery and local links; moved measurement claims
  retain their evidence checks.
- The supported local release command requires completed, reviewed evidence
  for the exact source and prebuilt distributions. Missing phases, interrupted
  baselines, changed failure identities and stale artifacts refuse verification.
  Validation-only artifacts remain explicitly nonpublishable.
- Completed corrected-source validation has immutable evidence and documentary
  regressions for actual platform coverage, resources, elapsed time and scoped
  exceptions; see [the report](docs/design/proposals/next-validation-final.md).

- Extraction discovery now includes match-case bodies and except-star
  handlers/finally. List-valued AST fields can unify differing expression
  values while retaining restrictions on bindings and control flow.
- Scope guards examine the moving block: unrelated nonlocal declarations
  and private names elsewhere in a method no longer hide a safe extraction.
  Names used only in local-variable annotations no longer become runtime
  helper arguments or prevent cross-module extraction.
- Release documentation has offline regression checks against retained 1.772
  evidence and current CI configuration. They protect platform coverage,
  test and corpus counts, typed fallbacks, measurement units and resource
  context. The Windows support implication and the concurrency attributed
  to the Sphinx-only timing are corrected.
- Class-private extractions no longer require approved base classes or
  class machinery. Hygienic private names protect against accidental
  overrides; namespace scans and lookup hooks observing the new helper fall
  under the documented reflection limitation. The same-class, receiver,
  `Protocol` and import-time checks remain. This admits
  valid extractions previously declined solely for a metaclass, class hook,
  subscripted project base or unlisted library base.

### Fixed

- Shared helpers carrying comments are checked against their adapted helper
  tree, so safely quoted cross-module annotations no longer cause a false
  rendering refusal. AST and tool-directive preservation checks remain intact.
- Generated calls and helpers are formatted at their destination indentation,
  so inserting them into methods does not exceed the configured line width.
- Reachability and import-type probes follow each checker's configured file
  scope before building probes. Excluded consumer tests no longer make a clean
  project check fail through imports outside that scope.
- Corpus log-formatting controls now apply only to Towel. Consumer tests can
  enable color themselves without a harness override changing their behavior.
- Corpus pytest commands retain the cache fixture and clear cached state before
  each test phase and retry. This avoids missing-fixture errors and prevents
  baseline cache values from hiding changes in the transformed program.
- Corpus setup considers a project's versioned typing requirements before
  defaulting to Towel's checker requirements. Existing project, lock-file and
  hook selections retain their precedence; alternative typing environments
  remain separate. Cached environments record and verify the selected context
  so a stale checker cannot silently survive a configuration change. Literal CI
  workflow pins and explicitly selected uv groups containing a checker are
  included among the declared contexts.
- Typed import probes distinguish a shadowing parameter from an imported module
  and query a companion submodule through its original binding. This avoids
  false refusals seen in Cachetools and Werkzeug. Unrelated local bindings no
  longer disable that evidence, and an alias replaced within one module import
  block is not queried for attributes read from its replacement afterward.
  Attribute assignments and deletions no longer ask for a previous value that
  the program never reads; augmented assignments and intermediate reads still
  receive type questions. An immutable read inventory is shared across imports.
  A write to an unrelated attribute no longer disables evidence for an imported
  submodule; writes overlapping its path and module rebinding remain restrictive.
- Reachability probes preserve the indentation of one-line `match` case and
  exception handlers, including cases with multiline patterns or guards.
  Inline `except` and `except*` bodies use their handler's enclosing indentation.
  Semicolon-separated statements receive separate probes so an early exit cannot
  make an unreachable sibling appear checked; probes also stay outside multiline
  strings.
- Typed runs recognize imported `Self`, including aliases
  and qualified spellings such as `typing.Self`. Pyright's `Unknown` answer
  outside a class no longer makes those valid imports appear untyped; the
  checker must identify the same import as `Self` in a class context.
- A known import inside an unchecked mypy function no longer prevents typed
  extraction elsewhere in its file. Towel distinguishes an unchecked expression
  from an unresolved module without changing the project's checker settings.
- Cross-module helpers exist before ordinary imports can reenter their host.
  Package initializers' later imports are no longer assumed complete, reused
  functions retain their definition order, and wildcard imports cannot
  overwrite generated helper bindings. Relative `__future__` imports retain
  ordinary runtime annotation semantics.
- The development lock now uses virtualenv 21.14.1. Fresh dependency auditing
  found four advisories against the previous 21.7.9 pin; the update also includes
  the maintainer's later activation-script fixes. Runtime dependencies remain
  unchanged.
- Generated compound annotations remain wholly quoted, including tuple returns
  assembled late in signature construction. Precise checker types no longer add
  attribute lookups, subscriptions or union operations while a module imports.
- Star-import resolution treats the imported target as a module. Cyclic
  reexports no longer invent ever-longer attribute paths in Protocol analysis.

### Performance

The October 5 comparison of the repaired runtime at `00b4f4f` averaged
43.43 seconds versus 38.80 seconds for published 1.772 on the complete typed,
formatted Packaging command: **11.9% slower**. Four fresh-process samples per
arm produced consistent results in two balanced blocks. The candidate applied
20 refactorings versus 18; these are full requested paths with different
transformations, not identical-work timings. No whole-corpus speedup is
established. See the [final comparison](docs/maintainers/PERFORMANCE_HISTORY.md#october-5-repaired-candidate-comparison).
The earlier improvements below belong to their development checkpoints and
are not final-release performance claims.

The October 6 audit repairs supersede that runtime. Three separate paired
complete CLI comparisons measured immutable ownership memoization, witnessed
fixed-Any retry pruning, and exact unchanged-context refusal retention. Each
produced byte-identical output; none established a complete-command speedup.
Those timings predate removal of the inner rendered-variant refusal memo and
do not measure that removal. See [the optimization measurements](docs/maintainers/PERFORMANCE_HISTORY.md#october-6-optimization-experiments).

- Cache pure ownership facts weakly by immutable AST identity, returning fresh
  mutable result sets to callers.
- Skip parameter-only annotation erasure only when a plugin-free checker
  diagnostic proves the unchanged helper's fixed-Any result still fails.
- Retain definitive completed type refusals only for the exact candidate,
  current whole-project revision and complete built-in checker/rendering
  context; retry unknown answers and invalidate after source changes.

- Keep sharing immutable analysis for warning-free source containing comments,
  raw strings and valid numeric literals. A bounded lexical cache distinguishes
  those cases from syntax that needs native parser diagnostics. Its source-byte
  budget retains many small modules across repeated project scans. Import
  discovery also avoids collecting scope bindings that its literal guards cannot use.
- Reuse definite subtype verdicts within one helper's annotation inference
  and immutable narrowing facts across overlapping source windows. Complete
  typed, formatted Packaging runs at runtime commit `000d751` on October 2
  averaged 36.24 seconds versus 41.59 seconds
  for published 1.772, about 13% faster, while applying one more refactoring.
  Generated Python is unchanged from the preceding candidate. See the
  [measurement conditions and samples](docs/maintainers/PERFORMANCE_HISTORY.md#october-2-complete-cli-comparison).

An earlier comparison at development commit `3af8c4b` against the actual
published 1.772 wheel found no meaningful Packaging whole-command speedup
(39.98 versus 39.77 seconds; the
candidate performed one more extraction). Sphinx's first Pyright reveal fell
from 931.07 to 8.63 seconds, about 108 times faster, with identical requests
and answers. This measures the reveal phase only; it establishes no full-run
or whole-corpus speedup. See the [measurements and limitations](docs/design/proposals/published-1772-comparison.md).

The typed timings below compare intermediate commits `35035a7` and `1b97196`;
later changes are outside these measurements.

- Typed signatures preserve argument/result correlations before validation
  and retain mypy's return-context treatment of `NotImplemented`. A known
  erased-None-predicate construction stays at its caller instead of falling
  back to an Any parameter. In a controlled packaging comparison, rejected
  signatures fell from eight to zero and mean elapsed time fell about 16%;
  the run intentionally applied 18 extractions instead of 19.
- Pyright reveal probes share one checker exchange per project. On a frozen
  Sphinx startup workload, 218 exchanges became one, with identical requests
  and reported types; initial reveal time fell from 980.7 to 8.65 seconds.
  This is a phase measurement, not a full-run timing. See the
  [comparison details](docs/design/proposals/next-release.md#typed-performance-comparisons).
- An earlier development snapshot indexed immutable module/class definitions
  once per module tree for instrumentation resolution. A packaging scan made
  558 identity queries instead of 36,741, retaining the exact same application
  index. The index was released with its AST and did not cache
  project-dependent decisions. That analyzer
  was removed under the October 2 contract; this measurement describes the
  earlier implementation only.
- Non-None assertions and guarded attribute initialization whose refinements
  are needed by remaining caller operations stay at the call site during block discovery.
  Filtering before maximal-block pairing keeps smaller valid extractions
  available and avoids signature checks for the recognized invalid shapes.
  Strict-mypy regressions cover both refusal and successful extraction inside
  a retained guard and assignment.
- Repeated method-placement questions share a method's receiver analysis.
  The receiver facts live only as long as their AST. On two analysis passes
  over packaging 26.3, receiver walks fell from 17,405 to 245. The follow-up
  above removes the repeated class-machinery analysis altogether.
- Function-scope `global` and `nonlocal` declarations are computed once per
  immutable function tree. Two analysis passes over the same packaging
  fixture needed 226 walks instead of 2,666 with this memo alone; all 23
  proposals rendered byte-identically and compiled. The combined policy
  change and memo also preserved those outputs. See the
  [measurement and regression checks](docs/design/proposals/performance-roadmap.md#method-placement-after-1772).
- Resolving a receiver annotation now shares the module's binding scan for
  that name. An eight-method `Self` fixture makes 336 queries but scans once,
  producing the same proposal. Cached statement tuples preserve order and
  are released with their module tree.

## [1.772] - 2026-09-26

Changes since 1.732.

A typed run over a large project did not finish. Sphinx, 243 modules with mypy
and Pyright both strict, ran 3 h 21 min without reaching a fixed point where
the same run without types takes 11 minutes. Nearly all of that was the mypy
worker getting slower with every request it served, and most of the rest was
asking the checkers questions whose answers were already known. On
September 21 it reached a fixed point in 46 minutes, applying 380 refactorings
across 105 files, after which Sphinx's own test suite reported exactly what it
reported before: 2385 passed, 34 skipped, and the same six failures that
checkout already had. The audit rounds that followed made Towel decline more.
The Sphinx-only rerun at `29454ab` took 5,660 s (about 94 minutes) and changed
55 files. It ran alone in a Docker Linux VM with 18 cores and 8 GB of memory,
using Python 3.12, `TOWEL_WORKERS=1`, `--cross-module`, and default typing
(mypy and Pyright both strict). These are measured conditions, not minimum
resource requirements or time guarantees. Its suite was again unchanged.

Every figure in this file was measured on an Apple M5 Max with 18 cores and
128 GiB. This entry's were taken on macOS 26.5.1 with Python 3.12.13, the
machine otherwise idle, except where a figure says otherwise: the release
full corpus ran in a Docker Linux VM on the same M5 Max given all 18 cores
and 8 GB of memory, running four projects at a time; the Sphinx-only rerun
ran alone. The Sphinx figures are Sphinx 9.1.1 at `e44a40e`, 243 modules with
mypy and Pyright both strict, checked by that project's own venv: **mypy
1.19.1 and pyright 1.1.407**. The mypy behaviour described below belongs to
that version; Towel's own checks run against a newer mypy and do not show it.

### Fixed
- Resolving which typing form a name denotes grew exponentially with the
  number of functions that alias a name to itself (`tok = tok.next_token`,
  `node = node.parent`), a common way to walk a linked structure. Twelve such
  functions cost 469 million calls and 371 s, and yapf's `--cross-module`
  fixed point took 2,083 s (macOS, one worker, `--no-types --no-format`, the
  run sharing the machine with one other). The resolution is now computed once
  per name and depth, and the same run takes 5 s with byte-identical output. The release
  corpus's yapf and sphinx runs had timed out on it.
- inline-snapshot tests that differ only in their literal were extracted
  into one helper, so `snapshot()` read a helper parameter at its call site
  and passing tests failed: 68 of rich-click's 151. inline-snapshot's
  readers (`snapshot`, `external`, `snapshot_arg`) are now recognized by
  binding and their calls stay where they stand. Other callees that read
  their caller's frame are reflection, a documented limitation.
- Region directives opened before a block and closed after it declined it
  only for pylint and coverage.py. Every tool's region directive now does,
  as that tool reads it (ruff, fmt, yapf, isort), and a block holding
  `fmt: off` or `fmt: skip` carries its protected layout into the helper as
  written.
- A file of the program that does not parse on the Python Towel runs on now
  refuses the run in every mode, before anything is written. It used to be
  skipped, so on 3.11 a 3.12 project's hand-applied decorator, or a test's
  patch of `len` in 3.12 syntax, went unseen. The refusal names each file,
  the newest Python the project declares, and an `--exclude` that clears
  it. `--exclude` takes a file name as well as a directory name; an excluded
  file that parses is still read as evidence, and one that does not parse
  is taken as no part of the program. Fixtures in syntax newer than a
  supported Python are stored as `.pynew`.
- mypy was taken to look at every file it was handed, so a file its own run
  never checks, one outside `files` or under `ignore_errors`, got annotations
  nothing verified, and typed runs declined whole projects under
  `ignore_errors`. Such a file is now treated as one no checker covers. Each
  mypy configuration group is checked in its own cache over the whole
  candidate; candidate checks honour `--exclude` and the project's mypy
  `exclude` as the baseline does; and a project package named `env` is no
  longer taken for an environment. A check that fails for the project as it
  stands now stops the run at once, naming the cause: sqlmodel ran 15
  minutes and exited 1 with every proposal "not judged".
- A project decorator that is a plain wrapper was trusted although another
  module rebinds it, as `app.checks.checked = typeguard.typechecked` before
  the decorated module imports it, and code moved out of the instrumented
  function. A decorator is now known only when nothing in the program may
  rebind it, at every module its name passes through. A stacked decoration
  by hand, `f = typechecked(register(f))`, is judged for every call along
  the chain.
- A star import made every decorator of its module unknown; it now makes
  unknown only the names it may bind, read as it may run (a literal
  `__all__` with the module's public names, since an import cycle can run
  the star import first).
- A lambda, comprehension or nested function whose parameter is spelled
  like a name that becomes a helper parameter read the helper's parameter
  instead of its own, and silently computed the wrong result:
  `max(orders, key=lambda order: order["total"])` beside a parameter
  `order`. A name in an f-string's format spec (`f"{v:>{width}}"`), and the
  attribute and subscript loads in a `for`, `with` or comprehension target
  (`for box.v in items`), kept the template's spelling and raised NameError.
  Substitution now follows Python's scopes, and the instantiation check,
  which passed all three because it compared names by spelling, compares by
  binding.
- A call is declined where its thunk would read a closure variable that an
  inlined comprehension in the same function rebinds; Python 3.12 and later
  raise NameError there.
- A block holding its function's only binding of a name that the function
  reads elsewhere is declined (`moves_only_binding`), unless the call binds
  the name again. Moving it made the name stop being local, so the other
  reads found a module name or builtin where the original raised
  UnboundLocalError. A helper now declares `global` or `nonlocal` every name
  its blocks bind by any construct, and sites whose functions declare a name
  differently share no helper (`scope_declarations_differ`).
- A new import was written above a `#!` line or an encoding declaration, so
  a script lost its shebang or a Latin-1 module was read as UTF-8, and it
  could land ahead of a borrower's statement that runs at import. Imports
  now go below the shebang, the encoding line, a file-wide `# type: ignore`
  and the leading comments, and after the borrower's leading statements that
  run code. A write that would change how Python decodes a file is refused.
- `--cross-module` hosted a helper in a module some platform cannot import,
  such as one that imports `msvcrt`, or in one the program imports only
  under a condition. It now requires what CPython's documentation marks as
  platform-only, what a supported Python removed, and what a marker limits,
  and hosts in a conditionally imported module only for a borrower that
  already loads it.
- Build selections are read for every setting of each listed backend, in
  each distribution's own configuration: Poetry `packages` and `include`,
  PDM `includes`, `source-includes` and `package-dir`, hatch `only-packages`
  and its default, setuptools `py-modules`, uv `module-name` and
  `module-root`, flit's module and scikit-build-core `wheel.packages`. A
  helper was hosted in a module the wheel left out.
- `--cross-module` no longer makes a module of one distribution import a
  helper from another (`other_distribution`), which failed when the borrower
  was installed against the other's released version.
- A typed run checked a change to a member with its own pyright
  configuration only from that member's root, so a consumer in the outer
  project was judged against the original text, and a helper that broke it
  was accepted. A change is now checked from every configured root that
  encloses it, and each copy shows the whole change.
- pyright's configured `venvPath`/`venv` was dropped from Towel's copy, so
  the check silently used Towel's own interpreter: a helper typed `-> int`
  was accepted where the project's library returns `str`. pyright now
  resolves imports in the configured environment, and an environment it
  cannot use refuses the typed run. Search paths that lead into an
  environment name the original.
- A pyright-typed run was refused whenever any data file was not UTF-8 or a
  directory was linked from outside. Only the files pyright reads as
  configuration are now held to UTF-8, and links are reproduced as links, so
  an import through an alias inside the project sees the candidate.
- pyright's messages could carry the private copy's paths, so a
  pre-existing import cycle declined every change. The command line's
  errors without a range are accepted. A forked child can no longer disable
  a `PyrightOracle` or delete its copy. A target outside pyright's `include`
  no longer waits 60 s for the language server.
- Under `--cross-module`, a directory named like a library, such as
  `third_party/click/` holding `utils.py`, was taken for the library when
  Towel's interpreter lacked it, and Towel wrote `from click.utils import`.
  A directory lacking a module that an import from outside it names is now
  in doubt, unless the project's metadata gives the project that name.
  Requirements declared in `[tool.uv]` and `[tool.pdm]` dev dependencies,
  hatch environments, a Pipfile and `*-requirements.txt` files are read
  too.
- A file that a symbolic or hard link gives a second module name is now in
  doubt, and the report names the link. Before, its import-time code could
  run twice.
- An import that attests nothing, because it is guarded, type-only, or in a
  file that changes `sys.path`, no longer locates a name or puts one in
  doubt; graphene's `setup.py` refused every `--cross-module` run. An
  import of a module the tree lacks no longer makes a stray
  `src/__init__.py` a used package, and a type-only one no longer leaves its
  file unchanged.
- A formatter that changed or failed on the code it was given ended a
  directory run with exit 1 and nothing written: Black normalizing a
  docstring, Black unable to parse a snippet, ruff exiting nonzero or timing
  out. The proposal is now declined as "the formatter changed its code or
  failed", and the run goes on.
- A differing value holding a slice outside its own subscript, such as
  numbagg's `data[0, :50]`, became the argument `lambda: (0, :50)`, which is
  not Python. Such a value is no longer made a parameter.
- An out-of-place run copied a pending journal into its stage and refused
  its own write there; a journal inside the target was published into the
  output. Journals are left out of both, and the run warns, naming the
  project's journal and `towel recover`.
- A refusal over a pending journal named `towel recover` even where recovery
  would then fail. The remedy now runs recovery's own checks and names what
  works.
- One hard-linked file failed a whole in-place run at publication, losing
  every other file's refactoring. Proposals that would write it are now
  declined up front, and the rest is written.
- `--no-interactive` still asked "Analyze anyway?" for an input without a
  `.py` suffix. A crash inside mypy or a plugin was reported only as
  "SystemExit: 2"; it now names the exception and mypy's last output.
- Under forked evaluation the rejection trace counted some pairs twice, and
  which pairs were duplicates depended on the split between workers. The
  trace is now the serial run's, line for line.
- The sdist left out 33 test fixture configuration files.
- Code moved out of functions whose decorators rewrite or compile their
  bodies. typeguard's `@typechecked` recompiles a function from its source
  with checks added, and numba's `@njit` compiles it. The moved code went
  unchecked or stopped compiling, and typeguard's own
  `test_unpacking_assign_star_no_annotation_fail[typechecked]` failed after
  a root run.

  Code now moves out of a function, or a helper into one, only when
  everything that can reach that code is known to leave bodies alone:
  - decorators on the function and on every enclosing function and class;
  - decorators applied by hand (`fast = numba.njit(kernel)`,
    `f = typechecked(f)`, `njit(cache=True)(kernel)`);
  - the machinery of every enclosing class: its metaclass,
    `__init_subclass__` and `__getattribute__`.

  "Known" means one of two things. The decorator or base is on a verified
  list, each entry recording the source it was read in: the standard
  library's decorators, pytest's and click's, `rich.repr.auto`, and about
  forty standard-library bases such as `unittest.TestCase`,
  `asyncio.Protocol` and `logging.Handler`, which the suite re-checks by
  introspection on every interpreter. Or it is a project decorator shown to
  return, register or plainly wrap the function.

  Anything else declines the pair as `decorator_may_transform_body[...]` or
  `class_machinery_may_transform_methods[...]`, naming the culprit. Across
  ten projects, 672 of 721 refactorings remain.
- With `--cross-module`, a block holding an `assert` is shared only between
  modules pytest rewrites alike, following pytest's own rules and the
  project's pytest configuration. Otherwise a failing assert would lose the
  explanation pytest adds to its message.
- A `TestCase` subclass can now take a class-private method helper, which
  neither unittest nor pytest collects as a test.
- An in-place `dry` refused whenever any `.towel-transaction-*` path
  existed under its target. That included an empty directory, one inside
  `.git`, and a journal naming only untouched files, and for the empty
  directory the suggested `towel recover` failed too.

  A run now stops only for a pending journal that may name a file it would
  change: one whose manifest names such a file, or which has no readable
  manifest. The refusal names the `towel recover` command, or says why
  recovery would not read the journal and what to do instead. `preview`
  and `rename-helpers` warn by the same rule.
- `towel recover` accepts a journal named through a symbolic link, such as
  one under macOS's `/tmp`, and each refusal says why.
- A file's project root, coverage exclusions, builtin evidence and
  declared dependencies were looked up at every call site: 12,205 times
  for one input on a benchmark of 50 functions. They are now looked up
  once per input for the run, and so are a function's own locals, keyed by
  block site. CPU time against 1.732 went from 1.71 to 1.27 times on that
  benchmark, and from 1.37 to 1.08 times on rich.
- A project's own package named `env` or `venv` is refactored. An
  environment is now recognised by `pyvenv.cfg` or `conda-meta`, whatever
  it is called.
- The rejection trace names each block's file:
  `REJECT[reason]: path::function@(start, end) <-> ...`. A pair the
  extractor cannot render is traced as `unsupported_extraction`, and one
  found while clustering no longer ends the analysis.
  `return_versus_variables` replaces the mislabelled
  `incomplete_return_coverage_block2`.
- The tests and scripts shipped in the sdist carry the Apache licence
  header, and `scripts/add_copyright_headers.py --check` enforces it.
- A typed run on a project reached through a symbolic link now verifies its
  changes. On macOS that includes every temporary directory, since `/var`
  is `/private/var`. mypy prints each file by its resolved path, and Towel
  had matched its answers against the path it was asked about. So every
  probe went unanswered, with three consequences:
  - every proposal was declined as code the checker does not look at;
  - every subtype question read yes;
  - the check for names typed as `Any` saw no answers, so a missing module
    could go unnoticed.

  File identities now compare one resolved path throughout. The test suite
  fails any typed test whose checker declined everything as unlooked and
  verified nothing, unless that decline is what the test is about.
- A parallel run could hang for ever. Pair-evaluation workers were forked
  while other threads ran:
  - tqdm's monitor, in every run with the default progress bars;
  - the progress heartbeat, from a directory run's second pass;
  - each warm pyright session's reader.

  A forked child keeps every lock as it stood. So a worker forked while one
  of those threads was writing to stderr waited on stderr's lock when it
  flushed at exit, and the run waited on the worker. Towel now ends its
  threads for the moment of the fork and starts them again after, so
  workers fork from a process with one thread. A thread Towel does not run,
  or one that does not end within 2 s, keeps evaluation in the process, and
  the run says so once, naming it. Python 3.12 and 3.13 no longer warn that
  a multi-threaded process is forking.
- A block that rebinds a name bound before it is now declined, whatever
  construct rebinds it: a `for` or `with` target, a `match` capture, a
  nested `def` or `class`, an import, or a walrus. So
  `i = -1; for i in xs: ...; i * 2` keeps its `-1` when `xs` is empty. It
  had raised `UnboundLocalError` in the helper.
- `count += 1` and `del count` after a block now count as reads of `count`.
  The helper returns it, or the block is declined, instead of the later
  statement raising `UnboundLocalError`.
- A block that reads a local before binding it, such as
  `scale = scale(n)`, is declined where the call site may not have the name
  bound. The call had succeeded there, using the module's `scale`.
- Blocks equal up to their binders' names now share a helper only where no
  read can find a renamed binder unbound. So an `UnboundLocalError` still
  names each site's own variable.
- Definite assignment now unbinds a deleted name for everything the
  deletion may precede: the next loop iteration, a handler or `finally`, a
  `with`, `case` or `else` body, and an `except*` clause. Such a name had
  been passed eagerly, and raised before an effect the original ran first.
- A block that started at the second statement of a `;` line, or ended at
  the first, was spliced by whole lines, which deleted the other statement.
  `a = n + 1; b = a * 2`, with the block at `b`, lost `a = n + 1`, and a
  trailing `; log.append(...)` was lost the same way. The call now replaces
  exactly the block's text. It keeps the rest of the first and last lines,
  including a one-line compound body's header and a backslash continuation.
- A thunk was passed eagerly although the helper evaluated something first
  that could run code or raise, so its effect moved ahead of that
  something. The cases were:
  - a lambda's default arguments;
  - a set or dict display hashing its keys;
  - `*` and `**` unpacking;
  - a read of a global that raises `NameError`;
  - dead code after `return` or `raise`.

  A thunk now goes eagerly only after steps on an allowlist of forms, in
  CPython's evaluation order, that can neither run code nor raise.
- A pair is declined as `directive_on_shared_line` when its block shares a
  physical line with code that stays at the call site, and that line
  carries a tool directive or is excluded from coverage. The directive
  governs the whole line, and splicing in the call would part it from some
  of that code.
- The import sorter could reorder a file's own imports, and so the order
  their modules run in. With ruff excluding `pkg/app.py`, Towel rewrote
  `from pkg import zeta` / `from pkg import alpha` as
  `from pkg import alpha, zeta`, and a plugin registry's order flipped.
  httpcore's byte-compared `_sync` twins were re-sorted the same way.

  Sorting now respects each tool's own file selection, judged for the
  project's file rather than the run's staged copy:
  - ruff: `exclude`, `extend-exclude`, `lint.exclude` and
    `per-file-ignores`;
  - isort: `skip`, `extend_skip`, `skip_glob`, `extend_skip_glob` and
    `skip_gitignore`, skipped directories included.

  A file is sorted only if its original imports are already in the
  sorter's order, and a result is kept only if the file's own imports keep
  their order. So only the imports Towel added can move, and a file left
  unsorted is reported once. `ruff format` and Black respect their
  exclusions too.
- `# ty: ignore[...]` and `# pyrefly: ignore` were read as plain comments.
  Towel moved the code they silenced into call-site lambdas and left the
  ignores behind. On griffe, its own `ty check` went from 2 to 23
  diagnostics. These are now directives, as are:
  - `# zuban: ignore` and `# nosemgrep`;
  - Fixit's `# lint-ignore` and `# lint-fixme`;
  - ruff's `file-ignore`, `disable` and `enable`;
  - pyrefly's `ignore-errors`.

  An ignore on a line of its own governs the next line of code, as those
  tools read it.
- With `--cross-module`, Towel took a project directory named like a
  library it requires for that library, when its own interpreter lacked
  the library. For example, `click/` sharing one module with click, while
  the project depends on `click>=8`. The import it wrote then failed once
  the package was installed. A requirement declared in any of these now
  puts the name in doubt: pyproject.toml, setup.cfg, a uv, Poetry, PDM or
  Pipenv lockfile, or requirements*.txt.
- With `--cross-module`, a library installed in an environment inside the
  project root, such as the project's own `.venv`, was taken for the
  project's own code. It now counts as installed outside the project.
- With `--cross-module`, Towel could host a helper in a module the build
  leaves out of the wheel, so the installed package failed to import. It
  now reads the declared exclusions of hatch, setuptools, MANIFEST.in,
  Poetry, PDM, uv, flit and scikit-build-core, and every `.gitignore`. It
  uses them only to put a host in doubt, never to name a module. An import
  inside a function no longer shows that a directory ships.
- With `--cross-module`, a top-level module inside a package, imported by
  its bare name from beside it, went unrefused. The borrower was given a
  relative import that fails where the original works. It now refuses.
  `from . import x` and `from pkg import x` of a missing submodule are now
  reported, and their file is left unchanged.
- Each import problem's remedy now fits its kind:
  - `--exclude` for a stray copy in the tree;
  - an environment where the name is this tree, or one without it, for an
    installed copy;
  - a rename, `--exclude` or a dropped requirement, for a required
    distribution.
- Typed mode now reads per-module `follow_imports` as mypy does. An error
  in a module its own section follows was dropped, and a helper the
  project's mypy rejects was let through.
- A typed run over part of a project (`towel dry tests tests`) found the
  project's own packages in a stale installed copy, and wrote annotations
  for the installed API. It now finds them in the tree.
- Probes now name modules as mypy does under `explicit_package_bases`,
  `mypy_path` and namespace packages. A probe build that fails is now a
  checker failure. It had been read as unreachable code, which ended PEP
  420 projects at a false fixed point with exit status 0.
- A changed file outside the configured `files` is named as its importer
  names it, so mypy no longer refuses the build with "found twice".
- A mypy configuration that mypy only warns about no longer refuses the
  typed run, and the warning is passed on. Examples are an unknown option,
  a global option in an override, or a dropped Python version.
- A typed run accounted for errors on the lines a change wrote by message
  alone. Merging two copies of a block then freed the second copy's errors
  to hide a new error with the same message. A helper typed `int | str`,
  whose `p + p` repeated two pre-existing messages, was accepted, and the
  project's mypy rejected it.

  Each error is now accounted for by an error of the original that stood
  where it stands:
  - in the helper, the same message at the same statement of one copy of
    the block, each error once;
  - at a call site, its own copy's.
- A file whose imports the checker cannot resolve is now left alone even
  when the configuration silences that report. Examples are
  `ignore_missing_imports` and pyright's `reportMissingImports = "none"`.
  Every checker is asked what each import binds. A subtype question about
  a type the checker sees as `Any` answers unknown, so it no longer folds a
  union.
- A file that cannot be decoded is left out of a typed run and left
  unchanged, as without types, instead of refusing the run.
- Files that pyright's configuration excludes or ignores are known before
  the run, and pyright is not asked about them. That removes a minute-long
  stall. Another checker that checks them settles them, rather than their
  being declined as unreachable. Where no checker covers a file, its helper
  takes only the annotations its sites declare.
- A class the checker names by its whole path, which the helper's module
  does not import, is now imported under `TYPE_CHECKING` and named
  directly, as documented. It had been written `Any`.
- A verdict that nothing rebinds a name a block reads was memoized under the
  structure of the block and its function. It then answered for identical
  code whose enclosing function rebinds that name with `nonlocal`, in the
  same module or in another. The name was passed to the helper as an
  argument, and so read before the rebinding.

  The same key let a top-level copy of a block lend its bindings and escape
  verdict to an identical copy inside a loop. That copy was then extracted
  without returning the variable the loop reads next.

  Block guards and per-block analyses are now memoized per block site: the
  module's source, and the positions of the function and the block. On
  rich, one core, analysis takes about 6% longer, and the output is
  unchanged. A test runs the analysis with every memo disabled and requires
  the same verdicts, so a cache key that leaves out a dependency fails the
  suite.
- A block that spells a class-private name only as a parameter, or in an
  import's module or member, was moved out of its class. There the name is
  not mangled:
  - `(lambda __p=0: 7)(__p=y)` raised `TypeError` in a method and returned 7
    in a module-level helper;
  - `import __tool` inside `class A` imports `_A__tool`, but `__tool` in a
    helper.

  Every position CPython mangles now counts. This is checked against the
  interpreter's own symbol tables for all 37 identifier positions in its
  grammar. A call's keywords are compared with the parameters as the class
  stores them, so the same call is declined even when the helper stays in
  the class, where its `TypeError` would name the helper.
- A typing name that a helper's annotation needed was imported publicly
  (`from typing import Callable`). That replaced a same-named binding in
  every module that star-imports the host. It also replaced one in the host
  itself, where a star import, a `try` or an assignment had bound the name.
  `case Callable():` then raised `TypeError`, and a package's own `Any`
  became `typing.Any`. On click, rich and packaging, 13 modules gained a
  public name.

  Typing names are now reached through a private `import typing as
  _typing`, or through the module's own sole `import typing [as t]`.
- The `from typing import TYPE_CHECKING` written for a new guard rebound a
  module's own `TYPE_CHECKING`, for example
  `from pkg.flags import DEBUG as TYPE_CHECKING`, and turned its flag from
  True to False. A new guard now reads `if _typing.TYPE_CHECKING:`, which
  mypy and pyright both recognise, unless the module's sole binding of that
  name is typing's own.
- A class imported for the checker is bound under a private alias
  (`from pkg.models import Item as _Item`, spelled `"_Item"`), since
  checkers carry that import into every star-importer.
- A new guard carries `# pragma: no cover` only where the project's
  coverage exclusions would not otherwise match it, so coverage is
  unchanged.
- A typing import was skipped when the same line appeared anywhere in the
  file, even inside a function, and the helper's annotation then raised
  `NameError` at import.
- On Python 3.11 and 3.12, Towel compared the syntax trees it builds with
  parsed ones by `ast.dump`. Before 3.13, `ast.dump` spells a field the
  constructor was not given differently from one set empty. On 3.12 the
  helper's `FunctionDef` has no `type_params`, so nearly every helper was
  declined as "could not be rendered". Other comparisons could also miss:
  - the subtype relation that needs no checker;
  - union normalisation;
  - the instantiation check;
  - structural keys and proposal identities.

  Each miss cost a refactoring or precision, never soundness. Every such
  comparison now uses one spelling on every supported Python, the one
  3.13's `ast.dump` writes. On 3.12 this recovers 5 typed refactorings in
  the corpus: packaging 2, mistune 2 and nox 1.
- The test suite passes on Python 3.11, 3.12 and 3.13. Fixtures in PEP 695
  syntax, and tests of `typing.override`, are skipped where the running
  Python lacks them.
- The fallback annotations of a typed run are built from the checker's
  answer. Under strict mypy, the rung that made every annotation `Any` had
  verified 4 times in 46, and 32 of its refusals were "Returning Any". Now
  `Any` goes only where the errors point:
  - a parameter read on a failing line;
  - `Callable[[...], Any]` for a thunk whose result is at fault;
  - the parameter an "Argument N" error names.

  A return is loosened least, to `<declared> | Any`, which is also how a
  helper returning `NotImplemented` is typed. Under mypy's
  `warn_return_any`, the every-`Any` rung is not tried. The unannotated
  helper is not tried under `disallow_untyped_defs`, or in a module whose
  every function is annotated. Such a proposal is declined saying so;
  before, idna's output failed its `mypy --strict` CI with 4 errors.
- An extraction that no helper signature can type is declined early, under
  a named reason in the run's summary:
  - it narrows what its caller reads after the call;
  - it narrows what a call-site lambda reads;
  - it declares its class's attributes;
  - it completes its caller's partial type.

  Two of these are decided from the proposal alone, without asking the
  checker.
- A declined proposal is replayed at a rehearing, rather than checked
  again, only while nothing it could depend on has changed: its rendered
  files, the files its errors lie in and what they import, and the
  baseline's record of known errors. On packaging, checks that exactly
  repeated an earlier one went from 16 to 0.
- A number of annotation fixes:
  - outside a class, a `Self` the sites revealed becomes a type variable
    bound to their classes;
  - no annotation is written as the string `"None"`, which mypy 2 rejects
    under `native_parser`;
  - a site revealed as `Any` no longer erases another site's type in a
    join;
  - a copied declaration gives way to the narrower type the block saw;
  - a method helper is placed where the attributes it assigns keep their
    declarations;
  - every rung writes only the type-only imports its own annotations use.
- A class name shortened inside a subscripted annotation (`dict[Item, int]`)
  was left unquoted while `Item` was imported only under `TYPE_CHECKING`.
  mypy accepted it, but the module raised `NameError` on import.
- Coverage exclusions set in a project's configuration now count the way a
  `# pragma: no cover` comment does. Examples are `if __name__ ==
  .__main__.:`, `raise NotImplementedError` and `@overload` in
  `exclude_lines` or `exclude_also`. Before, only the comment counted, so
  such an entry could move excluded code into a helper that coverage
  measures. Towel reads the configuration as coverage.py 7.16 does: from
  `COVERAGE_RCFILE`, `.coveragerc`, `.coveragerc.toml`, `setup.cfg` or
  `tox.ini` `[coverage:report]`, or `pyproject.toml`
  `[tool.coverage.report]`. Its three default patterns count as well. Where
  `exclude_lines` leaves the pragma out, a `# pragma: no cover` comment
  excludes nothing, so it no longer declines a pair.
- A type-only import now joins the module's existing `TYPE_CHECKING` guard,
  recognised by binding as the import graph recognises it. Towel had found
  the guard by its exact text, and indented the new import four spaces:
  - packaging's `if TYPE_CHECKING:  # pragma: no cover` got a second guard;
  - a guard body indented two spaces or with a tab raised `IndentationError`;
  - in a module that rebinds `TYPE_CHECKING = True`, the import was joined
    to a block that runs.

  The import now takes the indentation of the guard's own body.
- A `--cross-module` run refuses only for a problem that leaves a name of the
  code being refactored in doubt. Such problems are:
  - an ambiguous name, such as a stale `build/lib` copy of the package, which
    `--exclude build` still clears;
  - a file reachable under two names;
  - a top-level name found inside a package;
  - a relative import that climbs out of its package.

  An import of a module the tree lacks refuses nothing, whether the run is
  from the root, on a package or on a sub-package. Such imports had stopped
  every run on sphinx, astroid and prompt-toolkit, and on seven packages
  whose modules import the `_version.py` their build generates, which a
  fresh clone lacks. With the refusal set aside, the package's name was
  flagged, so every helper its modules could share was declined: 3,858 of
  the 3,860 cross-module pairs on sphinx.

  Over 140 corpus projects, runs on the package refused 14 before and 4
  after. Runs from the root, measured only after the first of these changes,
  refused 24 and now refuse 18. Every remaining refusal is for a name in
  doubt, such as the four module names sphinx's `tests/roots` each defines
  more than once.
- In a `--cross-module` run, a file making such an import is left exactly as
  it was. It hosts no helper, borrows none, and none of its own duplicates
  are extracted. The run names each such file, with a remedy that fits:
  test data or an example can be left out with `--exclude`, and a package's
  generated module appears once the project is installed. When the file is
  a package's `__init__.py`, that package's modules still share helpers
  among themselves, and the run says in one line that they host none for
  modules outside the package.
- A run on a sub-package now refuses, instead of going on with every helper
  declined, when a relative import elsewhere in the package climbs out of
  it.
- An import below a module file names the module it lacks: `util.gone`, not
  `util`, when `util.py` exists. A module file that registers submodules at
  run time, as `six.py` registers `six.moves`, is not reported as missing
  them, wherever it sits.
- A typed run no longer changes code that the type checker does not look
  at. That is code the checker takes to be unreachable on the platform and
  Python version it checks for, and there it reports nothing. On darwin,
  mypy skips a module guarded by `assert sys.platform == "win32"`, so
  Towel's check of changes there was vacuous. trio's CI, which checks linux,
  darwin and win32, found 14 errors in output Towel had accepted.

  Every configured checker is now asked, by a `reveal_type` probe, whether
  it looks at the lines a change writes. A change it does not look at is
  declined as not verifiable. The regions are named before the run. trio's
  CI now passes on all three platforms.
- An import under `if TYPE_CHECKING:` never runs, and the cycle guard no
  longer follows it. Modules that name each other's classes only for the
  checker can now share a helper. A type-only import that Towel writes no
  longer refuses later pairs between the same two modules; on mistune it
  had cost two typed refactorings.

  The guard is recognised by resolving the name: typing's or
  typing_extensions' `TYPE_CHECKING`, however imported or aliased, or the
  module's own `TYPE_CHECKING = False`. Its `else` branch still counts as
  an import that runs, as do `if not TYPE_CHECKING:` and a shadowed or
  unresolvable name. A module's requirements now include the imports in the
  guard's `else`, which had been dropped.
- A type variable over classes from two modules now imports the one its host
  lacks, under `TYPE_CHECKING`, spelled as the program's own imports spell
  it. packaging's validation and required-key errors, and mistune's
  renderer `__call__`, are now typed without `Any`.
- Comments inside a moved block were lost with it, because the helper was
  rendered from its syntax tree. That included tool directives, such as
  asyncstdlib's and mashumaro's `# type: ignore`, as well as
  `# pyright: ignore`, `# noqa` and `# pragma: no cover`, and every
  explanatory comment. A lost directive changes what a checker, linter or
  coverage tool reports.

  The helper now carries each comment beside the code it was written for,
  in order. It also keeps the grouping parentheses and trailing commas that
  held a list split across lines, so Black and ruff reproduce the source
  layout. Where a formatter would move a directive off its code's line,
  that helper is written unformatted. Comments above or below a moved block
  stay with its call, and `preview` shows the helper's comments.
- A typed run no longer refuses a project whose type check already reports
  errors. It reports them first, and rejects a change only for an error they
  do not account for:
  - In a file no change touched, an error must match one at the same line.
  - In a file a change touched, the two texts are aligned by a line diff. An
    error on a line the change left alone must match the original's error
    on that line. An error on a line the change wrote must match the
    original's error where that code stood, as described above.
  - A message that names a line fails closed.
  - Each written change's check becomes the reference for the next.
  - The cold confirmation compares the same way.

  In a study of 20 corpus projects in their own environments, the old rule
  let 5 through. 19 are now refactored with types, for 125 refactorings, 77
  of them in the 14 newly admitted projects.
- With mypy and pyright both configured, the combined check stopped at the
  first checker that reported anything. Against pre-existing mypy errors,
  pyright was then never asked about any candidate. Every checker is now
  asked until one reports a new error.
- A file where the original check leaves a name the checker cannot type is
  not changed. Such names come from an unresolved or untyped import, a
  missing stub, an untyped decorator or an `Any` base class. A change there
  would be checked against `Any`, and could not fail. The run names these
  files up front and counts their proposals as not verifiable.
- The cold confirmation checks the original cold before it treats as new an
  error that only it reports. On trio, pyright's language server and command
  line disagreed about files no change touched, so every typed run failed at
  the end.
- Only a checker that cannot run still refuses a typed run. The corpus
  harness reruns a project without types only in that case, and records
  every other project's pre-existing errors.
- Typed runs read every type spelling that mypy 1.x, mypy 2.x and pyright
  print. A regular expression took the last `) -> ` as the end of a
  parameter list, so `lambda: parse_extras` in packaging's `_parser` was
  annotated as the function the lambda returns. Now read correctly:
  - a function returning `None` (`def (builtins.int)`), a function
    returning a function, and a generic function;
  - a named tuple or typed dict, and its constructor;
  - `Union` and `Optional` beside `|`, and a literal whose text holds `<`.

  Only a literal type the checker inferred is widened, and a declared one is
  kept. `Union`, `Optional` and `Literal` are imported where they are
  written.
- The type-variable rung recognises the program's own classes. It had
  identified a class by where its import points or where it is defined,
  which never matches the checker's `packaging.version.Version`. So the
  row, and every type variable in it, was lost: rows formed in 13 of 81
  attempts across packaging, rich, mistune and nox.

  A class is now named by the absolute name the import model gives its
  module. Where the program's imports name no module, the rung uses mypy's
  `__init__` chain instead. Rows now form in 58 of 66 attempts. Along with
  that:
  - a type only a call site can name may stand inside a type variable;
  - `Any` nested in a type is kept;
  - the signature brings its typing imports;
  - a parameter the body never reads is `object`;
  - union members line up by structure;
  - a class passed directly or through a thunk (`lambda: Row`) is
    `type[Row]`, and a returned variable bound to a parameter takes that
    argument's type.
- Sites in different modules that agree on every type get their common
  signature, naming the host's classes. Before, the ordinary signature wrote
  only builtins and fell back to `Any`, and mistune's block quote and spoiler
  helpers were declined.

  Together with the ladder and baseline changes above, typed refactorings
  rise as follows, measured on Python 3.12.13 with `--cross-module` from
  `eaa3882` to `336c890`:

  | Project | Typed refactorings | Project checks per run |
  |---|---|---|
  | packaging | 10 to 20 | 68 to 36 |
  | rich | 18 to 22 | 45 to 30 |
  | mistune | 15 to 19 | 31 to 19 |
  | nox | 5 to 5 | 9 to 7 |
  | idna | 3 to 1 | 5 to 5 |

  idna's output now passes its CI's `mypy --strict idna`. Every output
  passes its project's own mypy and test suite exactly as the unchanged
  project does, and every module imports as it did.
- Pyright's language server checks a project as `pyright` itself does. Towel
  sent it a `python.analysis` section without `autoSearchPaths`, which the
  server then leaves off and the command line always sets, so a src
  layout's package was analysed as `src.<pkg>` and consumers outside `src`
  imported the installed copy, which for an editable install is the user's
  own tree. A candidate that removed `edit` from click's exports broke six
  lines of its typing tests and was reported clean, and trio reported 1989
  errors where its own pyright reports 1870. The server's settings are now
  stated in full and match the command line's in every configuration
  tested; on click, trio, jinja2, markupsafe, attrs and structlog the two
  report identical errors. A consumer that imports its package through an
  editable install is judged against the candidate wherever the package
  lives (`python/`, `lib/`, `packages/<name>/src`, or configured
  `extraPaths`), and pyright's command line is told the project it checks,
  so its answers no longer depend on where the temporary directory lives.
- `s = super; s()` shared by sibling classes was moved into a module
  function, where it raised `RuntimeError: super(): __class__ cell not
  found`; `super()` reached through another name now stays where it is.
- A frame handle taken earlier in the loop body or branch that holds a
  duplicated block (`frame = sys._getframe()`, read later as
  `frame.f_locals`) no longer lets the block move; the check had stopped
  walking at the block and never saw the handle.
- A directory run ends when a proposal renders exactly the bytes its files
  already hold. The directory driver had counted such a proposal as applied,
  so the next analysis found it again and, with no iteration bound, the loop
  never stopped; the single-file driver has always had this guard. The
  proposal is now declined and remembered until the project changes.
- Type probes at adjacent extraction sites retain their lexical scope even when
  they share a source line. Conflicting mypy specialization notes for one probe
  are treated as ambiguous evidence instead of silently retaining the last type.
- An extraction no longer gives a method a receiver it never needed. A method
  reached through its class is an ordinary call with nothing bound, so
  `Formatter.as_dollars(None, 1.5)` runs for as long as the body reads no
  attribute of `self`, and routing the block it shares through
  `self._extracted_func_0(...)` made that an `AttributeError` while every
  genuine instance kept its answer and no checker said a word. Such a helper,
  and one shared by static methods or by classmethods that never read `cls`,
  is now a module-level function. An intermediate candidate made it a
  `staticmethod` reached as `ClassName._extracted_func_0`, and the class's
  name does not always reach the class: a parameter of that name, `del`,
  `global` rebinding, a mangled `class __C`, a decorator returning something
  else, or a call while the class body still runs each broke it. `__class__`
  would reach it, but mypy does not accept it. Over packaging, click and rich
  nothing is declined; click goes from 11 helpers to 10, one module function
  serving a third class.
- An import Towel writes names a module the installed project has, because
  its name is taken from the program's own imports instead of computed from
  packaging metadata. Checked against built wheels, the old layout readers
  named 102 files of seven corpus projects wrongly (a `setup.cfg` or
  `setup.py` src layout, never read, became `src.foo.a`), 937 more when a
  project directory shares its package's name (`foo.src.foo.a`), and
  waitress' `src/waitress/task.py` as `src.waitress.task`. Without a project
  mypy configuration the checker named modules from the same root, so it
  accepted those imports, and the adopted output failed with
  `ModuleNotFoundError`. Within a package Towel writes the spelling the
  importing module already uses for its neighbours, or a relative import.
  Across top-level packages it writes an import only where the importing
  package already imports the other one, spelled as it spells it. It enters
  a directory only where its own side already imports from it, so a library
  never borrows from a test package its wheel leaves out. A relative import
  never climbs above the importer's top package. What an import runs, for the
  cycle guard and the import-time checks, is read the same way; the old
  graph had matched filenames case-insensitively (`pygments/Lexer.py`) and
  let eight pygments lexers import others at load time. An import into an
  excluded directory, such as pip's `_vendor`, is treated as unknown rather
  than empty. `rename-helpers` names modules the same way, so it works on src
  layouts. The packaging readers are gone; `--prefer-absolute-imports`,
  `--pep420` and their engine keywords are accepted as deprecated no-ops, and
  `ProjectLayout` is removed. The new reject reason `unproven_import`
  replaces `unknown_layout`.
- `towel dry TARGET OUT` refactors TARGET inside a private copy of its whole
  project and writes only TARGET to OUT, when the run succeeds. It refactored a
  copy of TARGET alone, so everything read during the run saw a directory with
  no packaging metadata and no rest-of-project: the layout readers were never
  reached (every import came out relative, which hid the defects above), and
  an import cycle or an import-time effect through a module outside TARGET was
  invisible, leaving the adopted package unimportable where the same run in
  place was correct. Out-of-place and in-place runs now make the same
  decisions; staging click, rich and pygments (460 files) takes 0.07 s. A
  project root holding more than 20,000 Python files is refused with a
  message. A failed or interrupted run leaves no OUT behind.
- The complete mypy check no longer calls a broken consumer clean. The
  consumer scan cached an answer computed with the baseline's packages left
  out and reused it for later sparse requests, so after the first check of
  `towel dry . .` a sibling analysed package went unchecked; it never noticed a
  file an applied refactoring had made into a consumer; it named a PEP 420
  module `lib` where its importers say `nsp.lib`; it read `from app import
  helpers` as an import of `app` alone; and it resolved an `__init__`'s
  relative imports against the package's parent. It now keeps the whole import
  graph, re-reads only files whose stamp changed, and applies exclusions per
  request; at its file limit it fails the check instead of returning a partial
  list. A mypy run that applied anything ends with one complete check from an
  empty cache and a fresh scan, as a pyright run already did (0.6 s on click).
  An error mypy reports without a line is counted, and a crashed worker's
  standard error is quoted.
- A helper is placed only where it stays a plain member. Never in a
  `Protocol`, where it became a protocol member and turned runtime-checkable
  `isinstance` checks false; never in a class written on one line
  (`class E(Exception): pass`), where it was written at column zero; and only
  in a class, or through a base, whose every decorator is known to keep the
  namespace (`dataclass`, `total_ordering`, `final`, `enum.unique`), since a
  decorator that rebuilds or wraps it dropped or wrapped the helper. A module
  helper is no longer placed after an assignment, decorator or class body that
  could call it at import.
- A borrower is never made to import a host that requires a module the
  borrower does not: `import tornado` is inert as a statement, but a helper
  hosted in gunicorn's tornado worker made the sync worker unimportable
  wherever tornado was absent. The standard library, declared dependencies,
  and imports inside `try` require nothing. Over rich, click, packaging and
  pygments the output is byte-identical.
- A call site whose generated thunk would read a local that may be unbound is
  declined: the thunk raised `NameError` where the original raised
  `UnboundLocalError`, and `except UnboundLocalError` stopped matching.
- Generated helper names avoid every name another source under the project
  root defines as a class member or attribute, so a subclass outside the
  target can no longer override a new helper.
- An escape in a string literal survives extraction into a file whose
  encoding cannot hold the character it denotes. Rendering spells a constant
  by value, so `"\u20ac"` in a Latin-1 file came back as `€`, which the file
  cannot hold, and the run aborted. The escape is now written back, inside
  the literal only and kept only when the syntax tree is unchanged by it; a
  character no escape can spell is declined instead. A file nested too deeply
  to analyze is skipped with a warning instead of ending directory mode with
  `RecursionError`.
- A run whose every candidate the type checker could not judge (timeout or
  crash) exits non-zero and says so, instead of printing "No refactorings
  found!"; a run that applied some reports how many went unjudged. The summary
  shows the run's actual termination reason.
- `rename-helpers` refuses a batch that would leave an import of the old name
  behind, as it did on an out-of-place output whose imports name the package
  rather than the output directory. Rename after adopting.
- A project whose own mypy configuration excludes files (`exclude`, or `files`
  not naming them) is no longer refused for errors in files its own mypy run
  never checks; an excluded file that checked code imports is still checked.
- A block passes the caller's names that only a definition inside it reads
  where it stands: defaults and keyword-only defaults, decorators and
  annotations, class bases, keywords and bodies. The helper raised
  `NameError` before its first call. A bare `x: int` no longer counts as
  binding `x`, which raised `UnboundLocalError`.
- A `match` pattern's class, dotted value and mapping keys are read from the
  caller, and nothing in a pattern becomes a parameter except a class
  pattern's class or the root of a dotted name. `case [1, x]` against
  `case [2, x]` had become a capture that matched every pair, and
  `case Color.RED` a class pattern that raised `TypeError`.
- A `type` statement's value and a type parameter's bound are closures
  evaluated when first read, and are declined wherever the caller or the
  block rebinds what they read, as lambdas are.
- A block is declined when a function, lambda, generator or class it creates
  could be observed other than by calling it. Such an object would carry the
  helper's `__qualname__`, and a unified lambda the template's parameter
  names. It may still be called in the block, be the `key=` of `sorted`,
  `min` or `max`, or be the function of a `map` or `filter` consumed there.
  Rich makes 27 helpers instead of 28; packaging, click and pygments are
  unchanged.
- Constants that compare equal but differ in type (`0`, `0.0` and `False`;
  `1` and `True`) are different constants, extracted as arguments where the
  instantiation check used to decline them. Pygments makes 74 helpers
  instead of 72, and its lexers and formatters produce identical output over
  12,679 observations.
- An integer literal too wide for decimal conversion no longer ends the run;
  a block holding one of more than 640 digits is declined.
- A checker the project configures that is not installed refuses the typed
  run before anything is written, naming the checker and its configuration.
  It had been replaced by the other checker, or by none after a one-line
  note, so a pyright-only project was refactored unverified with exit
  status 0.
- mypy checks with the project's configured plugins, loaded as its own mypy
  loads them; a plugin that cannot load refuses the run, quoting mypy's
  error. Without them Towel accepted a helper the project's own mypy
  rejected.
- A module that ships its own stub is checked through the stub, as mypy
  checks it, so an importer of a name the implementation gained and the stub
  lacks is refused rather than accepted.
- An in-place run refactors a private copy of the project and writes the
  result once, as one journaled change, after its final confirmation
  succeeds. A refused confirmation or an interruption leaves the project
  unchanged, and a file edited during the run refuses the write instead of
  losing the edit. Over click the output is byte-identical and 1.4% slower.
- A pyright configuration is read with pyright's own grammar, so a file
  pyright rejects refuses the run before anything is written, naming the
  file and position; the language server would otherwise have checked with
  default settings. pyright's failures quote its standard error, and its
  command-line probes are written only into Towel's private copy.
- A generated annotation that uses syntax newer than the project's oldest
  Python (`int | None` before 3.10, `list[int]` before 3.9) is written as a
  string in a module that does not postpone annotations. The oldest Python
  comes from `requires-python`, else mypy's `python_version` or pyright's
  `pythonVersion`. A project declaring `>=3.9` got a helper that raised
  `TypeError` at import under 3.9.
- `dry` reports what it declined, counted by reason, instead of "No
  refactorings found!" alone; a type-check refusal is no longer reported as
  "could not be rendered"; and the `.towel-helpers.json` sidecar lists only
  helpers present in the output.
- A cross-module helper no longer reads a builtin that one of its modules may
  hold differently. The helper had read builtins in its host, so `len`
  shadowed only in the borrower was read as the builtin, and a test patching
  `open` into the borrower (`mock.patch("pkg.mod.open", ..., create=True)`,
  the documented idiom) stopped reaching the moved code. The pair is now
  declined when a participating module binds the name, may bind it through a
  star import, rebinds `__builtins__` or writes its own namespace at run
  time, or when the project's code or tests patch the name into one of them
  (`mock.patch`, `patch.object`, `monkeypatch.setattr`, and targets they
  compute). No helper takes a builtin as a parameter. A patch applied from
  outside the project is not seen. A relative import inside an extracted
  block stays within its own package.
- No helper takes a builtin as a parameter within one module either. Where
  one function binds `len` (`second(rows, name, len=...)`) and its duplicate
  reads the builtin, the helper had taken `len`, and the first function
  passed it the builtin; a block reading the builtin had also joined a
  helper whose other sites passed their own `len`, and `__import__` or a
  tuple of builtins could be passed as a value. Each is declined
  (`builtin_argument`); where both functions bind the name, each still
  passes its own.
- One predicate now decides what importing a module runs, for choosing a
  host and for placing a helper. Decorators, defaults, annotations,
  metaclasses and `__init_subclass__` count as code; a `TYPE_CHECKING` block
  and a short list of callables verified at run time do not. A registration
  decorator in the host had run when the borrower was imported.
- A helper is hosted only in a module that ships with the module importing
  it, never in `tests/` or `examples/` for the package to import. A module
  with a stub (`.pyi`, `typings/`, `<pkg>-stubs`) never hosts a cross-module
  helper, and a module that can run as a script (`__main__.py`, a main guard
  in any form, a `#!` line) stays runnable by its path. Dependencies
  declared by Poetry or in setup.cfg `install_requires` count as declared.
- One existing function is never rewritten to call another. When duplicates
  are whole function bodies, every site calls one new helper, so patching
  `mod.f1` in a test no longer changes `f2`. `reuse_existing_functions` no
  longer has any effect.
- A class keeps a method helper only when its receivers are unannotated or
  annotated as the class, `Self` or a type variable bound to it, and its
  metaclass and every `__init_subclass__` it runs are known to leave an
  added function alone. Otherwise the helper is a module-level function
  taking the receiver.
- A helper goes into a class only when every duplicate it replaces is a
  method of that class; blocks shared by different classes become
  module-level functions taking the receiver. Towel had hoisted method
  helpers into ancestors that held none of the code, among them click's
  `UsageError`, rich's `JupyterMixin`, packaging's `BaseSpecifier` and
  pygments' `Formatter` and `Lexer`. These are public bases that other code
  subclasses, where any subclass could take the helper's place
  (`docs/DECISIONS.md` gives the count measured when the rule was chosen).
  Whether such a function belongs in a class is left to whoever reviews the
  output (see `docs/DECISIONS.md`). pygments makes 71 refactorings instead
  of 77 and rich 30 instead of 33; click and packaging are unchanged, and
  all four behave identically on smoke programs.
- A method helper is class-private (`__extracted_func_N`, stored as
  `_Cls__extracted_func_N`), so no subclass in or outside the project can
  override it; a class that answers unknown attribute names through
  `__getattr__`, as tinydb's `Query` does, keeps answering the helper's old
  name. A class whose hierarchy defines `__getattribute__` gets a
  module-level helper instead, since it intercepts every lookup.
- `rename-helpers` renames a class-private helper by its class
  (`path.py:Class.__extracted_func_N`) to another class-private name; a
  non-private new name, or the stored name spelled elsewhere, refuses the
  batch. `reuse_existing_functions` is still accepted, as a documented
  no-op.
- A project that configures no mypy is checked as its own `mypy` would check
  the same files, with mypy's defaults. Towel had forced
  `check_untyped_defs`, `ignore_missing_imports` and `explicit_package_bases`
  on it, and each changed the verdict: dacite, clean under `mypy .`, was
  refused for 53 errors inside unannotated tests, and a root-relative
  `src.foo.a` import was accepted. Probes that infer a helper's types still
  check unannotated bodies, in a cache of their own. Such a project is now
  refused a typed run wherever its own `mypy` fails; configure mypy or pass
  `--no-types`.
- A check resolves a module's imports where the project's own mypy does. The
  project root had been searched first, so a test's `import helpers` was
  checked against a root `helpers.py` instead of the one beside it.
- A literal that a tool reads without running the program stays where the
  tool reads it. python-statemachine's `_("There should be exactly one
  initial state: {!r}")` had become `_(__param_1)`, and pybabel extracted
  neither message; click had lost four of its 71 the same way. The message
  and context arguments of Babel's, Django's and Flask-Babel's markers, and
  of keywords a project configures, are never parameters; nor are the names,
  fields and types of the functional typing forms, `Literal[...]`, or the
  type argument of typing's `cast` and `assert_type`, where no annotation
  makes a parameter acceptable to mypy or pyright. A typing form is
  recognized by what its callee is bound to, however it is spelled
  (`from typing import TypeVar as TV`, `typing.cast`, `typing_extensions`,
  a project module that re-exports it), so a project's own `cast`, such as
  sqlglot's `exp.cast(column, to)` or SQLAlchemy's, stays an ordinary call.
  Only click changes over the four reference packages: 10 refactorings
  instead of 11, with every message still extracted.
- A helper that computes nothing is no longer extracted, whatever
  `skip_trivial_helpers` says: two unrelated `return` statements had become
  `def _extracted_func_24(__param_0, self): return __param_0`, which rich's
  `Tag.markup` and `MofNCompleteColumn.render` called across two modules;
  packaging and pygments had one each, and those are exactly what is gone.
- The fixed point ends for a stated reason rather than an incidental one. On
  sqlglot it once extracted 597 helpers, each forwarding to the previous one
  with its tuple permuted, until ordinary SQL raised `RecursionError`. A
  helper that only calls generated helpers and repacks their results is now
  declined in every configuration, forwarding is recognized whatever order
  results come back in, and a lambda handed on whole is passed through
  rather than wrapped again. With the escape guard switched off, sqlglot's
  DuckDB generator went from no fixed point in 900 s to one in 18 s.
- A base-class name is resolved as the binding in effect where the class
  statement runs, not by finding a class of that qualname anywhere in the
  file. Python binds globals as a module executes, so `Base = object`
  written between two subclasses gives them different bases. The checks on
  a host class's bases (its metaclass, `__init_subclass__` and
  `__getattribute__`) therefore read the base the class really has. A
  binding that cannot be established there counts as unknown, and the
  helper is a module-level function.
- A copied annotation is no longer evaluated a second time. An annotation is an
  expression, and the copy runs at the helper's own `def`:
  `Annotated[int, mark('a')]` called `mark` again at import, and an annotation
  the source had quoted was unquoted into one that called it for the first
  time. An annotation is written bare only when evaluating it runs none of the
  program's own code; anything holding a call, a lambda, a comprehension, a
  conditional or an f-string is written as a string, which a checker reads
  identically and the interpreter never evaluates.
- A complete project check covers the modules that import the change. mypy
  follows imports out of the files it is given and reaches no caller, so a
  subclass in another package, unchanged and never imported by the package it
  extends, was broken by a helper whose name it already used while the check
  reported clean. Those modules are found by one `ast` pass per project. The
  project root is not walked in its place: repositories hold files no checker
  can build, and one of them fails the build and refuses the project.
- A rejected candidate no longer answers for the project that follows it.
  Its text was checked, so mypy cached each of its modules against the real
  file's mtime and size, which mypy trusts without hashing. Those paths were
  given text again only when the next request named them, and the next request
  is sparse, so a provider left speculatively returning `str` went on answering
  `str` while its file returned `int`. Such a path is now given what its file
  holds, named or not. On Sphinx this costs 3.5% and changes no output.
- Two unrelated files that infer one module name are no longer collapsed into
  one, which dropped the second file's errors and reported the project clean.
  Only a stub and the implementation beside it collapse; anything else keeps
  mypy's duplicate-module refusal.
- A project whose checker cannot start at all -- a config naming a Python
  version mypy has dropped -- is told how to proceed, as a project with
  pre-existing errors already was.
- The mypy worker's cost per request no longer grows over a run. Successive
  `build.build` calls in one process keep every rechecked module's tree alive
  (mypy 1.19; about 250,000 objects per build of `sphinx.application`), and
  each build opens with a full collection over all of it, so requests slowed
  linearly and a run quadratically: 14 s per request and a 14 GB worker after
  80 minutes. Each build now runs in a forked child that exits when it has
  answered. The same 117 recorded requests take 86.5 s instead of 855 s, at a
  flat 0.75 s and 60 MB, with identical diagnostics.
- A complete project check no longer makes mypy recheck every analyzed module.
  mypy consults its cache only for a module it reads itself, and every module
  was supplied as text. Text a file already holds is now withheld. A path that
  has once been supplied with differing text stays supplied for the life of
  the cache, because mypy records the file's mtime and size beside the text's
  hash and would otherwise answer for the file with its verdict on the text.
- The Pyright language server's silence is taken as a verdict only after it
  has answered for the change. A server slow to begin is as silent as one that
  has finished, and a candidate that broke three consumers read as clean when
  the server was delayed past the 0.35 s quiet period. Each check now carries a
  marker the server must publish first.
- A candidate is checked against the project as it now stands, which is
  decided by the content of each checker input rather than by its size and
  timestamp, so an edit by something other than Towel cannot leave a verdict
  standing against a project the copy no longer matches. The language
  server's private copy restored every file a candidate did not supply to the
  bytes it first saw, so in-place, single-file and library runs lost every
  refactoring already applied: a valid follow-up was rejected and a breaking
  candidate accepted. The copy now follows the project and tells the server
  exactly which files were created, changed or deleted.
- A supplied-text record cut short by an interrupted append is repaired instead
  of failing every later request, and stopping the mypy worker stops the build
  it was waiting for.

- An extraction never separates a narrowing test from code that depends on it.
  A checker narrows a variable along a control-flow region, so moving the test
  into a helper while an expression that needs it stays at the call site left
  each half well typed and the pair not. Declined where the proposal is built,
  before any checker is asked, so the same extractions happen whether or not
  type checking is on.
- A method's receiver is no longer annotated from its call sites. It was the
  union of the classes that happened to call it, which a checker rejects,
  since an explicit receiver must be a supertype of its own class, and which
  understated the method's domain in any case: a helper on a base class is
  inherited by every subclass. One such annotation was enough to send a whole
  helper down to the all-`Any` rung, so signatures that had lost every type
  recover them.
- A class passed to a helper is typed `type[C]`. A checker shows a reference
  to a class as its constructor's signature, which reads as something merely
  callable and is rejected where a type is wanted, by `isinstance` among
  others.
- An inferred annotation that names a class the module cannot reach imports it
  under `TYPE_CHECKING`. An ordinary import would often close a cycle, the
  extraction having just made the other module import this one, and a name
  wanted only by an annotation need not exist at run time.
- An imported helper is named after the project it belongs to, not after the
  directory a run is staging its output in. A module named after a scratch
  path cannot be resolved by the checker and breaks as soon as the reviewed
  output is adopted into the place it was written for.

### Changed
- The default suite now runs the round-3 semantic auditor's generator of
  near-duplicate code, seeded: 406 cases in about 45 s. The hostile
  batteries hold every case that audit reported as a P1, each pinned in the
  state its fix leaves it, and a sample of the cases it found sound.
  `just fuzz` runs the generator over thousands of fresh seeds as a
  release-candidate step, and writes each failure as a hostile fixture
  ready to commit.
- A coverage configuration that coverage.py could not read is reported once
  per project root, and coverage.py's defaults are used in its place.
- A pair whose tool directives cannot move soundly is declined:
  - directives that differ between its sites (`directives_differ`): the
    helper has one line where the sites had several, so an ignore only one
    site needed would either silence the other or be lost;
  - any tool directive that reaches code, other than a name or a literal,
    which would become a call argument (`directive_on_argument`). Checker,
    linter, coverage, bandit and formatter directives all count. The
    argument would sit outside the directive's reach. jinja2's `as_const`
    extraction had put two `attr-defined` errors at its call sites this way.
    No directive is copied onto a call;
  - a region or file directive that would reach past the moved code
    (`directive_outlives_block`);
  - a coverage pragma or pylint `disable` around every site's block that
    would not reach the helper (`directive_around_block`). A module helper
    for pygments' `__main__`-only functions took `_lua_builtins.py` from
    100% to 40% line coverage;
  - a block whose first statement coverage excludes, since the call that
    replaces it would be measured (`excluded_block_start`).

  Explanatory comments from every site are kept, the first site's first.
- Helpers are shared across modules only with `--cross-module`
  (`cross_module_helpers=True` for library use), because a user
  deduplicating a package may not expect Towel to add imports between its
  modules. By default duplicates pair only within a module, the pair budget
  is spent only on pairs a run can form, and Towel writes no import between
  the project's modules that runs; an annotation that needs another module's
  type still gets a type-only import under `if TYPE_CHECKING:`. With
  `--cross-module`, `dry` and `preview` name the import problems they meet,
  with the `--exclude` remedy, and refuse a run when one concerns the package
  being refactored, such as a stale `build/lib` copy of it; `preview` accepts
  `--exclude`. Over click, rich, packaging and pygments, the default drops
  exactly the cross-module helpers (0, 3, 5 and 13 of them).
- Code that calls zero-argument `super()` is extracted into a method helper
  of the class that holds both duplicates, where it resolves as it did,
  diamonds and subclass overrides included: the helper has the class's own
  `__class__` cell and the method's receiver. Where no such helper can be
  written the pair is declined, never given a module function
  (`needs_class_body`, `super_in_call`). Output over click, rich, packaging
  and pygments is unchanged.
- A long run says what it is doing. Verifying a proposal the project rejects
  advances no counter, so the progress bar could stand still for minutes,
  which is indistinguishable from a hung run; the display is now redrawn while
  a proposal is being weighed and names the proposal it is weighing.
- `towel dry` reports what a typed run involves before asking to proceed: how
  many files a candidate is verified against, how many third-party packages
  their import graph pulls in, and that the number of checks depends on how
  many proposals the project rejects. It states no duration, that being
  governed by the rejections and so unknown in advance.
- Pyright is consulted through one long-lived language server per project and
  a persistent private copy, instead of a fresh `pyright --outputjson` and a
  fresh copy per check. The command line remains the fallback and reaches the
  same verdicts.
- Every configured checker must accept a candidate, so the first rejection is
  the verdict and the remaining checkers are not asked. Verdicts are remembered
  per candidate and project state.
- An unannotated helper is checked only when every error of the all-`Any`
  rejection lies inside the helper's own definition. To a caller the two are
  the same function, so an error anywhere else survives the change.
- A proposal the project declines is remembered for the whole run instead of
  until the next analysis. When nothing more applies and something was
  declined that the project has changed under since, the run holds a
  rehearing: the memory is cleared and the whole project analysed once more,
  so every declined proposal is heard against the project as it now stands.
  Only a rehearing that applies nothing ends the run, which is a stronger
  guarantee than before, when the terminating analysis was restricted to the
  files that had changed. Of the 382 extractions an uncapped Sphinx run
  considers, 24 had every annotation variant refused and not one of those was
  ever accepted at a later analysis.
- A typed run that was checked through a language server is confirmed once
  more at the end by a pyright started from nothing, sharing none of the
  session's state. A session that fails part way through a run still earns
  that confirmation, being exactly when the verdicts already given are worth a
  second opinion, and a confirmation that cannot run refuses the run rather
  than reporting success. A language server answers when it has gone quiet, and
  while a marker it must publish first keeps silence from being read as a
  verdict before it has begun, one cold check over the finished project turns
  any residue of that kind from a silent wrong answer into a loud one. About
  ten seconds on Sphinx, and no flag: a guarantee that holds only when asked
  for is not one.

### Preserving type relationships

An extracted helper used to lose the relationships among its types. Where two
call sites passed `int` and `str`, the shared parameter became `int | str` and
so did the return, which says nothing about the two travelling together: the
helper could be read as taking an `int` and returning a `str`. Towel now
anti-unifies the types alongside the code, so the helper's signature carries
the correlation the call sites had.

### Added
- A library API for errors and reports:
  - exceptions in `towel.unification.exceptions`, based on `TowelError`:
    `CheckerUnavailableError`, `UntypeableExtraction` (with `.reason`, an
    `Untypeable`, and `.detail`), `UnverifiableChangeError` and
    `UncheckedCodeError`, `AmbiguousImportsError` and
    `ProjectScanLimitError`; `UnsupportedLayoutError` is kept, though no
    longer raised;
  - `engine.run_report`, a frozen `RunReport` whose `declined_pairs` and
    `declined_proposals` count declines by reason; `engine.declined_pairs`
    for the latest analysis; and `engine.checker_failures`, how many
    proposals the last run dropped because the checker could not run.
- `--parameterize-builtins` (`parameterize_builtins=True`), off by default:
  where a builtin that duplicated code reads may differ between its sites (a
  function's own `len` against the builtin, or with `--cross-module` a module
  that may hold the name), each site passes its own binding to the helper as
  a parameter instead of the pair being declined. A builtin every site reads
  alike is still read directly. In typed code the parameter keeps the
  checker's signature where it can be written, else `type[C]` for a class
  (`type[str]`) or `Callable[..., R]` for a callable (`Callable[..., int]`
  for `len`).
- Extracted module-level helpers can preserve relationships among argument and
  return types through type anti-unification. Nested containers, multiple type
  parameters, and supported existing generic binders receive fresh helper type
  parameters. Concrete disagreements can use constrained `TypeVar` declarations
  when an unrestricted generic body does not type-check.
- Generic signatures, their imports, and their declarations are checked with
  the complete prospective project and committed as one transaction. Failed
  attempts leave no declarations behind. Generated syntax remains compatible
  with Python 3.11; existing PEP 695 input requires Python 3.12 or newer.
- Generic instance and class helper methods preserve argument/result
  relationships and retain the host's type parameters. A module-level helper
  shared by methods that never read their receiver infers fresh parameters
  from its explicit arguments. Fresh declarations precede the host class at
  module scope, preserving descriptor behavior and declaration rollback.

### Fixed (release harness)
- The corpus runs Towel the way a user runs it: as `towel` inside each
  project's own environment. That environment holds the project installed
  editable from the tree under test, Towel's `format` and `types` extras,
  and one candidate wheel, checked against `--towel-src` in every
  environment. mypy, pyright, Black, ruff and isort are taken at the
  versions the project pins: its lock file first, then the `rev` of the
  tool's `.pre-commit-config.yaml` hook, then an exact pin in a requirements
  file (httpx's `requirements.txt` has `mypy==1.17.1`). The environment also holds whatever the project declares its
  own type check needs: typing-named dependency groups and extras, the
  dependencies of tox environments and nox sessions that run a checker, its
  pre-commit mypy and pyright hooks' `additional_dependencies`, and
  requirements files named for typing. That install only adds; nothing
  already there may change. Towel had run in the harness's own interpreter,
  which held Towel's tools and none of the project's dependencies. mypy
  therefore reported a project's third-party imports as errors: packaging's
  1158 errors are 14 in its own environment and none once its typing
  dependencies are installed, and its typed run now completes. The import
  model found the tools' own copies of click and packaging, and called those
  projects' names ambiguous. Each result records the interpreter, the
  candidate, every tool's version and what chose it, and what was installed
  for typing.
- The project's editable install follows the tree each test run exercises:
  the clone for the baseline, the refactored copy for Towel and the run
  after it, and the original package for a retest of the original. A test
  that imports the installed copy therefore tests the same code as the rest
  of its run. The run after refactoring had reached the unrefactored clone
  that way, so a regression there could pass as flaky.
- Every corpus refactor passes `--cross-module`. A manifest entry turns it
  off only with a `cross_module_reason`, and the summary names each such
  project.
- The sdist no longer ships a built wheel: `recursive-include scripts *`
  picked up the corpus image's copy whenever one had been built there.
- Two runs that failed *different* tests can no longer both count as a PASS. A
  failure line is `FAILED <node id> - <message>`, and the id was taken by
  splitting at the first `" - "` -- which a parametrized id may contain, so
  `test_case[same - before]` and `test_case[same - after]` both truncated to
  `test_case[same`. The harness compares those sets to award PASS, so a failure
  Towel introduced could hide behind a pre-existing failure in the same
  parametrized test. Only a separator outside brackets ends the id now.
- A phase that times out takes its descendants with it. Killing the immediate
  process left a suite's own workers, a server it started or a build it spawned
  running, writing into the scratch tree that the project's later phases read.
  Each phase leads a process group ended with it, and the worker watchdog ends
  those groups too.
- The corpus runs the default type policy and reruns without types only the
  projects Towel declines to verify, naming them and their reason in the
  report; their verdicts are evidence about the untyped path alone. The refusal
  is first held to its wording -- the count, a diagnostic naming its file, and
  the way forward -- and one that fails that is a verdict of its own rather
  than a project quietly skipped.
- The ecosystem check gives each corpus project its own output directory.
  Towel writes its recovery journal to the common parent of the files a
  transaction changes and refuses to start beneath a pending journal that may
  cover its targets. A one-module project's single output file put that journal
  directly in the shared work directory, an ancestor of every other project, so
  concurrent projects refused each other at `--workers 4`. The runtime is
  unchanged; its refusal was correct.

### Notes
- Towel keeps a precise ordinary signature when one verifies against the whole
  project, and reaches for a generic signature only when that ordinary
  signature does not. A generic candidate is therefore an alternative to losing
  the annotation, not a replacement for an exact one.
- Declined by design, with no weakening of the annotations that do ship: a
  helper hosted inside a function, variadic type parameters, a source method
  whose `self` or `cls` carries an explicit annotation, and evidence that
  resolves to `Any` or an unknown name.
- A fresh parameter whose bound mentions another helper parameter (`U` bounded
  by `list[T]`) is declined; an ordinary module `TypeVar` bound cannot depend on
  another function's binder. Where a constrained generic function makes mypy
  report several specializations for one probe, the evidence is treated as
  ambiguous rather than resolved arbitrarily. Both are recorded in
  [the type-parameter design](docs/design/proposals/type-parameters.md).

## [1.732.post1] - 2026-09-19

### Fixed
- README documentation links use absolute URLs pinned to the release tag, so
  they resolve from PyPI as well as GitHub. The Python implementation is
  unchanged from 1.732.
- Regression checks reject repository-relative README links and stale release
  tags in documentation URLs. The release procedure verifies GitHub source,
  documentation, and CI before uploading packages to PyPI.

## [1.732] - 2026-09-19

Changes since 1.618.

### Added
- A duplicate that is the whole body of a plain module-level function now
  calls that function instead of extracting a helper. Two identical functions
  no longer become a helper plus two forwarders: the first-defined one is kept
  and the other calls it, and a matching block inside a larger function calls
  the existing function directly. Arguments follow the function's parameter
  order; names the body reads from its own module (functions, classes,
  absolute imports) are not passed. Across files the call is imported like a
  helper and refused when it would close an import cycle; a decorated, async,
  variadic, shadowed, or rebound function falls back to ordinary extraction.
  A function whose body is the block followed by a plain `return` of the
  block's live variables is reused too; the other sites unpack its result in
  its order. Construct the engine with `reuse_existing_functions=False` to
  restore the old behavior.
- A helper that returns live variables now admits every further same-file
  occurrence whose call assigns them, so twelve identical functions become
  one helper with twelve calls on the first pass rather than a pair per
  pass. Repeated passes used to stack such helpers into a chain of
  forwarders, each returning the next one's result; a proposal that would
  reduce a helper an earlier pass inserted to a one-line forwarder is now
  declined instead (part of `skip_trivial_helpers`).
- `towel dry` formats the code it inserts with the formatter the project
  configures (`pip install "code-towel[format]"`): `ruff format` when
  `[tool.ruff]`, `ruff.toml` or `.ruff.toml` is present and ruff is
  installed, otherwise Black with the project's own line length and string
  quoting. Only the
  generated helper and the rewritten call statements are formatted, never
  the surrounding file, and each snippet is checked to have the same syntax
  tree before and after. Inserted imports are sorted the way the project
  sorts them, with ruff's `I` rules when selected or isort when configured;
  a sorter may only reorder or merge the import statements, which is
  verified. Pass `--no-format` to insert the unformatted rendering; without
  a formatter a note says so. Library callers pass any `snippet_formatter`
  and `file_finisher` callables to the engine.
- Black's line length for generated code is the limit the project declares
  anywhere: `[tool.black]`, `[tool.ruff]`, `[tool.pycodestyle]`, or a
  `[flake8]`/`[pycodestyle]` section in `setup.cfg`, `tox.ini` or `.flake8`
  (pycodestyle's own dog-food test failed on an 86-character generated call
  under Black's default of 88 against its declared 79).
- Extracted helpers carry the type annotations their call sites declare. A
  parameter is annotated when every site passes an annotated, never-rebound
  parameter of its enclosing function, or a literal of one builtin type, and
  the sites agree; the return is annotated from the sites' declared return
  type, from annotated locals the helper returns, or as `None` for a helper
  that returns nothing. Nothing is inferred. Annotations are copied unquoted
  only where they cannot fail to resolve (builtins, deferred annotations, or
  names bound by a module-level import) and as strings otherwise; across
  modules only builtin names are used. Code without annotations stays that
  way. Construct the engine with `annotate_helpers=False` to disable it.
- When a type checker is installed (`pip install "code-towel[types]"`), the
  argument expressions and return values those copied annotations could not
  name are typed by it. The checker is the one the project configures: mypy
  for a project with `[tool.mypy]`, `mypy.ini`, `.mypy.ini` or a `[mypy]`
  section in `setup.cfg`, pyright for one with `[tool.pyright]` or
  `pyrightconfig.json`; for a project configuring both,
  mypy infers while both verify the prospective project for new errors.
  For inference, Pyright probes a temporary sibling copy of the module;
  mypy reveals expressions in an in-memory copy of the site's module, at
  the point where the call will stand, using an owned worker with incremental
  caches. Verification checks the modified files together with unchanged
  consumers under the project's configured scope. A revealed type is written only
  when it is not bare `Any` and every name in it resolves where the helper
  is defined. `--no-types` leaves helpers unannotated; library callers pass
  a `type_oracle` to the engine.
- Sites that disagree on a parameter's type, or on a revealed return type,
  join into a union (`int | None`, `int | str`); sites that declare
  different return types take the meet of the declarations, found through
  the checker's subtype relation. Once a helper carries any annotation,
  whatever is still bare becomes `Any`, so the signature is complete (a
  partial one is an error under mypy's `disallow-incomplete-defs`), and
  `from typing import Any` is added to the host when it lacks it. Code with
  no annotations stays bare.
- With mypy installed the subtype relation is mypy's own, asked through
  probe functions appended to an in-memory copy of the host module: unions
  are normalized by it (`int | bool` is `int`, `float | int` is `float`, a
  subclass under its base disappears), the declared return types' meet is
  found through it, and the helper's revealed return type is written only
  when mypy confirms it is a subtype of every site's declared return type,
  which is what keeps the sites type-checking. Without mypy Towel copies
  and does not reason: unions are written unreduced and the meet needs
  identical declarations, since there is no second implementation of the
  subtype relation.
- Thunk and callee arguments get `Callable` annotations from mypy's callable
  spelling (`Callable[[], int]`, `Callable[[int, str], bool]`,
  `Callable[..., T]`), with `from typing import Callable` added as needed.
- A module-level helper whose annotations name classes or functions defined
  in the module is placed after the last such definition, so those names are
  written bare instead of as quoted forward references; it stays at the top,
  with quotes, when any statement before that point could run code at
  import time.
- A subscripted annotation is written bare only when it evaluates at
  definition time: a PEP 585 builtin generic, a name from `typing` or
  `collections.abc`, or a module that defers annotations. Anything else is a
  string annotation: `memoryview[int]`, copied from tornado's own signatures,
  raised `TypeError` at import on an interpreter where `memoryview` is not
  generic.
- With a clean original type-checking baseline, helper extractions and existing
  function reuse check all modified files together in the prospective project,
  including unchanged consumers. New errors make generated helper annotations
  fall back to `Any`, then to none; every variant must pass. Reused functions
  keep their existing signatures, and incompatible calls decline the reuse.
  Checker failure or remaining new errors decline the proposal. Cross-file
  helper imports no longer lose valid annotations because their host was stale.
- Before oracle inference or verification, the original complete project is
  checked. If it already has type errors, Towel aborts and asks the user to
  fix them or explicitly rerun with `--no-types`. That option preserves
  existing source annotations and generates unannotated helpers. Checker
  crashes and timeouts remain distinct failures; checking is never silently disabled.
  A clean baseline keeps verification enabled for subsequent proposals.
- A [proposal for type-parameter inference](docs/design/proposals/type-parameters.md)
  records how generic helpers could preserve relationships among arguments
  and return values. This work is deferred beyond 1.732.
- Property-based tests (hypothesis, in the `dev` extra) check that alpha-variant
  blocks unify with a renaming-only substitution, that definite assignment
  agrees with a path-enumerating reference, and that every generated helper
  passes the instantiation round trip; `visitors.py` has direct tests; the
  cross-file hostile battery pins which packages must transform; ten
  cross-file integration tests fail instead of skipping when a fixture is
  missing; six assertion-free tests assert what their names claim.
- The suite now drives the forked pair-evaluation pool on a small project and
  checks it against the serial path, including the fallback when a worker
  raises or dies; corrupts the recovery journal one guard at a time and
  round-trips interrupted transactions under Hypothesis; drops a proposal
  that goes stale mid-run and covers the three progress displays; reaches
  the return-coverage and free-variable-lifetime rejections by name (and
  pins that the first block's coverage guard is shadowed by block
  enumeration); and adds idempotence, byte-convention and observational
  equivalence properties, with `with` in the flow grammar. The cross-file
  timing test no longer measures the machine, the watchdog test finishes
  in a fraction of a second, and both hostile batteries execute fixtures
  the same isolated way. Three hostile fixtures pin the closure, `dir()`
  and unbound-global cases below, and a forwarder-chain suite pins that
  twelve identical functions yield one helper.
- CI runs `pip-audit --strict` against the locked dependency set, and
  Dependabot proposes weekly, grouped minor/patch updates for the workflow
  actions and the `uv`-managed Python dependencies.
- The candidate pairs an analysis evaluates are bounded by a configurable
  candidate-pair budget (`--max-pairs`, default 20,000,000; past it the
  largest groups of similar blocks are left out with a warning), and the
  minimum block length (`--min-lines`) and helper parameter limit
  (`--max-parameters`) are exposed on the command line.

### Changed
- Boolean options come in `--x/--no-x` pairs with the default on:
  `--types/--no-types`, `--format/--no-format`, `--interactive/--no-interactive`,
  and the tri-state `--prefer-absolute-imports/--no-prefer-absolute-imports`
  and `--pep420/--no-pep420` (unset lets the project decide). `--max-refactorings N`
  names what `--max-iterations` always did, and `rename-helpers --preview`
  replaces `--dry-run`, since "dry" already means DRY here.
- A helper whose body only binds parameters and literals to names and returns
  them is not proposed: the call that unpacks the tuple is longer than the
  assignments it replaces and shares no logic. The trivial-forwarding filter
  also recognizes `name = call(...)` followed by `return name`, and the tuple
  form `a, b = call(...)` then `return (a, b)`; without it, once Black
  wrapped such a body over the three-line minimum, two generated helpers of
  that shape paired with each other and extracted a third, without end (h2).
- In directory mode, a global re-pass after the first re-pairs functions in
  rewritten files and files with deferred verification refusals. Deferred
  proposals are retried only after the project changes, since verification can
  depend on unchanged consumers elsewhere in the project. Other unchanged
  pairs retain their verdict under the conditions explained in
  `docs/ARCHITECTURE.md`; `incremental_global_passes=False` restores full
  re-pairing.
- Analysis facts are computed once per function instead of once per candidate
  block (definite assignment, locally bound names, nested scopes), and the
  same-file clustering pass applies its constant-time filters before the
  semantic guards. Together these remove about half of the AST traversal on
  a 16k-line project with an identical proposal list.
- Candidate blocks are bucketed on their whole statement-type sequence,
  which the unifier requires equal, so far fewer pairs reach the filter; the
  unifier's bound-variable search caches each node's source text instead of
  re-rendering it per query; the value-producing check is memoized per
  block; and five visitor classes that were rebuilt on every call are
  module-level. On Towel's own source these remove a further 28% of all
  function calls (about half in total since 1.618) with an identical
  proposal list.
- The engine is assembled from mixins, one module per responsibility
  (`pair_evaluation`, `placement`, `reuse`, `insertion`,
  `annotation_wiring`, `materialize`, `clustering`, `parallel`,
  `fixed_point`), over an `EngineState` that declares the state and
  operations each may rely on; `refactor_engine.py` went from 5,600 lines
  to 1,400 and the 871-line pair decision is eleven typed stages. The
  outputs are byte-identical on the exactness baselines.
- A second pass over the same seams: the per-block analyses are a
  `BlockAnalysis` mixin of their own and the engine core is about 800 lines;
  the unifier is split the same way (`UnifierState` under constant consistency,
  parameterization and literal promotion, with `Substitution` and the
  binding-context finder in leaf modules); every state stub names the class
  that implements it. The functions of an analysis are indexed once
  (`FunctionIndex`: by file, by name, by enclosing range) instead of scanned
  per pair, and the engine's per-function maps are weak. Materialization,
  the directory driver's progress reporting and the rename planner are
  each a set of named steps rather than one long function. Blocks are
  narrowed by checks rather than casts, and the `dry` change sidecar is
  validated on read.
- A third structural pass: the block signatures, clustering guards, cache
  keys, pair context and stage records are typed; the remaining long
  functions (materialization, the drivers, layout discovery, the pairing
  loop, the call generator, the clustering pass, the rename planner, the
  compound-node unifier, the thunk walker) are named steps or dispatch
  tables; every function and closure with no caller is removed; mypy runs
  with `warn_unreachable`, and flake8 checks `tests/` for pyflakes errors.
  One `BoundedCache` replaces three LRU implementations and the parse cache
  is the engine's own; `FunctionNode` is the one name for a function
  definition node; the defaults live in `towel.unification.defaults`;
  `towel.source_text` decodes and re-encodes sources.
- The engine computes what it can once per statement instead of once per
  block: block signatures, return checks, the frame-sensitivity and
  name-binding guards, structural digests, the unifier's per-statement
  facts and the substitution's keys are memoized per AST node and folded
  over each block, the bound-variable query is memoized per block and
  target text, a pair's structural ids are resolved once and passed to its
  guards, and each class's file path is resolved once per run. On the
  Towel source of that day (`towel dry src/towel`, one worker, 45 applied)
  a run took 6.4 s instead of 10.9 s with `--no-types --no-format` and
  10.4 s instead of 15.0 s with the defaults; the profiled run went from
  32.7 s and 293 million calls to 20.3 s and 154 million. The current
  figures, on a smaller source, are in `docs/KNOWN_LIMITATIONS.md`. Every
  proposal and rendering is byte-identical on the exactness baselines. The
  structural-id and source-digest caches, and the definite-assignment
  facts, no longer keep a re-parsed file's old tree alive; peak memory fell
  from 186 MB to 179 MB (1.11 GB to 1.06 GB with type checking).
- A fourth pass, after an audit that found the same concepts written
  several ways: the local name an import alias binds, the names a
  statement binds (`bindings_of`, replacing five collectors that
  disagreed), the names an expression reads, span containment, the
  method-kind literal, the helper-home and cluster-context records and
  package-chain ascent each have one implementation; the unifier's
  dispatch table holds methods rather than their names; blocks are
  sequences of statements throughout, so the casts that the wider
  annotation forced are gone; two typing helpers (`all_instances`,
  `visit_as`) replace most of the rest; each command reads its arguments
  once into a typed record; the rename command decodes sources the way
  the refactoring commands do; and comments that restated the next line
  are removed. The engine's mixins now inherit the mixins they call, so
  the forty-nine one-caller stubs on `EngineState` are gone and it declares
  only the shared attributes and the eleven operations the core provides.
  The import-graph resolution is its own module (`import_graph.py`);
  parsing yields a `RawModule` and scope analysis a `ParsedModule` whose
  analyzer and root scope are required rather than Optional; the
  `verbose` flag threaded through eleven signatures and read once is gone
  (the logger's level decides); and the `get_` prefix on a handful of
  functions is dropped (`free_variables`, `used_names`,
  `enclosing_names`, `affected_lines`, `bound_variables_in_context`).
- The test suite is type-checked with the same strict flags as the source
  (fifteen `type: ignore` comments ignored nothing; the AST accesses behind
  the rest are `isinstance` assertions now), coverage traces the forked
  pair workers (`parallel.py` 85% to 95%), the helpers copied across test
  modules live in `tests/test_helpers.py`, thirty-odd non-emptiness assertions state
  the value they are about, the goldens expected to equal their inputs are
  named and checked exactly, the example3 tests run the cross-file path
  they describe, a symlinked input directory is pinned, and the engine and
  command-line branches the suite left untested have tests.
- The clustering pass scans a file for the sites that can share a helper
  once per distinct helper template instead of once per pair, and the
  reuse redirect finds a function whose body starts at a site through an
  index instead of scanning the file per replacement: 50 identical
  functions took 17 s and 100 took 134 s at 1.618, and 6.8 s and 36 s at
  commit a0596f0 (September 18, 2026, one core of a machine shared with
  other work); measured with `scripts/bench_similar_blocks.py` at commit
  5ff2458 (September 19, 2026, one core), 50 take 4.0 s and 100 take
  15.9 s, with identical output. Orphan detection, the instantiation
  check's normalized block and the class-private-name scan are memoized
  on structure, so the re-parse after each applied proposal hits too. The
  analysis session grows to the number of files and the source bytes an
  analysis covers, so a project above 128 files or 8 MiB of source no
  longer re-parses everything on every pass (trio's second pass: 144
  parses and 7.2 s, now none and 5.0 s). Both insertion-position parses
  go through the engine's parse memo.
- The AST visitors are built on three Template Method bases in
  `visitors.py`: `OwnScopeVisitor` for collectors that read one scope's own
  code, `DefinitionDepthVisitor` for those that track how deeply a
  definition sits, and `ScopeVisitor` for the analyses that follow lexical
  scopes, which now share one visiting order for definitions and
  comprehensions and override hooks where they deviate on purpose.
- `refactor_directory_to_fixed_point` returns a `TerminationReason` literal;
  `CodeBlockPair` carries every field pairing always gives it (only the
  class and enclosing-function names are Optional) and answers
  `is_cross_file`; `RefactoringProposal.replacements` holds `Replacement`
  values only, the tuple coercion is gone; the unused exception classes are
  gone and `UnsupportedLayoutError` joins `RefactoringError` under
  `TowelError` (and is still a `ValueError`); `towel.project_layout` is a
  top-level module (the old path
  re-exports it); `is_package_dir` takes only the path, since whether a
  bare directory is a namespace package is the layout's decision.
- Progress modes are a `ProgressMode` literal (`normalize_progress`,
  `wants_bar`, `DEFAULT_PROGRESS`); `orphaned_variables` returns the set of
  orphaned names and `bound_names_in_block` the names a block binds; the
  engine's `type_inferrer` parameter is `type_oracle` and the
  `TypeInferrer` alias is gone, `TypeOracle` is the name. Module-internal
  helpers that read as public are private, and the predicates that ask
  whether a project configures a tool all say `project_configures_*`.
- `run_pipeline` takes the engine it drives (`engine=`) and the pipeline no
  longer imports the engine; the two phase entry points it calls are public
  (`find_block_pairs`, `process_block_pairs`). `from towel.unification
  import UnificationRefactorEngine` still works and loads the engine lazily.
- `formatter_for_project`, `import_sorter_for_project`, and
  `type_oracle_for_project` return a `ToolChoice` (`tool`, `note`) instead
  of a tuple; `TypeOracle.is_subtype` returns `Subtyping` verdicts
  (`YES`, `NO`, `UNKNOWN`) instead of `Optional[bool]`. Rejection reasons
  are a `RejectReason` enum, evaluation kinds a `ParameterKind` literal,
  the rename inventory a `TypedDict`, and the applied-change log is
  `engine.change_log`, a sequence of `AppliedChange`.
- The library prints no diagnostics. Warnings go to the `towel` logger,
  which reaches stderr even when nothing configures logging, and the
  rejection, validation, overlap, and type traces go to `towel.rejections`,
  `towel.validation`, `towel.overlap`, and `towel.types` at DEBUG. The
  documented environment variables still switch them on; they and
  `TOWEL_WORKERS` are read once into `Settings` at engine construction
  (`settings=` overrides them for library callers), and the engine
  constructor no longer changes logger levels
  (`Settings.enable_debug_logging` is the library caller's to call).
- Helpers other modules imported under leading underscores are public:
  `find_project_root`, `load_pyproject`, `is_package_dir`,
  `walk_own_scope`, `body_without_docstring`, `stored_names`, `reindent`,
  `relative_import_module`. Two implementations of the docstring stripper,
  the own-scope walker, the `__param_N` minting rule, and the subtype
  verdict reader became one each, and ten duplications Towel found in its
  own source are named helpers.
- The import-graph tables are an `ImportGraphCache` the engine owns per run,
  bounded, instead of process-global dictionaries, and a required argument
  of the cycle and resolution checks; the apply path parses each modified
  file once per source text and re-reads a file only when its stat changes;
  the pair loop skips two functions whose blocks share no bucket key before
  visiting any block.
- Two catches that turned bugs into silent defaults (a module-name fallback
  catching every exception, a call renderer swallowing a `TypeError`) are
  narrowed or removed; the nine copies of `try/except/pass` around
  progress-bar calls are one `quietly`; four unjustified `type: ignore`
  comments and three `pragma: no cover` exclusions are gone.
- Pair evaluation keeps one proposal per distinct refactoring (the same
  helper over the same clustered sites, whichever pair found it first)
  instead of every pair's copy. A file of sixty near-identical functions
  under the pair budget peaked at 33.6 GB holding the copies and now peaks
  at 0.74 GB; the output is the same, since the overlap filter never chose
  a later copy.
- A proposal whose helper, home and call sites repeat an earlier pair's is
  declined (`duplicate_proposal`) before the reuse redirect, the forwarder
  filter and annotation run on it; the clustering scan's key no longer
  carries names the template block never reads, which made it differ per
  function position; and the function lookup every clustered site makes is
  memoized. The clustering scan cache is bounded by the sites it holds
  (200,000) as well as by its entry count, since a scan of a file of a
  thousand near-identical functions holds a thousand sites. Such a file,
  which the module-name rule now admits where the module-data rule used to
  decline every pair in seconds, is evaluated in full: a thousand
  near-identical five-line functions reading one module global take 33
  minutes on one core (commit `5ff2458`, September 19, 2026) and yield one
  helper with 669 sites, peaking at 6.6 GB (8.8 GB before the scan cache
  was bounded); its pair evaluation is what `--max-pairs` bounds. A
  per-candidate memo beneath the scan, which no run ever read, is gone.
- The verdict of the instantiation check is memoized on the helper, call
  and block, which it repeated many times over across pair and cluster
  evaluation: a file of a hundred similar functions took 31 s instead of
  43 s when the memo landed (commit 77d18a8); the current figure is in the
  clustering entry above.
- The `format` extra's Black floor is the version the goldens were
  generated with (`black>=26.3.1`, the same floor as the `dev` extra); it
  was two majors lower, so a user at the extra's floor could get output the
  goldens do not show. The sdist no longer ships the `.templates` scratch
  directory or two debugging scripts.
- The help says what the commands do: usage lines read `towel`, each
  boolean option's help names its default, the retired spellings are left
  out, and `preview` no longer promises per-phase summaries under
  `--progress detail`, which only the fixed-point driver emits.
- The structural memo is keyed on a block's structure, so equal blocks share
  one entry wherever they appear.

### Deprecated
- The `--max-iterations`, `--non-interactive` and `rename-helpers
  --dry-run` spellings still parse but are left out of the help; use
  `--max-refactorings`, `--no-interactive` and `--preview`.

### Removed
- `nominal_unifier.py`, which nothing imported, and the TOML backport for
  Python 3.10, below the supported floor, with its `tomli` dev dependency.
- `ImportGraphCache.clear`, which nothing called: the cache is built per run
  and dropped with the engine.

### Fixed
- The ecosystem release gate requires completed, nonempty test runs. Setup
  failures, incomplete runs, unknown verdicts, changed failing-test identities,
  and missing tests cannot pass merely because exit codes or totals match.
  Documented known failures and flaky-test reruns cannot hide a changed test
  count; matching pre-existing failures remain visible in the report. Pytest
  commands request complete tallies and failure identities; custom runner
  failure statuses must be declared, and retests retain their actual statuses.
  Retests remove broad selectors wherever they occur and require the exact
  selected test count; ambiguous command options decline the retest. Agreement
  on isolated tests requires confirmation with the complete original test
  command, so test-order regressions cannot disappear from the check. Failed
  Git observations cannot become `NO_CHANGE`, and added, deleted, or renamed
  paths count as changes. Source provenance names the checkout actually used;
  archives explicitly require a separately retained source manifest.
  The corpus manifest supplies Cheroot's declared test plugins and SimPy's
  benchmark fixture, and runs PLY's test scripts from the project root so each
  suite imports the source tree under test.
  The harness records its requested typing mode. Its explicit `--no-types`
  option supports behavioral validation of projects without a complete typing
  environment; it never retries a failed typed run by silently opting out.
- The worker-cleanup regression fails when process inspection fails, instead
  of treating an empty result from a failed command as proof that workers exited.
- Mypy runs in an owned persistent worker with incremental caches and periodic
  garbage collection. Its process-global state cannot freeze or unfreeze a
  library caller's heap, concurrent requests are serialized, and explicit
  cleanup covers both combined checkers and failed optional-dependency setup.
  The CLI preserves input-project configuration while checking the copied
  output under its original module identities, and closes the checker on
  success and failure. Project type rules are honored while plugins,
  configured executables and report destinations remain disabled.
  (1.772 replaced that periodic collection: each build now runs in a forked
  child of the worker which exits when it has answered.)
- Mypy diagnostic presentation is normalized for in-memory sources. A
  project's `pretty = true` setting no longer crashes when a subtype probe
  or prospective helper extends beyond the on-disk file; project type rules
  remain unchanged.
- Checker outcomes distinguish infrastructure failure from valid diagnostics.
  A pyright timeout, malformed output or failure is never evidence of a clean
  project or a successful subtype relation.
- Lexical binding analysis recognizes PEP 695 type parameters and shadowed
  builtins, preserving generic identity and conditional-name evaluation.
- Ruff subprocesses exclude the current project from Python's import path.
  Import sorting preserves ordered providers of shared bindings and statement
  boundaries. Permanent filesystem conflicts stop instead of retrying forever.
  Directory mode also terminates after all proposals in an unchanged project
  fail rendering or type verification, and retries deferred proposals after
  another successful change can alter their checking context.
- Helper renaming preserves builtin reads, keyword callers, exact selection
  filters and Python protocol behavior. Static aliases and re-exports are
  tracked; ambiguous callable/module aliases, visible reflection and dynamic
  keyword dictionaries are refused before writing. Source discovery prunes
  environments and excluded directories and reports unreadable consumers.
- The eager-argument guard is rebuilt on control flow. Twelve shapes that
  passed a differing name eagerly where the original read it only on some
  path are thunked or declined: a failed optional import, a `TYPE_CHECKING`
  import, a class attribute read bare in a method, a name bound later,
  deleted, or bound conditionally in the enclosing function, and at module
  level a name bound by `except ... as`, a `match` capture, a later `def`,
  or a later import.
- A free variable the two blocks share follows the same rule as a differing
  argument: it is passed eagerly only when the call site resolves it on
  every path, and as a thunk otherwise. A name bound nowhere, read only on
  a branch no run takes, used to be hoisted into an eager argument and raise
  `NameError` at every call (found by the new property test); a helper
  defined below its callers, called once at import time before its
  definition, raised the same way. Both are now read where the block read
  them: a same-module helper reads the name bare (next entry), and a
  cross-file helper takes it as a thunk.
- A free name that both sites resolve at module scope, or nowhere, is no
  longer a parameter of a same-module helper: the helper reads it bare,
  which is the lookup the block made, at the moment the block made it. A
  helper defined below its callers, a class, an import, or module data a
  callback rebinds between two reads (previously declined as
  `module_data_lookup` or `rebound_external_binding`) all extract, with
  fewer parameters and no thunk; hyper-h2 loses seven such parameters and
  gains three extractions, and its own 1,662 tests pass on the output. A
  clustered occurrence whose same-spelled name is a local does not join;
  cross-file helpers still take the name as a parameter, and module data
  a callback may rebind still declines a cross-file pair. So does a
  same-file pair whose helper is hosted in a shared ancestor class defined
  in another module: the pair is decided again with every name a
  parameter, since the ancestor's module need not import them (the
  release-candidate ecosystem run found oauthlib's `BearerToken` read bare
  in `introspect.py`, which raised NameError in 55 tests). `__class__`, the
  cell zero-argument `super()` reads, names the defining class and stays a
  parameter of a method helper.
- A call to a function or method of the same module whose body reads a
  frame relative to its caller (`sys._getframe(n)`, `inspect.stack()`, a
  `stacklevel=`), directly or through other such functions, is a frame read
  at its call site, and the block stays where it is. The module-name rule
  had admitted blocks that typing_extensions' `_caller()` reads through,
  which a reflection guard had declined only by accident, and six
  `TypeAliasType` pickling tests failed in the release-candidate ecosystem
  run.
- A call site that would pass a callee as
  `lambda *args, **kwargs: callee(*args, **kwargs)` is declined by name
  (`forwarded_callee`). It used to be declined by accident, because the
  lambda's own parameters were counted as names the site could not resolve;
  that miscount also declined any thunk containing a lambda, such as
  `lambda: sorted(items, key=lambda x: x)`, which now extracts.
- A comprehension's target shadows only its own expressions: `[i for i in
  xs]` used to become `[__param_0() for i in xs]` while a free read of `i`
  after the comprehension stayed literal.
- The frame-reading builtins, `eval`/`exec`, `sys._getframe` and
  `inspect.currentframe` anywhere in the enclosing function decline the
  block, not only inside it, and their aliases, imported or assigned
  (`e = eval`, `warn = warnings.warn`, `gf = sys._getframe`, an alias of an
  alias), are resolved through the module's bindings.
- `warnings.warn` without `stacklevel`, and a `stacklevel` reached through
  an alias, decline the block.
- An object a class instantiation or a resource factory (`open`,
  `connect`, `socket`, `mkdtemp`, `Popen`, `urlopen`, ...) binds in the
  block is returned from the helper rather than dropped when the helper's
  frame ends, since a later read may observe its lifetime (a temporary
  file, a weak reference).
- A helper import goes after the module's last leading import, before its
  first definition (after the docstring when there are no imports), so a
  script that runs a statement before its imports keeps that statement
  first. A host for a cross-file helper is accepted only when the borrower
  already imports it or every module the new import would load is
  definition-only, so a helper import cannot run a module that prints at
  import time (`xf13_import_time_effects` is declined).
- A form feed or a Unicode line separator in a source no longer crashes the
  splice: lines are counted the way the tokenizer counts them.
- Async comprehensions are declined.
- A rendering failure in one proposal ends that proposal, not the run.
- A relative output path no longer ends the fixed point early.
- Type inference no longer switches off when the working directory is
  above the output.
- A pending transaction journal blocks a run only when its manifest names
  a file the run would change (a journal without a readable manifest
  blocks everything beneath it), and journals of concurrent runs never
  share a name.
- A killed run's pyright probe cannot be mistaken for source.
- The mypy cache and partial-copy directories are cleaned on SIGTERM.
- An ASCII locale no longer breaks a run.
- The change sidecar is written atomically.
- `--interactive` with a closed stdin declines instead of raising.
- Settings are read from the environment once per run.
- Three ways an extraction could change what a program does, each found by
  executing crafted inputs before and after refactoring: a closure created
  inside the block over a name the block binds (a loop target) kept the
  helper's cell where the original saw the caller's later rebinding; an
  argument-free `dir()` read the helper's frame; and a differing free name
  was passed eagerly on the assumption that a name has no failure mode,
  so a global the module never binds raised `NameError` at the call site
  where the original read it only in a branch it did not take. The first
  two are declined; the third follows the shared-free-variable rule above.
- Single-file `dry` on a file it cannot decode copied it and then stopped
  with a codec message naming nothing, and on a file with a syntax error
  reported success over an unchanged copy; both are an error naming the
  file (and the line). A negative `--max-refactorings` was accepted and
  meant "run to a fixed point"; it is refused. `preview` of one file showed
  a progress bar under `--progress none`, and the banner said helpers go at
  the end of files.
- With `--types`, the variables a helper returns are revealed under each
  call site's own spelling; a site whose names alpha-renaming spelled
  differently from the helper's used to probe names that did not exist
  there, so the helper's return type stayed `Any` and parameter unions the
  return type would have invalidated went unchecked.
- A refactored file keeps its own encoding, byte-order mark and newline
  convention: a CRLF file used to come back with every line changed, a file
  with a UTF-8 BOM was skipped, and one latin-1 file with a coding cookie
  failed a whole directory run. Sources are decoded as the interpreter
  decodes them and written back in the file's own bytes; `rename-helpers`
  reads the same way and keeps each file's encoding.
- A project whose packaging layout Towel cannot model (a `hatch.toml`, some
  flit, poetry and pdm forms) no longer aborts the run when it has a
  cross-file candidate: the pair is declined (`unknown_layout` in the
  rejection trace) and every same-file extraction proceeds. Layout
  discovery raises `UnsupportedLayoutError`, and the command line reports
  any `TowelError` as an error line instead of a traceback.
- `--progress none` is silent through the localized and stale re-analyses
  that follow each applied proposal, the single-file driver takes a
  progress mode, and `preview` accepts `--progress`. Both drivers run to a
  fixed point by default, as the CLI always did; they used to stop after
  ten iterations, and the goldens generated through them were ten-step
  snapshots rather than fixed points.
- An import sorter's result is accepted only if it permutes or merges import
  statements, at any depth (a sorter also orders the imports under
  `if TYPE_CHECKING:`); anything else is discarded and the file is left as
  Towel assembled it, rather than failing the refactoring (trio).
- `rename-helpers --list --json` no longer crashes on a symlinked module.
- A confirmation prompt at a closed stdin declines instead of raising.
- An isort skip setting, a failing or hung ruff, a hung pyright, and pyright
  output of an unexpected shape each degrade with a warning naming the file
  instead of aborting or being swallowed.
- A non-integer or non-positive `TOWEL_WORKERS` is reported, and a
  configured worker count never reaches a platform without `fork`.
- A corrupt transaction manifest and a concurrent transaction are reported
  as the journal's own errors.
- The engine forgets a rewritten file's cached lines when it invalidates
  the file.
- The parallel fallback no longer hides worker exceptions behind a serial
  retry.
- The command line's stderr handler follows a redirected stderr.
- The cross-file fixture package named `lib` was hidden from fresh checkouts
  by the `lib/` ignore pattern; the pattern exempts the fixtures.
- Two blocks that differed only in the spelling of a lambda's parameter
  (`lambda value: value * 2` against `lambda other: other * 2`), or of an
  assignment expression's target (`(t := f())` against `(temp := f())`),
  were declined. Lambda parameters are now renamed within their own lambda
  by the instantiation check, which leaves a free name spelled the same
  outside the lambda alone, and walrus targets are block-level binders for
  the unifier, since an assignment expression binds in the enclosing scope.
- A block that binds a variable read after it is extracted again, with the
  helper returning the variable and the call rebinding it (`total =
  helper(order)`), as the README has always shown. The orphan guard added for
  networkx in 1.618 did not know the generated call rebinds a returned
  variable, so it rejected every such block; only blocks that returned or
  bound nothing live could be extracted.
- The import-cycle guard treats `from . import name` (and `from .. import
  name`) as an edge to the package's `__init__`, which that import runs
  whether or not `name` is a submodule. A helper hosted in a submodule that
  reaches back into its package this way was imported by the package
  initializer, which the submodule then imported half-initialized
  (beautifulsoup4's tests package). The initializer, which the submodule
  already imports, is now the host.
- The import-cycle guard resolves a file's own package's absolute imports
  inside the tree being refactored, by suffix, even when a full-path match
  exists elsewhere: an out-of-place output beside the original clone
  (`sphinx-cleaned` next to `sphinx`) had `from sphinx.transforms import X`
  resolved against the original, where the helper import that closed the
  cycle did not exist, and sphinx's transforms package broke on import.
- A union of forward references is written as one string (`'Left | Right'`),
  not as `'Left' | 'Right'`, which is a TypeError at definition (Towel's own
  suite, refactored by Towel).
- Definite-assignment analysis now knows that `except E as name` deletes
  `name` when the handler exits, and that a `del` nested in a branch unbinds
  its target on that path. The returned-variable check relies on this; without
  it a helper could return a handler's name and raise `UnboundLocalError`
  where the original code did not.
- With mypy, a union whose members the checker could not all order (some
  verdicts unanswerable: A under B, B under C, C under A) let every member
  absorb every other, emptied the union, and the join raised `IndexError`
  (sphinx, after eighteen minutes of refactoring). A member now absorbs
  another only on a definite `YES`, a normalization that would keep nothing
  keeps the union as it was, and a join with no members writes no
  annotation.
- A function preceded by `@overload` stubs is a valid reuse target: the
  reuse check verifies the last module-level definition of the name, which
  is the runtime binding the calls resolve to, instead of refusing a name
  defined more than once (rfc3986's `normalize_query`).
- A type mypy reveals with the path of an out-of-place output directory
  that is not an identifier (`h2-dbg.stream.H2Stream`, which parsed as a
  subtraction and was written as `self: h2 - H2Stream`) is rewritten with a
  placeholder for that component, and a revealed type is accepted only when
  its tree is made of names, attributes, subscripts, tuples, constants and
  unions.
- `rename-helpers` with a rename file it cannot open or parse exits 1 with
  `Error: ...` on stderr like every other command failure; it used to print
  the failure to stdout without the prefix.
- Invariants the engine enforced with `assert`, which `python -O` removes
  (a helper without a host name, a node without an end position), are
  exceptions that survive `-O`; a rendered module that does not parse
  raises `RefactoringError` naming the parse error instead of being dropped
  as "no insertion point"; and when applying a change fails, the cleanup's
  own error no longer hides the failure that triggered it. The cross-file
  reuse redirect follows the same import-time rule as cross-file helpers: a
  site is not redirected to a function in another module when the import
  would make the site's module load one that runs code at import time.
- Ctrl-C prints one line instead of a traceback, and a reader that closes
  the pipe ends the run quietly; `preview` and `rename-helpers` warn about
  a pending journal and an in-place `dry` refuses before analysing; two
  source paths that differ only by case are refused before an out-of-place
  copy would merge them on a case-insensitive volume; a virtual environment
  inside the input is recognized by its `pyvenv.cfg` whatever it is named;
  the inline progress bar goes to stderr like tqdm's, so redirected output
  stays clean, and a run that asked for tqdm without it installed says so
  once.
- A single-file run prints the frame-sensitivity warning that directory
  runs already printed when a file reads `locals()`, `eval` or the frame.
- A `pyproject.toml` that does not parse is reported (and no layout
  information is taken from it) instead of being read as empty.

### Security
- The pyright oracle starts `python -I -m pyright`. It runs from the
  module's directory, and `-m` put that directory first on `sys.path`, so a
  project package named like a standard module was imported and executed
  in its place: sphinx's `locale` package ran when pyright's launcher
  imported `subprocess`, and pyright produced nothing for flask, pytest,
  structlog, sphinx, trio and werkzeug in the release-candidate ecosystem
  run.
- Pyright runs with Towel's interpreter (`--pythonpath`), so a `venv`
  setting in the analyzed project's pyright configuration can no longer
  execute that project's interpreter; SECURITY.md says exactly what each
  checker does and when to pass `--no-types`. Ruff and pyright are resolved
  from the current interpreter before PATH. The ecosystem job runs
  third-party test suites without the checkout token persisted and with a
  scratch HOME; the workflows pin actions to commits. The rename file is
  read as UTF-8 and the change sidecar is never written through a symlink.
- The pyright probe is created with `mkstemp` in the user's package
  (exclusive, owner-only, never following a symlink) and removed at
  interpreter exit if a crash skips the cleanup; it used to be a
  predictable, world-readable file left behind by a kill.
- The ecosystem check (`scripts/ecosystem_check.py`, `just ecosystem`)
  clones public repositories and runs their setup, dependency installation
  and test suites with the caller's privileges. It now refuses to run
  unless the caller passes `--run-untrusted-code` or sets
  `TOWEL_ECOSYSTEM_RUN_UNTRUSTED=1`, the refusal says what would execute
  and recommends a disposable machine or container, and each manifest
  entry's `prepare` command runs without a shell. Every project in the
  manifest is pinned to the full commit the release-gate run tested rather
  than `HEAD`, so a hijacked upstream cannot put unreviewed code into the
  run; `--print-pins` lists the commits a run tested for refreshing the pins.
  `towel-main` alone still tracks `main`. Its work directory is a fresh
  private temporary directory unless `--work` names one, so another local
  user cannot pre-create the tree it clones into and executes from.

## [1.618] - 2026-09-17

### Changed
- Cross-file helpers are imported relatively by default (`from .module import
  helper`), which stays valid when an out-of-place output is adopted into its
  real location. An absolute import is used only when a packaging marker
  (`pyproject.toml`/`setup.*`) anchors the module name, so the previous
  behavior is preserved for in-place refactoring of a packaged project.
- Trivial forwarding helpers are no longer proposed: a block whose helper body
  would be a single `raise`, a `return` of one call, or a bare call adds
  indirection without sharing logic. Construct the engine with
  `skip_trivial_helpers=False` to restore the old behavior.
- A cross-file helper is placed in a module that does not close an import cycle.
  When the shared block spans modules, the helper is hosted in one the others
  already import rather than adding a back-edge; the extraction is declined only
  when no placement is safe (a genuine pre-existing cycle). This replaces the
  earlier behavior of hosting the helper in the first module and declining
  whenever that would cycle.

### Fixed
- The rename tool no longer refuses a module merely because it contains a local
  variable or parameter named `vars`, `globals`, `locals`, `eval`, or `exec`;
  it flags only a genuine reference to the builtin.

## [1.414] - 2026-09-15

First release prepared under the open-source audit. Beta: the engineering and
evidence are strong, but Towel rewrites source code and has documented
limitations it cannot always detect, so preview, review the diff, and run the
affected project's own tests.

### Added
- Cross-file refactoring with import-root inference for setuptools, Hatch,
  Flit, Poetry, and pdm project layouts.
- `towel rename-helpers`: a JSON inventory of extracted helpers and an atomic,
  checked rename batch, intended to be driven by a coding assistant.
- `towel dry --exclude DIR` to leave a directory out of directory mode.
- A pre-run scan that warns, before refactoring a directory, about modules that
  inspect frames or tracebacks, attribute warnings by `stacklevel`, or read
  source through `inspect.getsource`.
- A standing ecosystem check over 91 public projects
  (`scripts/ecosystem_check.py`, `just ecosystem`), run weekly in CI.
- Fork-based parallel analysis, enabled by a timed probe and capped by
  available memory, with a per-worker watchdog so a killed run leaves no
  workers behind. `TOWEL_WORKERS` controls it.

### Changed
- Every accepted proposal is verified by instantiating the helper with each
  call site's arguments and comparing against the block it replaces, up to
  renamed binders. Arguments that could have observable effects or fresh
  identity are evaluated inside the helper at their original position.
- Analysis is memoized by block structure and shares parsed graphs by
  reference, checked under `TOWEL_CHECK_AST_IMMUTABLE=1`.
- Minimum Python is 3.11; the matrix covers 3.11 through 3.13.

### Fixed
- A large set of soundness and scope defects found by adversarial batteries and
  the ecosystem check, each now covered by a fixture and a row in
  [docs/ADVERSARIAL_REVIEW.md](docs/maintainers/ADVERSARIAL_REVIEW.md).

### Notes
- The PyPI releases `1.0.0`–`1.0.4` are yanked for broken import handling and
  are not a recommended installation target.

[Unreleased]: https://github.com/ericeallen/towel/compare/v1.949...HEAD
[1.949]: https://github.com/ericeallen/towel/compare/v1.948...v1.949
[1.948]: https://github.com/ericeallen/towel/compare/v1.947...v1.948
[1.947]: https://github.com/ericeallen/towel/compare/v1.946...v1.947
[1.946]: https://github.com/ericeallen/towel/compare/v1.792...v1.946
[1.792]: https://github.com/ericeallen/towel/compare/v1.772...v1.792
[1.772]: https://github.com/ericeallen/towel/compare/v1.732.post1...v1.772
[1.732.post1]: https://github.com/ericeallen/towel/compare/v1.732...v1.732.post1
[1.732]: https://github.com/ericeallen/towel/compare/v1.618...v1.732
[1.618]: https://github.com/ericeallen/towel/compare/v1.414...v1.618
[1.414]: https://github.com/ericeallen/towel/releases/tag/v1.414
