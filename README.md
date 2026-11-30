# Towel

**Towel finds duplicated Python code and refactors it for you.** It moves each
repeated block into a shared helper function and replaces the copies with
calls, even when the copies differ in a few names or values. Linters such as
pylint's `duplicate-code` tell you where the copies are; Towel writes the
helper and the calls, and leaves alone anything it cannot change safely.

[![PyPI](https://img.shields.io/pypi/v/code-towel?label=code-towel)](https://pypi.org/project/code-towel/)
[![Python](https://img.shields.io/pypi/pyversions/code-towel)](https://pypi.org/project/code-towel/)
[![CI](https://github.com/ericeallen/towel/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/ericeallen/towel/actions/workflows/ci.yml)

Two functions in `src/accounts.py` check a form the same way, except for the
variable they check and the shortest name they allow. Ask Towel what it would
do; `preview` changes nothing:

```bash
towel preview src/
```

```diff
Note: formatting generated code with Black (project configuration).
Would apply 1 refactoring(s).
Analysed 1 Python file (2 functions).
Would change 1 file(s):
  accounts.py: 1 refactoring(s)
    - Extract common code from register_user and register_admin
--- before/accounts.py
+++ after/accounts.py
@@ -1,16 +1,16 @@
+def __extracted_func_0(__param_0, __param_1):
+    if not __param_0.get("name"):
+        raise ValueError("name is required")
+    if len(__param_0["name"]) < __param_1:
+        raise ValueError("name is too short")
+    return save(__param_0)
+
+
 def register_user(form):
     user = dict(form)
-    if not user.get("name"):
-        raise ValueError("name is required")
-    if len(user["name"]) < 2:
-        raise ValueError("name is too short")
-    return save(user)
+    return __extracted_func_0(user, 2)
...
Input files were not changed.
```

What differed between the copies became the helper's arguments. `towel dry`
then makes the change: despite its name, it writes, and asks first (the name
is for "don't repeat yourself"). `towel rename-helpers` gives the helper and
its parameters real names; then run your tests and keep the change. The
[quick start](https://ericeallen.github.io/towel/QUICKSTART/)
does all of that in ten minutes.

## Get started

```bash
uv tool install code-towel     # or: pipx install code-towel
towel preview src/             # show what would change; writes nothing
towel dry src/ src/            # make the change in place: commit your work first
towel rename-helpers src/ --list   # the helpers to name, and their parameters
```

The output above comes from an install with Black available. The plain install
prints a different first line, saying the code is inserted unformatted; the
[`format` extra](#install) adds Black.

Giving the input path again as the output, as here, refactors the project in
place. To keep the original, give `dry` a new directory instead:
`towel dry src/ cleaned/`. A separate output path must not already exist or
overlap the input.

For naming, start in the directory `dry` wrote. After the in-place command
above, `src/` holds the call-site records. If a rename also needs to edit a
caller outside `src/`, Towel identifies it. The
[naming guide](https://ericeallen.github.io/towel/NAMING/#where-to-run-it)
shows how to apply the mapping from the project root.

## What Towel will not do

**What Towel promises.** A change Towel makes preserves the program's results,
output, exceptions and order of side effects. This holds for programs that do
not use reflection or self-instrumentation, including through code they call.
Examples include reading frames, source or line numbers with `inspect.stack()`,
logging the caller with `%(funcName)s` and rewriting functions as pytest does
when it rewrites assertions. A `warnings.warn` call Towel moves into a helper
still names the caller its `stacklevel` names, but a warning that code elsewhere
issues for its caller may name the helper. Mark functions that depend on these
behaviors with `# towel: no-extract`.

In relaxed mode, the default, the program must tolerate changes in when Python
frees objects it no longer uses. Attribute reads, indexing, comparisons,
arithmetic and truth tests must have no side effects, and repeated truth tests
must give the same answer. A module's functions, classes and imports must keep
their bindings while a helper runs. If a lambda uses only its own parameters, the
program must tolerate a change to its `__qualname__` when Towel moves it.
With `--cross-module`, code outside
the project must leave each module's builtin bindings alone, and the program
must not depend on the identity of equal literals from different modules.
`--strict` removes these relaxed-mode assumptions. A change that breaks a
program meeting these conditions is a bug.

Pytest normally rewrites assertions in test files. Running your tests
against `src/` does not require marking your application code. Use
`--exclude tests` to skip that directory, or put `# towel: no-extract` on
the `def` line of a test function whose assertions need rewriting.

[Relaxed and strict](https://ericeallen.github.io/towel/RELAXED_AND_STRICT/)
explains each assumption and when to use `--strict`.

## Install

**Release status: 2.0.2 (beta).** This README and the guides it links
describe Towel 2.0.2. Run `towel --version` to see the version you have. Versions
before 2.0 have no relaxed mode (they behave as `--strict` does), no
`--check` and no `[tool.towel]`. The
[GitHub releases page](https://github.com/ericeallen/towel/releases) lists every
published version with its release notes, and the
[compatibility policy](https://ericeallen.github.io/towel/COMPATIBILITY/#upgrades-and-support)
says what beta means for upgrades.

The PyPI package is **[`code-towel`](https://pypi.org/project/code-towel/)**;
the command is **`towel`**. The PyPI name `towel` belongs to an unrelated project,
so `pip install towel` and `uvx towel` will not install this tool.

Towel runs on Python 3.11 to 3.15. Install it as a command-line tool in an
environment of its own, with [uv](https://docs.astral.sh/uv/) or
[pipx](https://pipx.pypa.io/):

```bash
uv tool install code-towel     # or: pipx install code-towel
towel --version
towel --help
```

uv chooses a compatible Python by its own rules, which can mean 3.14 or 3.15,
and downloads one when the machine has none. On Python 3.14 and later, `--strict` leaves alone what
depends on the order Python frees objects, which CPython 3.14 changed, so it
extracts less; the default, relaxed mode, is the same on every version. If you
will use `--strict`, install on 3.13 with
`uv tool install --python 3.13 code-towel`. Without uv or pipx,
make a virtual environment with a Python in that range and install into it:

```bash
python3 --version              # must be in that range
python3 -m venv .venv && .venv/bin/pip install "code-towel>=2.0.1"
.venv/bin/towel --version
```

A bare `pip install code-towel` often fails on a system Python: Homebrew's and
Debian's Pythons refuse to install outside an environment. The version bound
selects a release with the naming and preview behavior described here and
keeps older pip versions from falling back to a withdrawn release.

Towel itself needs only the standard library. To have it format the code it
inserts and type-check the helpers it writes, install the optional tools into
the same environment:

```bash
uv tool install "code-towel[format,types]"     # or: pipx install "code-towel[format,types]"
.venv/bin/pip install "code-towel[format,types]>=2.0.1"
```

A type checker needs your project's dependencies, which an environment of
Towel's own does not have; for a typed project, run Towel in the project's
environment
([typed projects](https://ericeallen.github.io/towel/TYPING/)).

`--no-format` and `--no-types` turn either off for one run. Upgrade with
`uv tool upgrade code-towel`, `pipx upgrade code-towel` or
`.venv/bin/pip install --upgrade code-towel`, or try Towel without installing
it: `uvx --from code-towel towel --help`.

## Learn more

- [Quick start](https://ericeallen.github.io/towel/QUICKSTART/): a first refactoring, named, tested and kept.
- [Reading Towel's output](https://ericeallen.github.io/towel/GENERATED_CODE/): helpers, parameters and the occasional `lambda`.
- [Why something was left alone](https://ericeallen.github.io/towel/WHY_LEFT_ALONE/): every reason Towel gives, and what to do.
- [Using Towel on a project](https://ericeallen.github.io/towel/USING_TOWEL/): branches, scope, long runs and reviewing a large change.
- [Recipes](https://ericeallen.github.io/towel/RECIPES/): CI, pre-commit and `[tool.towel]` settings.
- [Naming helpers](https://ericeallen.github.io/towel/NAMING/) and the [command reference](https://ericeallen.github.io/towel/CLI_GUIDE/).
- [Documentation index](https://ericeallen.github.io/towel/).

## Requirements

Python 3.11 to 3.15 on a POSIX system (macOS or Linux). Applying changes needs
POSIX filesystem semantics. Parallel analysis forks worker processes, as macOS
and Linux both allow; where Python cannot fork, analysis runs on a single core.
Windows is not a supported or validated release platform.

One core is enough, and `TOWEL_WORKERS=1` limits analysis to one worker. A
module takes seconds; a large project with type checking can take an hour.
[Performance](https://ericeallen.github.io/towel/PERFORMANCE/) gives measured times
for both modes, with and without type checking.

## Contributing and security

Contributors can start with
[development setup and checks](https://github.com/ericeallen/towel/blob/v2.0.2/CONTRIBUTING.md).
Report security issues through the
[security policy](https://github.com/ericeallen/towel/blob/v2.0.2/SECURITY.md).

## License

Towel is licensed under the [Apache License 2.0](https://github.com/ericeallen/towel/blob/v2.0.2/LICENSE);
its source files carry Eric Allen copyright headers.

## Releases

The [changelog](https://github.com/ericeallen/towel/blob/v2.0.2/CHANGELOG.md)
describes the user-visible changes in this version and in each earlier one.
The [GitHub releases page](https://github.com/ericeallen/towel/releases) lists
the published versions with their release notes and artifacts, and
[PyPI](https://pypi.org/project/code-towel/#history) lists the installable
packages.
