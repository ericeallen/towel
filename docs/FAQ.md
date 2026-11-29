# Frequently asked questions

## Will Towel change my files without asking?

Not without asking. `towel preview` never writes. `towel dry` changes code only
after you answer `y`, or when you pass `--no-interactive`, and given a separate
output directory it leaves the input untouched. When there is nothing to change,
`dry` asks nothing, and a separate output directory still receives a copy of the
input:

```bash
towel preview shop/                 # show the change; write nothing
towel dry shop/ cleaned/            # write a changed copy to cleaned/
towel dry shop/ shop/               # change shop/ in place, on a branch
```

## Does Towel run my code?

Towel itself never imports or runs your code; it reads it. It does run a type
checker (mypy or Pyright) on the changed code when one is installed where
Towel runs, and a formatter (Ruff or Black) when the project uses one or its
files already match one, as you would. One exception: mypy plugins your project configures, such as
django-stubs' or pydantic's, run code your project names, as they do whenever
you run mypy. Towel itself uses no network and no AI service.

## How do I undo a run?

Work on a Git branch: `git restore .` undoes the changes to tracked files, and
`.towel-helpers.json`, which Git does not track, is yours to delete. Without
Git, write into a new directory (`towel dry src/ cleaned/`) and copy back only
what you want. If a run is interrupted while writing, give `towel recover` the
`.towel-transaction-<id>` journal it left. It puts every file back, unless you
have edited one since, in which case it keeps your edit and the journal and
names the file ([recovery](CLI_GUIDE.md#recovery-and-interrupted-writes)).

## Why did Towel leave this code alone?

A run that extracts nothing says why, in a sentence per reason. After a run that
extracted something, add `--explain` to see the similar code it declined.
If a preview would change the file, those refusal locations refer to the
staged code at the pass that declined the match.
[Why something was left alone](WHY_LEFT_ALONE.md) explains each reason and what
you can do. The most common is that a helper would not be smaller than the
copies it replaces.

## Why is there a `lambda` in the call?

The argument has to run where the original expression ran, not before the
helper starts: after a call, inside a loop, or only under a condition.
[Reading Towel's output](GENERATED_CODE.md#a-lambda-that-delays-an-argument)
shows an example.

## What are `_towel_arguments` and `_towel_owner`?

Strict mode's bookkeeping, which keeps each argument alive exactly as long as
before. You see it only with `--strict`
([relaxed and strict](RELAXED_AND_STRICT.md#what-strict-mode-writes)).

## Is relaxed mode safe for my program?

For nearly every program, yes. These are the conditions:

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

When Towel sees code that may depend on when objects are freed, such as a
`__del__` method, the run says so.
[Relaxed and strict](RELAXED_AND_STRICT.md#which-to-use) says when to use
`--strict`.

## Why are the helpers called `__extracted_func_0`?

Towel cannot know what a block means, only that it repeats.
`towel rename-helpers` renames helpers and their parameters in one step,
updating every call ([naming guide](NAMING.md)). You can write the names
yourself or ask an AI assistant to propose them.

## Why is my run slow?

Towel analyzes changed files again after each extraction. A relaxed run can
find hundreds of changes, and a typed run also checks each one. On NetworkX,
Towel 2.0 applied 793 changes in relaxed mode in 1h 41m 37s with types and
42m 19s with `--no-types`. On other projects, turning off types can change
the result. To review a first batch, target one package or pass
`--max-refactorings 10`. [Performance](PERFORMANCE.md) compares both modes.

## Can I keep only some of the changes?

Yes, with Git: `git restore` a file, or stage the hunks you want with
`git add -p` and discard the rest
([using Towel on a project](USING_TOWEL.md#keep-some-changes-and-drop-others)).

## Can Towel fail a build when there is duplicated code?

`towel preview . --check` exits 3 when it would change code, and 0 when it
would not. There is a pre-commit hook too ([recipes](RECIPES.md)).

## Can I put my options in a file?

Yes, under `[tool.towel]` in `pyproject.toml`
([project settings](RECIPES.md#project-settings)).

## Which Python versions does Towel support?

Towel runs on Python 3.11 to 3.15, on macOS and Linux. It reads code with the
interpreter it runs on, so code it should read must parse on that version. A
file that does not is skipped with a warning; with `--strict` the run stops
instead. Windows is not supported.

## My script used `--summ` and now fails. Why?

Towel 2.0 accepts only full option names, so that a future option cannot change
what an abbreviation means. Use `--summary`
([changes in 2.0](https://github.com/ericeallen/towel/blob/main/CHANGELOG.md)).

## Where do I ask a question or report a bug?

See [getting help](GETTING_HELP.md).

[Documentation index](README.md)
