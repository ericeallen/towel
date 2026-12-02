# Design decisions

[Design](README.md) · [Documentation index](../README.md)

Each entry records a decision about what Towel promises or refuses, when it
was made, what it rules out, and why. An entry is not rewritten when it is
superseded; a later entry says so. Where an entry's consequences are still
being implemented, its status line says which.

The owner's standing rule frames all of them: within the preservation
contract, a transformation that changes what a program does is unsound,
however rarely it triggers, and "rarely" is not a defence. Declining is acceptable only where no sound transformation
exists; a decline that exists only because Towel lost information of its own
is a defect to fix, not a limitation to document.

*Superseded in the default mode, as applied to when and in what order objects
are finalized, by [Relaxed mode is the default; strict mode keeps exact lifetimes](#2026-11-14-relaxed-mode-is-the-default-strict-mode-keeps-exact-lifetimes)
(2026-11-14). In force as written under `--strict`.*

**Contents by topic — selected entries**

- [Relaxed and strict modes](#2026-11-14-relaxed-mode-is-the-default-strict-mode-keeps-exact-lifetimes) · [Arguments by value](#2026-11-14-relaxed-mode-passes-arguments-by-value) · [Expression candidates](#2026-11-16-expressions-are-candidates)
- [Preservation contract](#2026-09-22-what-towel-preserves) · [Binding identity](#2026-09-23-a-name-is-its-binding-not-its-spelling)
- [Same-class helpers](#2026-09-22-a-method-helper-lives-in-the-class-that-holds-both-duplicates) · [Class design](#2026-09-22-towel-does-not-change-externally-visible-class-design)
- [Import names](#2026-09-22-import-names-come-from-the-program) · [Cross-module opt-in](#2026-09-23-cross-module-extraction-is-opt-in) · [Import refusals](#2026-09-24-an-import-problem-refuses-only-when-it-leaves-a-name-in-doubt)
- [Typed baselines](#2026-09-23-a-typed-run-compares-against-its-baseline) · [Error accounting](#2026-09-24-an-error-is-accounted-for-by-the-originals-error-where-it-stood)
- [Current reflection and instrumentation boundary](#2026-10-02-reflection-and-self-instrumentation-are-outside-the-preservation-contract) · [Earlier class-private boundary](#2026-09-26-class-private-extraction-follows-the-reflection-boundary) · [Superseded instrumentation exception](#2026-09-27-supported-body-instrumentation-is-protected-regardless-of-syntax)
- [Scoped opt-out](#2026-10-03-users-can-protect-a-function-explicitly)
- [Caller-side refinements](#2026-09-27-keep-caller-side-refinements-at-the-call-site) · [Typed performance](#2026-09-27-construction-changes-must-speed-up-typed-extraction)
- [Unreadable input](#2026-09-25-a-file-that-does-not-parse-refuses-the-run) · [Scope constraints](#2026-09-27-recover-valid-blocks-without-moving-unrelated-scope-constraints)
- [Fresh variant checks](#2026-10-06-rendered-variant-refusals-require-fresh-checker-requests)
- [Tiny helper interface cost](#2026-10-06-tiny-helpers-must-repay-their-interface-cost)
- [Complete extraction usefulness](#2026-11-08-complete-extractions-must-repay-their-generated-syntax)
- [Exact constants, thunk order and IF outputs](#2026-10-08-retained-proposals-need-source-and-lifetime-proofs)
- [Scoped facts and native warning behavior](#2026-10-10-share-immutable-facts-without-caching-admission)
- [Per-analysis source-correspondence proof (amended for 1.946)](#2026-10-18-one-analysis-may-reuse-its-source-correspondence-proof)
- [Complete preview and helper inputs](#complete-preview-and-generated-helper-inputs-september-27-2026) · [Annotation evaluation](#generated-annotations-must-not-add-evaluation-september-27-2026)
- [Release audits](#2026-09-24-every-release-is-audited-and-every-finding-becomes-a-test) · [Evidence and documentation](#2026-09-27-release-documentation-must-agree-with-its-validation-evidence)

## 2026-09-22: What Towel preserves

Every extraction changes something a program could in principle observe: a
traceback gains a frame, line numbers move, the module gains a name. So the
contract cannot be "nothing observable changes"; it has to say what is kept.

**Preserved:** return values; output; exceptions, by type and message; side
effects and their order; what importing a module does; and the names and
signatures of everything that existed before the refactoring.

**Not preserved:** stack frames and line numbers, and the existence of the new
helper names themselves.

Three consequences follow, each ruled on explicitly:

- **Objects created by moved code.** A function, lambda, generator or class
  created by moved code carries the helper's name in its `__qualname__`
  (`f1.<locals>.<lambda>` becomes `__extracted_func_0.<locals>.<lambda>`),
  which reaches output through `repr`, logging and registries; a dataclass's
  `repr` prints it. A block is declined unless every such object is provably
  only called within it, or passed only to a small set of builtins that call
  it and keep nothing (`sorted`/`min`/`max` keys, and `map`/`filter` whose
  iterator is consumed in the block).
  *Status: superseded for closed lambdas in relaxed mode from 2.0 by
  [Relaxed mode is the default; strict mode keeps exact lifetimes](#2026-11-14-relaxed-mode-is-the-default-strict-mode-keeps-exact-lifetimes).
  In force as written under `--strict`.*
- **No existing function is redirected to another.** When a duplicate is the
  whole body of an existing function, Towel used to rewrite `f2` as
  `return f1(...)`. A module-level call finds `f1` at call time, so a test
  patching `mod.f1` then changed `f2` too, and test suites patch module
  functions constantly. Both functions now call a new shared helper, so each
  existing function still depends only on itself.
- **Towel never adds anything to a class.** `A.m1(SimpleNamespace(v=10), 1)`
  runs on the original, and a helper reached through `self` breaks it; the
  owner's ruling of 2026-09-21 on `A.a(None, 3)` already said such calls
  count. Every helper is therefore a module-level function. A method's
  receiver becomes an explicit parameter, and private names are written in
  their mangled form (`self.__x` inside class `A` is `self._A__x`, which a
  module function can spell directly). Moved code that needs the class itself
  (zero-argument `super()`, `__class__`) is declined. This retires the defects
  that came from putting helpers in classes: helpers becoming `Protocol`
  members, class decorators rebuilding or wrapping the namespace, metaclass
  and `__init_subclass__` scans seeing the helper, subclasses overriding it,
  and rebound base names. Its costs: helpers stop being methods, a generic
  class's receiver needs a type variable in typed mode, and classes in
  different modules need an import where inheritance used to supply the
  helper. *Superseded the same day, before it was implemented; see "Methods
  keep method helpers" below.*

*Status: implemented in 1.772.*

*Superseded in the default mode, as applied to finalizers (a finalizer's
effect as one of the "side effects and their order"), by
[Relaxed mode is the default; strict mode keeps exact lifetimes](#2026-11-14-relaxed-mode-is-the-default-strict-mode-keeps-exact-lifetimes)
(2026-11-14). In force as written under `--strict`.*

## 2026-09-22: Methods keep method helpers

This supersedes the third consequence above. Towel keeps extracting the code
a method shares into a method reached through `self`.

The case that prompted the reversal, `A.m1(SimpleNamespace(v=10), 1)`, is a
call no checker accepts as written: mypy and pyright both reject it, because
the receiver of a method is typed as an instance of its class unless the
method declares otherwise. That places it outside the contract, which holds
for programs that are well formed. The alternative would itself have written
code no checker can verify. Private attribute access would have to move out of
the class in mangled form (`self.__x` inside `A` becomes `a._A__x`), and both
mypy and pyright reject `a._A__x` although it runs. The owner does not want
Towel to write code that cannot be type-checked under any annotations.

Method extraction is sound for well-typed programs under three conditions:

- **The receiver is an instance of the class.** This is the type every checker
  gives `self`. A method that declares another self type, such as
  `def m(self: HasV, n)` with a `Protocol`, has said that other receivers are
  allowed, and it gets no helper reached through `self`.
- **The class leaves an added function alone.** A metaclass, or an
  `__init_subclass__` anywhere in the class's hierarchy, may wrap, register or
  drop the functions a class defines. Only ones known to leave plain functions
  alone are allowed: `type`, `abc.ABCMeta`, `enum.EnumType`, `typing.Generic`.
  The class decorators, `Protocol` classes, one-line class bodies, rebound
  bases and project-wide helper names handled earlier are part of the same
  condition.
- **The moved code does not need the class itself.** Zero-argument `super()`
  and `__class__` bind to the class whose body the code is in.

Where a class cannot host, the helper is a module-level function that takes
the receiver as an ordinary parameter, as Towel already writes when no common
class exists; code using private names is then declined. A helper from
methods that never read their receiver stays a module-level function, as
ruled on 2026-09-21 for `A.a(None, 3)`, since that costs nothing.

*Status: implemented in 1.772, the receiver and metaclass
conditions included. Where a helper may be hosted is
narrowed the same day by the next entry.*

## 2026-09-22: A method helper lives in the class that holds both duplicates

This narrows the previous entry. A helper is placed in a class only when every
duplicate it replaces is a method of that one class, and it gets a
class-private name (`__extracted_func_0`, which Python stores as
`_A__extracted_func_0`). Every other shared block becomes a module-level
function that takes the receiver as a parameter. That includes blocks shared
by sibling classes, by a parent and a child, or by classes in different
modules. Towel never puts a helper into a class that did not already contain
the duplicated code.

The owner chose this over both alternatives: hosting helpers in a common
ancestor as before, and never adding anything to a class. The justification:

- **Subclasses.** A method added to a class is inherited by every subclass,
  including subclasses outside the project that Towel cannot see. A subclass
  defining the same name overrides it, and the class's own methods then call
  the subclass's version. A class-private name removes that hazard. `__h`
  defined in `A` is stored as `_A__h`, and `self.__h()` inside `A` looks up
  `_A__h`, so no subclass can override it or collide with it. With a subclass
  `B` defining its own `__h(self, n: str) -> str`, `A`'s methods still call
  `A`'s helper, and mypy `--strict` and pyright strict both accept the pair.
- **No choice of base.** Hoisting a helper into a common ancestor meant
  choosing one. The choice may not be unique under multiple inheritance. The
  base name may be bound differently where each class statement runs, which
  was a defect found in the first audit round. And the ancestor may be a
  public base class that other code subclasses. Over rich, click, packaging
  and pygments, 13 of 49 class-homed helpers had been hoisted, into exactly
  such classes: pygments' `Formatter` and `Lexer`, rich's `JupyterMixin`,
  click's `UsageError`, packaging's `BaseSpecifier`. Several went into a
  third module containing neither duplicate. Under this rule no class gains a
  method unless the code it replaces was already in that class.
- **Why not module functions everywhere.** Moving a method's code out of its
  class writes code the checkers reject, and the owner does not want Towel to
  write code that cannot be type-checked under any annotations. A private
  attribute must then be spelled mangled (`a._A__x`); that runs, but mypy and
  pyright both reject it. Strict pyright also rejects a module function
  reading a protected `receiver._cache`, as `reportPrivateUsage`. Inside the
  class, both are accepted. Zero-argument `super()` and `__class__` would be
  too, since a helper defined in the same class body binds them to the same
  class. Only a same-class method helper can extract such code at all.
  (Moved code using zero-argument `super()` is extracted only into such a
  helper, and only when the helper takes the method's own receiver: the
  guard marks it as needing the class body, and placement declines the pair
  rather than give it a module function. `__class__` without `super()` is
  passed as an argument wherever the helper goes, each site passing its own
  class; beside `super()` the helper reads its own cell.)
- **The receiver.** A method's receiver is typed as an instance of its class
  unless the method declares otherwise. `A.m1(SimpleNamespace(v=10), 1)` is
  rejected by both checkers, so it is outside the contract. A method that
  declares another self type gets no helper reached through `self`.

The conditions on the host class that remain concern only the class that
already holds the code:

- it is not a `Protocol`;
- each of its class decorators is known to keep the namespace;
- its metaclass, and any `__init_subclass__` in its hierarchy, is known to
  leave plain functions alone;
- its body is not written on its header line;
- its methods declare no self type other than the class.

The costs:

- Blocks shared across classes become module functions with an explicit
  receiver. That is sound but less idiomatic.
- Such a block is declined when it uses private names or zero-argument
  `super()`. `__class__` in it is passed as an argument, each site passing
  its own class.
- A pyright-strict project's own check will reject one that reads protected
  attributes.
- Across modules, such a block needs an import under the import rule below.
- `rename-helpers` renames a class-private helper by the key
  `path.py:Class.__helper`, and only to another class-private name.

Each fact about Python and the checkers in this entry is asserted by
`tests/test_hosting_rationale.py`. A release of either checker that changes
one fails that file and returns the decision for review.

*Status: implemented in 1.772, zero-argument `super()` in
same-class helpers included.*

## 2026-09-22: Towel does not change externally visible class design

The owner's position: changing a class's design is a judgement for an
intelligent actor, not for a mechanical transformation. That covers moving a
function into a base class, a mixin or a new class. Towel is meant to be
paired with a coding agent. Towel's part is the extraction it can prove
sound. The agent's part is to inspect each extracted function and decide
whether it belongs in a class, existing or new, and to make that change as an
ordinary edit checked by the project's tests and type checker.

The justification: where a function belongs depends on intent that is not in
the program's semantics. It depends on which classes the function serves,
whether a base class is public API that others subclass, whether a mixin is
warranted, and what the project's conventions are. A mechanical rule either
chooses arbitrarily or encodes design heuristics. When Towel chose, it put
helpers into pygments' `Formatter` and click's `UsageError`, public bases
that plugins and users subclass. An agent can weigh those things, and its
change is reviewed like any other.

The class-private helper of the previous entry is consistent with this, as
the owner confirmed: it does not affect externally visible class design. It
goes only into the class that already contains both copies of the code. It
is invisible outside that class, since Python mangles its name. It changes no
interface and no hierarchy. It is an implementation detail of that class, as
the duplicated code was. A block shared across classes stays a module
function that takes the receiver. Towel leaves the design question it raises
to the agent.

*Status: implemented. The `towel-rename` skill carries the agent's step
(its step 6), and renames class-private helpers under their class's key.*

## 2026-09-22: Import names come from the program

A module's name is not a property of its file. It depends on how the project
is installed or run, and every wrong import Towel wrote came from inventing an
answer: from packaging metadata (`src.waitress.task`, `foo.src.foo.a`), or
from the directory layout (`src.alpha.a` where `src/__init__.py` exists).
Checked against built wheels, the packaging readers named 1,039 of the
corpus's files wrongly when analysis started at a project's root, and "two
derivations must agree" failed exactly where both inventions agreed.

Towel now takes names only from the program's own imports.

Before refactoring it checks that those imports are well formed:

- every absolute import of a project module resolves to exactly one file (a
  stale `build/lib/alpha/` beside `src/alpha/`, or an installed package of the
  same name, makes `alpha` ambiguous);
- no file is reached under two names;
- no relative import climbs out of its top-level package.

Towel then writes:

- between two modules of one package, the spelling the importing file
  already uses for its neighbours, or a relative import;
- across top-level packages, an import only when the importing package
  already imports the other one, spelled as it already spells it.

`tests/` may borrow a helper from `alpha`, which it already imports; `alpha`
may never borrow one from `tests`. Anything else is declined. Packaging
metadata is no longer part of the soundness argument.

The costs, accepted:

- sibling packages that share a duplicate but never import each other get no
  shared helper;
- a directory of scripts that import nothing local gets no cross-file
  helpers;
- a project whose imports are ambiguous must exclude the stray copy first.

*Status: implemented in 1.772.*

## 2026-09-23: How the import model decides, and when a problem refuses

This refines the previous entry, which is now implemented as
`src/towel/import_model.py`. Measured against runtime oracles, the literal
rules reproduced some of the defects they were written to prevent, so the
model follows the import system's own rules:

- A built-in or frozen module cannot be shadowed by a project file of its
  name, and a regular package or module anywhere on the path beats a
  namespace directory of the same name.
- A stray `src/__init__.py` does not make `src` a package unless some import
  uses it as one.
- Only an import that actually runs attests a name. Imports under
  `TYPE_CHECKING`, inside `try`/`except ImportError`, or in a file that
  changes `sys.path` do not count.
- A package's `__main__.py` is never offered as a host, since importing it
  runs the program. Nor is a module below a directory without `__init__.py`
  inside a regular package, which setuptools' `find_packages` leaves out of
  the wheel.

**Import problems refuse the run only where they touch the code being
refactored.** Read literally, "Well-formed input" refuses every run whose
program has an import problem. Over the 141-project corpus that refuses 27
projects, almost all over files outside the code being refactored:

- a stale `build/lib/anyio` beside anyio's source;
- deliberately odd test data in sphinx's `tests/roots` and black's
  `tests/data`;
- an example importing a module that no longer exists.

Soundness does not need that. The model declines exactly the names a
problem involves, and a problem in test data cannot change how the package
being refactored is named. So a problem that involves the package being
refactored refuses the run before anything is written: anyio's stale copy
of itself must be excluded or deleted first. A problem anywhere else is
listed with its `--exclude` remedy, and the run continues. The owner chose
this as the friendliest policy that keeps soundness.

**The directory rule stays strict.** A new import may enter a directory only
where its own side already imports from it. beautifulsoup4's wheel leaves out
`bs4/tests`: without the rule, 10 of 40 sampled import pairs broke the
installed wheel, and with it none did. The price, as the share of candidate
module pairs that would otherwise have been spelled, is 44% for networkx,
31% for tornado, 27% for beautifulsoup4, 7% for sphinx, and none for
waitress, attrs or pytest. Most of it is test code borrowing across test
directories inside a package. Relaxing the rule for test code would accept
the risk that only part of a test tree ships, and the owner kept it strict.

*Status: implemented in 1.772, and refined by "An import
problem refuses only when it leaves a name in doubt" (2026-09-24).*

## 2026-09-23: Cross-module extraction stays on for the third audit

Most of the P1s the first two audit rounds found were in cross-module
extraction: import naming, cycles and import-time effects, hosts that need a
dependency or do not ship, stubs, shadowed builtins, relative imports inside
moved code, and scripts run by path. The latest is a builtin patched into
the borrower alone (`mock.patch("m.len", create=True)`), which a helper
hosted elsewhere does not see. Cross-module helpers are about 14% of the
helpers on click, rich, packaging and pygments.

The owner kept cross-module extraction on by default. The stop rule of
2026-09-22 stands: if the third from-scratch audit finds cross-module P1s,
1.772 ships with cross-module extraction off by default, behind a flag. The
builtin case is being fixed by passing the builtins that moved code reads to
a cross-module helper from each call site, so each is looked up where the
original code looked it up. *Superseded the same day; see
"Cross-module extraction is opt-in" below.*

## 2026-09-23: Cross-module extraction is opt-in

This supersedes the previous entry. Cross-module extraction is enabled only
by an explicit flag, `--cross-module` (a matching engine option for library
use). The owner's reason is the user's point of view. Someone who runs
Towel to deduplicate a package may be surprised when it starts adding
imports between their modules, and an explicit opt-in removes the surprise.
It also confines the machinery behind most of the first two rounds' P1s
(import naming, cycles and import-time effects, hosts that must ship, stubs,
shadowed and patched builtins, scripts run by path) to runs that asked for
it.

Without the flag, a helper always lives in the module whose code it
replaces, and Towel writes no import of a project module that runs. It still
adds a type-only import under `if TYPE_CHECKING:` when a helper's annotation
needs a type another module defines. The owner kept those, in a
same-day amendment to this entry, because they never run and so cannot
change behaviour, while dropping them would cost annotations their
precision. The import model spells them, built only when one is needed.
Where it cannot spell a name, the annotation leaves the name written out or
falls back, and Towel never guesses. Without the flag an import problem never
refuses a run and is not reported, since nothing that runs depends on it.

The release corpus runs with the flag on for every project, to catch bugs in
the mode that needs it most. A project may turn it off only through its
manifest entry, with the reason recorded there, and the corpus report lists
every such exception. The third from-scratch audit covers both modes. The
stop rule applies to what it probes in each; what to do about a P1 found
only with the flag on is for the owner to decide when it arises.

*Status: implemented in 1.772.*

## 2026-09-23: A helper never takes a builtin as a parameter

*The cross-module builtin policy below is superseded by the October 2
caller-side lookup decision. This entry records the earlier implementation.*

A builtin that moved code reads resolves in the namespace of the module the
code runs in. A cross-module helper therefore reads `len` in its host, while
the original read it in the borrower. The difference shows only where the
two modules' `len` can differ. It can differ if one module shadows or
rebinds the name, or if a test patches it into one module alone:
`mock.patch("pkg.exports.len", ..., create=True)` is the documented `mock`
idiom for a builtin. Passing each builtin into the helper would preserve
that, but a helper that takes `len` or `print` as a parameter would surprise
anyone reading it, and the owner ruled it out.

A cross-module pair is declined instead, wherever the program gives evidence
that a builtin its moved code reads can differ between the participating
modules. The evidence is either of two things:

- the name is shadowed or rebound in one of them, statically (a definition,
  import, assignment, `global` rebinding, or a star import that could bind
  it) or through the module's own namespace (`globals()`, `vars()`, or
  `setattr` on the module);
- the project's own code or tests patch that builtin into one of them, by
  `mock.patch` or `patch.object` (with or without `create=True`), or by
  pytest's `monkeypatch.setattr` or `setitem`.

Otherwise the helper reads the builtin in its host, as any function does,
and takes no builtin parameter. This applies only with `--cross-module`. A
helper in the module whose code it replaces reads the same namespace the
code always did.

What remains is an assumption of the opt-in mode, stated in the
limitations: code outside the project that patches a builtin into one of its
modules is not seen.

*Status: implemented in 1.772. The same
day the owner made this the default rather than a prohibition; see "A name
is its binding, not its spelling" below.*

## 2026-09-23: A name is its binding, not its spelling

*The cross-module builtin policy below is superseded by the October 2
caller-side lookup decision. This entry records the earlier implementation.*

Extraction moves code between environments, so every free variable of a
pair is a question of what it is bound to at each site and whether the
helper would see the same binding. The owner adopted this rule as the
default:

- **The same binding everywhere, the helper included.** The helper reads
  the name directly. Examples are a global of the same module, read by a
  helper in that module, and a builtin that no participating module shadows,
  rebinds or has patched.
- **Bound at each site to the corresponding thing.** This covers each
  enclosing function's own local, parameter or closure variable, and a
  module name in two different modules. The helper takes the name as an
  ordinary parameter, and each call site passes its own. This is how
  extraction treats free variables: sound, and unsurprising, since a helper
  takes the variables it uses. A parameter is evaluated at the call, while
  the original read the name where it used it, so the existing checks for
  rebinding in between (thunks, `module_data_lookup`, the closure guards)
  choose between eager, lazy and declining.
- **Bound to different kinds of thing at the two sites**, such as local at
  one and global at the other. The blocks differ at that name, and it is
  treated as any difference is: parameterized where that is safe, declined
  otherwise. A user global at one site against a local at the other is
  declined today, as `module_data_lookup`.

Builtins differ only in the second and third cases. Passing one is correct
but surprising, so by default a builtin is read directly only where it is
the builtin at every site and nothing says it may differ; otherwise the pair
is declined. A builtin at one site against a local of the same spelling at
the other (`len` in `first`, a parameter `len` in `second`) is such a
difference, and is declined.

**`--parameterize-builtins` opts out of that default.** With it, in exactly
the cases the default declines, each call site passes its own binding of the
builtin as a parameter, so behaviour is preserved. It never makes a builtin
a parameter where reading it directly is already sound. The owner asked for
it so that a user who wants those extractions can have them explicitly.

*Status: implemented in 1.772.*

## 2026-09-23: A typed run compares against its baseline

This supersedes the clean-baseline requirement of "Well-formed input".
Typed mode had refused a project unless Towel's baseline check of it was
clean. A study of 20 corpus projects in their own environments found all 17
that type-check passing their own check as their CI runs it, while Towel's
baseline was clean for 6. None of the errors Towel's baseline reported was
also reported by the project's own check. Towel checked something different:

- tests, benchmarks and docs outside the CI's targets;
- a configured pyright that no CI step runs;
- without the CI's flags or its typing dependencies.

The owner chose a **differential baseline**:

- Typed mode proceeds on a project whose baseline has errors, and rejects a
  candidate only if the check reports an error the baseline did not have.
- Errors are compared by file and message, ignoring line numbers. A message
  that embeds a line number reappears as new after a line shift, so it
  rejects rather than masks.
- The final cold confirmation compares the same way.
- A checker that cannot run at all still refuses the run.
- The run reports the pre-existing errors, and where they may hide new ones:
  an unresolved import or a missing stub turns types into `Any` downstream.

This checks strictly more than `--no-types`, the advice it replaces.

Making Towel's check agree with the project's own is recorded as a
proposal, not adopted: `docs/design/proposals/project-own-check.md`. It would
discover the check from tox, pre-commit, nox, Makefiles and workflows, and
use its targets, flags and checkers, always including the package being
refactored. On the same 20 projects it would agree exactly with the CI for
13, and the differential baseline would cover the rest.

The same day the owner confirmed that the default mode may consult the
import model for read-only questions about the program's own imports:
whether a callee is `typing.cast` or a project's own `cast`, and where an
absolutely imported base class is defined. It never prints or refuses
there, and it writes no import that runs.

*Status: implemented in 1.772, as refined on 2026-09-24.*

## 2026-09-22: Checked with the project's own checker, as configured

A candidate is verified by the checker the project configures, exactly as the
project configures it. Configured mypy plugins are loaded. Towel's worker used
to strip them as if they were settings about where to write output, but a
plugin is a type rule: without pydantic's plugin, mypy sees `Model(x=1)` as
taking `**data: Any`, and Towel accepted code the project's own mypy rejects.
Loading a plugin executes code the project's configuration names, which is
what the project's own `mypy` run does.

A configured checker or plugin that cannot run refuses the typed run, with
the checker's own error and the remedies, rather than verifying with less
than the project's check. A project that configures no checker keeps the
documented untyped behaviour.

*Status: implemented in 1.772.*

## 2026-09-22: Well-formed input

Towel requires a well-formed program before it refactors:

- every file it changes decodes in its declared encoding and parses;
- the program's imports pass the check above;
- in typed mode, the project's own checker runs as configured and its
  baseline is clean.

A file that does not parse is skipped rather than refused: it cannot run, so
nothing Towel does elsewhere can change its behaviour, and repositories often
keep deliberately invalid test data (17 of the corpus's first 52 projects
held files a checker could not build). *The premise was wrong: a file that
does not parse on Towel's Python may run on a newer one. It is superseded by
"A file that does not parse refuses the run" (2026-09-25).*

A valid file never contains a character its encoding cannot hold. Where
Towel's own rendering produced one, by printing the constant `"\u20ac"` back
as `€` into a Latin-1 file, the escape is written back inside its string
literal, and the result is kept only when it parses to the identical tree.

## 2026-09-22: When 1.772 ships

1.772 is released only after a from-scratch audit round finds no P1 in what
it probed. A P1 is a behaviour change or broken import reported as success,
or a false clean that leads to accepted output. The first round found about
twenty and the second sixteen, most in cross-module extraction. If a third
round still finds cross-module P1s, 1.772 ships with cross-module extraction
off by default behind a flag, and cross-module soundness becomes the next
release's work. The 141-project corpus then runs against the final commit.
Its recorded phases total about two hours, roughly half an hour to an hour of
wall time at four workers.

## 2026-09-24: A helper module shared by unrelated directories is a proposal

The owner suggested a way to recover cross-module duplicates that the
directory rule and the cycle and import-change checks decline. Behind a flag
of its own, the helper would go in a new module at the most specific regular
package that holds every borrower. A study of 12 corpus projects found 19,914
such duplicates recoverable, 3,831 of them between library modules. They
include the largest cross-module duplicates in sphinx's C and C++ domains
and in networkx's graph classes.

It is recorded as a proposal, `docs/design/proposals/shared-helper-module.md`, and
is not part of 1.772. A new host alone does not make it sound. Four more
things are needed:

- every directory from the common package down to each borrower must be a
  regular package;
- the new module must be shown to ship;
- test helpers must not become a shipped library module, which 949 of the
  recoverable duplicates would do;
- the new module needs its own cycle and import-change argument.

That last point matters because Towel's current checks see false cycles
through the common package's `__init__.py`, and accept only 684 of the 3,831
library cases. Building it now would reopen the audit rounds that 1.772 is
closing.

*Status: proposal; not scheduled.*

## 2026-09-24: A type-only import is not an import edge

*The runtime assumption and TYPE_CHECKING mutation exclusion below are superseded
by the October 2 immutable annotation guard decision. The original evidence
remains historical.*

The amendment that lets Towel write imports under `if TYPE_CHECKING:`
rests on their never running. Towel's cycle guard nonetheless counted them
as import edges, and so did its reckoning of what an import may load. A
type-only import that Towel wrote to make an annotation precise then
refused later extractions between the same two modules: on mistune, typed
refactorings fell from 19 to 17. That contradicted the premise, and it
traded away the precision the imports exist for. Towel's analysis of
import-time effects already treated such a body as never running.

The owner pointed out the contradiction, and the guard now follows the
premise. A body guarded by `TYPE_CHECKING` is not an import edge anywhere:
not for cycles, not for what an import may load, and not for what it
requires. The guard is recognised by binding: `typing.TYPE_CHECKING` or
`typing_extensions.TYPE_CHECKING`, however imported, or the module's own
`TYPE_CHECKING = False`, bound once and never again. Its `else` branch still
counts, and so does a guard Towel cannot resolve.

A program that sets `typing.TYPE_CHECKING = True` before importing is
outside the model. It breaks the idiom's own use for breaking cycles in
every project that relies on it. The tool once cited for doing so,
sphinx-autodoc-typehints, no longer does: version 3.13.7 has no such
option. It runs a guarded block only after its module has imported, one
statement at a time, and mocks whatever fails to import.

*Status: implemented in 1.772.*

## 2026-09-24: How a typed run compares, as implemented

Implementing the differential baseline refined the entry of 2026-09-23 in
five ways. Four of them only ever reject more than its file-and-message rule
would. The fifth applies that rule to the cold confirmation.

- **Lines count wherever they cannot have moved.** In a file no change
  touched, an error matches only one at the same line with the same
  message. In a file a change touched, a line diff aligns the two texts. An
  error on a line the change left alone must match the original's error on
  that line. Only errors on lines the change wrote are compared by message,
  against the original's errors on the lines it replaced. Under the rule as
  first written, a change that removed one existing error and added a
  different one with the same message, in the same file, passed.
- **The reference follows the written changes.** A later change therefore
  cannot spend an error that an earlier one removed.
- **Every checker is asked.** With mypy and pyright both configured, the
  combined check had stopped at the first checker that reported anything.
  Against pre-existing mypy errors, pyright was never consulted.
- **Code the checker cannot see into is not changed.** Where the original
  check leaves a name typed as `Any`, a change to that file is checked
  against `Any` and cannot fail. Such names come from an unresolved or
  untyped import, a missing stub, an untyped decorator, or an `Any` base
  class. The entry of 2026-09-23 reported such files. They are now left
  alone, named up front, and their proposals counted as not verifiable. The
  same applies to code the checker deems unreachable for the platform or
  Python version it checks, where on trio win32-only modules had been
  "verified" by a check that looked at nothing. Each checker is asked by a
  `reveal_type` probe whether it looks at the lines a change writes. The
  body of an unannotated function that mypy leaves unchecked counts as
  looked at: the project's own mypy skips it on every platform, so the
  verdict does not depend on where Towel runs.
- **The cold confirmation excuses what the original also shows cold.** An
  error that only the cold check reports is compared with a cold check of
  the original. It refuses the run only if the original's check does not
  account for it, because pyright's server and command line can disagree
  about files no change touched.

The fourth point declines where the earlier entry warned. A check against
`Any` cannot fail, so it verifies nothing. The owner was asked on
2026-09-25 whether to keep it or to refactor such files with a warning, and
raised no objection to keeping it, so it stands.

This still leaves Towel checking as the project configures its checker, not
as its CI invokes it. On idna the CI adds `--strict`, and on trio it checks
three platforms, and both then rejected output that Towel's check had
accepted. Proposal (B) addresses that gap. The fallback to an unannotated
helper, which is what failed idna's `--strict`, does not apply in a module
whose functions are all annotated: such a proposal is declined, saying the
helper would be the one unannotated function of its module.

*Status: implemented in 1.772, including the rule for
unreachable code.*

## 2026-09-24: An import problem refuses only when it leaves a name in doubt

This refines "How the import model decides, and when a problem refuses".
That entry refused a run for a problem that involves the code being
refactored, and its first implementation read "involves" too broadly.
Sphinx's test data imports a mocked `sphinx.missing_module4`. That import
flagged the name `sphinx`, so every `--cross-module` run on sphinx refused.
With the refusal set aside, all but 2 of its 3,860 cross-module pairs were
declined.

An import of a module the tree lacks says nothing about where any other
module lives. `from sphinx.missing_module4 import X` cannot make
`sphinx.util` mean something else. So the names of every other file are as
trustworthy with that import present as without it.

The owner chose one rule for root, package and sub-package runs:

- **A problem that leaves a name in doubt refuses the run.** Towel then
  cannot tell which reading of the program is real, and so cannot transform
  any of it safely. Such problems are:
  - an ambiguous name;
  - a file reachable under two names, such as a stale `build/lib` copy of
    the package;
  - a relative import that climbs out of its package;
  - a top-level module inside a package.
- **An import of a module the tree lacks refuses nothing, wherever it
  lies.** In a `--cross-module` run, the file making it is left entirely
  unchanged, reported, and never used as a host or a borrower. The run
  proceeds. A default run neither reads the import model nor refuses over
  imports, and it refactors that file within itself as before. The rule
  covers:
  - test fixtures inside a root run;
  - a package whose `__init__.py` imports a `_version.py` generated at build
    time, which a fresh clone lacks;
  - an initializer that a sub-package is imported through. Its package's
    modules still share helpers among themselves, since importing any of
    them has already run that initializer. Only importers outside the
    package lose them.

The refusal it replaces also happened to steer users away from refactoring
test fixtures (`--exclude tests/roots`). That was a coincidence: a root run
over fixtures that import cleanly refactors them anyway, and choosing the
target is the user's call.

One assumption now carries more weight, and the model's docstring states
it: a location that holds any module its name's imports need is taken to be
that name. So a project directory named like a library, and sharing just one
of its modules, would be taken for the library. The imports it cannot
satisfy would then put only their own files in doubt. The model does check
installed libraries, but only those the interpreter Towel runs in can see.
The third audit tests this case. If it fails, the fix is to put that name
in doubt, not to return to refusing whole runs.

*Status: implemented in 1.772.*

## 2026-09-24: 1.772 fixes defects, and defers widening what Towel accepts

The third audit round classified and priced every place Towel declines. Some
declines exist only because an analysis is coarser than it could be. A
nested block's variables are returned without liveness. A `getattr` marks a
whole module reflective. A block ending in `raise` is never considered.

The owner decided what goes into 1.772, and what waits:

- **In 1.772:** every P1; the cheap P2s (refusals, recovery, remedy text, a
  slowdown, observability, tests); and every documentation correction.
- **Deferred to the next release:** declines that would be recovered only
  by making the safety analysis accept code it now refuses. They are listed,
  with their measured cost, in `docs/design/proposals/decline-capabilities.md`.

Each deferred item widens what Towel accepts, and needs its own soundness
argument and an audit of its own. Adding them now would open another round
on new and riskier ground. They remain defects by the owner's standard, and
are recorded as defects, not as limitations.

*Status: decided. The deferred list is the next release's starting point.*

## 2026-09-24: Every release is audited, and every finding becomes a test

Every release gets a full from-scratch audit, run with the discipline of
1.772's rounds:
- independent auditors, each on its own dimension;
- the shipped wheel run on 3.11, 3.12 and 3.13;
- the owner's P1 and P2 standard;
- another round after any round that finds a P1.

The audit is not reserved for releases whose design changed.

What an audit finds is not left for the next audit to find again. Every
defect, and every class of defect it belongs to, becomes a cheap test in
the default suite:
- a fast unit test of the logic that failed;
- the reproducer, added as a fixture to the hostile batteries, with their
  before-and-after runtime oracle;
- where the defect is one instance of a class, a property test that
  checks the class. Examples: the cache off against the cache on; no new
  public names in any battery fixture; Towel's name analysis against
  `symtable`; Towel's reading of mypy's configuration against mypy's own.

A performance regression is guarded by a count of calls, not by a
timing. A seeded, bounded version of the semantic auditor's program
generator runs in the suite, and a longer run (`just fuzz`) is a
release-candidate step. The suite then catches the known classes on
every commit, and each audit spends its time on new ground.

*Status: adopted with 1.772. The round-3 fix branches add the tests.*

## 2026-09-24: Code under a decorator moves only if the decorator leaves bodies alone

*Historical decision: the October 2 decision below retires this allowlist and
the reflection/instrumentation protections it supplied.*

Round 3 found Towel moving code out of functions whose decorator rewrites
the body. typeguard's `@typechecked` recompiles a function from its source
with checks added, so the moved code lost its checks, and a call that had
raised `TypeCheckError` returned normally. numba's `@njit` compiles the
body, so the function stopped compiling once it called a plain Python
helper. It happened in the default mode, and typeguard's own tests caught
it.

The owner chose an allowlist over a denylist of known offenders, which is
unsound for any decorator not yet known, and over inspecting each
decorator's implementation, which is heuristic. Code may move out of a
function, or a helper be placed in it, only when every decorator that can
reach that code is known to leave the body alone. That means decorators on
the function itself, on every enclosing function and on every enclosing
class. Decorators are resolved by binding.

A decorator is known to leave the body alone in two cases:
- it is on a curated list, where each entry records the library source it
  was verified against;
- it is a project decorator that Towel can show is a plain wrapper, which
  returns the function or calls it with its own arguments and never reads
  its code or source.

Anything else declines the pair, under a reason naming the decorator. This
is the approach the hosting rule already takes for metaclasses and
`__init_subclass__`. The cost is measured before the list is settled, and
the list grows only by verified entries.

The owner has proposed a user-supplied list of trusted decorators, as an
escape hatch for a later release: `docs/design/proposals/trusted-decorators.md`.

The first measurement cost 7 of 721 refactorings across ten projects.
Three gaps of the same hazard were then closed under the same rule:
- decoration by hand;
- the machinery of the classes code moves out of;
- pytest's assertion rewriting, under `--cross-module`.

Refusing every base class outside the project cost 278 more refactorings,
most of them in `unittest.TestCase` subclasses. A verified list of
standard-library bases recovered all but 49 of the 721. Each base on the
list is read in source on 3.11 to 3.13 and re-checked by introspection in
the suite. Hosting a helper in a class and moving code out of one share
the list.

*Status: implemented in 1.772.*

## 2026-09-24: Build exclusions may put a host in doubt, but never name a module

This refines "Import names come from the program". The third audit found
`--cross-module` hosting a helper in a module the wheel leaves out, so the
installed package failed to import. A hatch `exclude` of one file did it,
and so did a setuptools `exclude` of a subpackage that a shipped module
imported lazily, inside a function. The directory rule had counted that
function-level import as evidence that the directory ships, contrary to
its own documentation.

Two remedies were measured:
- **Require import-time evidence for each host module itself.** Helpers
  imported across modules fell from 34 to 18 over 12 packages, and 84 of
  the suite's tests broke, mostly on sibling modules that nothing imports.
- **Read the build's declared exclusions**, only to put a host in doubt.
  In every corpus package target, the only modules this leaves out are
  whole test or benchmark subpackages, which the directory rule had
  already fenced off.

The second was taken. It reads the exclusions of:
- hatch, setuptools, MANIFEST.in, Poetry, PDM, uv, flit and
  scikit-build-core;
- every `.gitignore`.

It errs toward "left out". A module left out of an artifact never hosts a
helper for a module that artifact keeps, although it may still borrow from
one. It never names a module, so names still come only from the program's
imports, and the packaging readers the owner removed from naming stay
removed. The directory rule's evidence is now what it always claimed to
be: imports that run whenever their module is imported.

Two residuals remain:
- exclusions made by a `setup.py`, a build hook or an unread backend
  (meson-python, maturin), and files left untracked under setuptools-scm;
- the module that attests a directory may itself be left out.

*Status: implemented in 1.772.*

## 2026-09-24: An error is accounted for by the original's error where it stood

This supersedes the comparison described in "How a typed run compares, as
implemented". That comparison matched errors on the lines a change wrote by
message alone. The third audit showed why that is not enough: when two copies
of a block are merged into one helper, the second copy's errors are freed.
They can then hide a genuinely new error with the same message. A helper typed
`int | str`, whose `p + p` repeated two pre-existing messages, was accepted,
and the project's mypy rejected it.

An error after a change is now accounted for only in three ways:
- **On a line the change left alone:** by the original's error on that
  line, wherever the line now stands.
- **In the helper's body:** by the same message at the same statement of
  one copy of the block, each error once. The copy chosen is the one that
  leaves the fewest errors unexplained.
- **Elsewhere the change wrote, such as a call site:** by the same message
  on the lines that stretch replaced, which for a call site is its own
  copy.

Anything else is new. Where either text of a changed file is unknown, every
error in it is new. A generated property test holds the rule: every case
with a genuinely new error is rejected, and every other case is accepted.

Three related rules came with it:
- **Names the checker types as `Any`** are found by asking the checker
  what each import binds. So a configuration that silences the report,
  such as `ignore_missing_imports` or pyright's `reportMissingImports`,
  no longer hides them. A subtype question about such a type answers
  unknown.
- **A file that pyright's configuration excludes or ignores** is outside
  pyright's jurisdiction, not unreachable. Another configured checker that
  covers it settles it.
- **A file no configured checker covers** is treated like the body of an
  unannotated function: the verdict cannot depend on where Towel runs. Its
  helper takes only the annotations its sites declare, completed with
  `Any`.

*Status: implemented in 1.772.*

## 2026-09-25: Reflection over a namespace is a documented limitation, and recursion is refactored

The fourth audit found programs that change when a helper appears in a
namespace that other code enumerates:

- a loop over `vars(A)` or `dir(A)` that wraps every function of a class;
- `instrument(A)`, or typeguard's `typechecked(A)`, called on a class;
- a descriptor whose `__set_name__` wraps its owner's functions;
- a package `__init__` that wraps every function of a submodule;
- a star import without `__all__`, `hasattr`, or a module `__getattr__`,
  meeting a submodule that a new import has bound on its package.

Each is reflection: the program asks what a namespace holds, and a
refactoring adds to it. The owner ruled that this is a documented limitation,
not a defect to fix. KNOWN_LIMITATIONS names these cases. An audit finding in
this class is checked only for whether the documentation describes it; it
does not block a release. The same applies to a callee that rebinds a name
between two reads in a block, including a builtin passed under
`--parameterize-builtins`.

The September 27 instrumentation decision below refines this boundary.
Decoration by hand can use reflection, just as `@` decoration can; syntax
does not determine what Towel preserves. Explicit applications such as
`f = deco(f)` and `f = outer(inner(f))` remain within the decorator rule.

Recursive functions are refactored like any other. The owner favours a
functional style, and declining recursion would penalise it. Each helper
call adds a stack frame, so a deeply recursive function uses more stack
after extraction and may reach Python's recursion limit sooner.
KNOWN_LIMITATIONS says so.

*Status: decided; documented in 1.772.*

## 2026-11-25: Member configuration and consumer verification have different roots

A member’s nearest packaging file bounds discovery of the settings governing
its code, including the checker settings used to infer helper annotations.
The Git or Mercurial root bounds discovery in a checkout without a packaging
file. Each enclosing configured Pyright root still checks the candidate in
its own copy of the project. The same candidate can pass in the member and
break an operator in an application that imports the member’s return type.
The application’s check must see the changed source even on a member-only run.
Enclosing mypy checks likewise use their own settings and applicable CI targets.

## 2026-09-25: Round-4 refinements to the import model and the typed check

These came out of the fourth audit's fixes. Each makes Towel decline or
refuse where it had written wrong code, and none widens what it accepts.

- **A directory lacking a module the program imports of it puts its name in
  doubt.** A single location of a name is in doubt when an unguarded import
  of that name, made outside the location in a file that leaves `sys.path`
  alone, names a module the location lacks. The location's own imports are
  exempt, and so is a name the project's metadata gives the project itself.
  This is the fix the 2026-09-23 entry anticipated. A problem outside a
  package run's target still only warns, as decided then.
- **Only an import that attests locates a name or puts one in doubt.** A
  guarded import, a type-only import, and an import in a file that changes
  `sys.path` do neither. A file under two names is judged from every import
  that runs, guarded ones included, and through links of every kind.
- **pyright checks a change from every configured root that encloses it**
  within the repository, since pyright run at the outer root checks the
  member as well. Each root's copy shows the whole change.
- **A configured environment pyright cannot use refuses the typed run**,
  rather than letting pyright fall back to Towel's interpreter. This follows
  from checking exactly as the project configures its checker.
- **An out-of-place run warns about a pending journal and leaves it out of
  its stage.** It changes nothing in the project, so it does not refuse,
  which matches the documented rule that a journal blocks only a run that
  would change a file its manifest names.

*Status: implemented in 1.772.*

## 2026-09-25: Round-4 rules for substitution, scope and hosting

These came out of the fourth audit's fixes, and each only declines or
corrects what Towel wrote wrongly.

- **The instantiation check compares by binding.** A binder matches only
  its own occurrences, a free name of the helper is its module's, and a
  substituted argument that a scope of the helper would capture declines
  the call site rather than being renamed around it.
- **Moving a function's only binding of a name is declined** when the
  function's other code reads that name through the function's scope,
  unless the call assigns the name. One helper's `global` and `nonlocal`
  declarations must be the same at every site.
- **A host must import on every platform and supported Python.** What
  CPython's Availability notes place on some platforms or versions only is
  a requirement (`known_platforms.py`). A `try` that catches `ImportError`
  keeps its imports optional. A module the program imports only under a
  condition hosts only for a borrower that already loads it.
- **A borrower borrows only within its own distribution**: the nearest
  directory with `setup.py`, a `setup.cfg` with `[metadata]` or
  `[options]`, or a `pyproject.toml` with `[project]`, `[build-system]` or
  `[tool.poetry]`. A module in no distribution is exempt.
- **Each distribution's build selection is read for every setting of each
  listed backend.** It still only puts a host in doubt, and never names a
  module.
- **A new import goes after what must stay first and what runs first**:
  below a shebang, an encoding line and the leading comments, and after the
  borrower's leading statements that run code. That moving the host's own
  first import earlier can reorder its import-time reads of state another
  module patches is the documented dynamic-rebinding limitation.

*Status: implemented in 1.772.*

## 2026-09-25: 1.772 ships without a clean audit round

The stop rule (2026-09-24, "Every release is audited, and every finding
becomes a test") releases only after an audit round that finds no P1. Round
four found about 25 and all were fixed, but a fifth round did not fit in
the week's budget, so the owner chose to release 1.772 without it.

The ground for that choice was measured against 1.618. Round four's
semantic defects (lambda capture, format specs, loop targets, moved
bindings, class machinery, decorators) all reproduce on 1.618 too, so
they are old debt that 1.772 now repays, not new damage. The one regression
round four found, an import written above a shebang or an encoding line,
is fixed. Every defect found is pinned by a test, the gate passed on
3.11, 3.12 and 3.13, and the release corpus ran against the release
commit.

The fifth round is run against the next release, with the same discipline,
and the stop rule applies to it unchanged.

*Status: decided.*

## 2026-09-25: A file that does not parse refuses the run

This supersedes the premise of "Well-formed input" that a file which does
not parse cannot run. It can, on a newer Python. The fourth audit showed
the cost of skipping it. A 3.12 project's hand-applied decorator, and a
test's patch of `len` in 3.12 syntax, went unseen when Towel ran on 3.11,
and code moved anyway.

It follows the import-problem rule: refuse only where something is in doubt,
and name a remedy that works.

- **Refusal.** A file of the program that decodes but does not parse on the
  Python Towel runs on refuses the run, in every mode, before anything is
  written. The refusal names each file and the parser's message, the newest
  Python the project declares, and an `--exclude` that clears it.
- **Undecodable files.** A file that does not decode runs nowhere, and is
  left alone as before.
- **What `--exclude` means.** `--exclude` still means "leave these
  unchanged". It takes a directory or file name, matched at any depth. An
  excluded file that parses is still read as evidence by every whole-program
  scan, since a test suite left unchanged still patches what it patches.
  Only an excluded file that does not parse is taken at the user's word as no
  part of the program. An exclusion that names the target itself, or a path
  or glob, is refused with the name to pass instead.
- **Fixtures.** Towel's own fixtures in syntax newer than a supported Python
  are stored as `.pynew`, so its repository parses everywhere it runs.

*Status: implemented in 1.772.*

## 2026-09-25: A decorator's name counts every binding the program may give it

A decorator is known to leave bodies alone only when every binding the
program may give its name is known, at every module the name passes
through. Any write the namespace-writes scan finds makes the name unknown,
unless it is a top-level attribute store whose value is itself a known
decorator. `importlib.reload` needs no rule of its own, since it re-runs
only the module's own bindings. A star import makes unknown only the names
it may bind, read as it may run: a literal `__all__` together with the
module's public names, since an import cycle may run the star import before
the provider binds its `__all__`. A decoration by hand is judged at every
call along its chain, `f = outer(inner(f))` included.

*Status: implemented in 1.772.*

## 2026-09-26: Class-private extraction follows the reflection boundary

*The October 2 decision below supersedes this entry's remaining exception for
explicit body-transforming decorators; ordinary method/interface constraints
remain in force.*

A method helper stays private to the one class containing its call sites.
Its hygienic, mangled name protects it from accidental overrides; inspecting
ancestors cannot establish that property for arbitrary future subclasses.
A lookup hook logging the added lookup, or a metaclass or `__init_subclass__`
scanning, wrapping or registering the added member, observes the program's
namespace. Such reflection is already outside the preservation contract.

This supersedes the reflection-only restrictions in the September 22
method-host decision and the September 24 class-machinery extensions.
Neither an unlisted base, a subscripted project base, a metaclass nor a
class hook alone makes an extraction invalid. Remove the hosting allowlist
and the duplicate class-machinery veto in decorator analysis, rather than
memoizing those unnecessary judgments. Retain their standard-library cases
as positive extraction and compilation tests.

The boundaries that affect ordinary calls remain: same class and file,
compatible receivers, private helper naming, and no new required member of
a `Protocol`. Resolve direct Protocol bases through project reexports and
assignment aliases; a concrete class derived from a protocol is not itself
a protocol merely because of that ancestry. A computed base whose value
cannot be resolved takes a module helper instead. Explicit decorators that
compile or instrument the original body still prevent moving code out of it.
Import-time analysis still follows
bases to determine which statements can execute project code; admitting a
helper does not permit reordering those effects.

Count emitted proposals separately from candidate pairs and type-annotation
attempts. A high count of early declines or repeated annotation attempts is
not evidence of many invalid emitted proposals. Keep materialization and
type checks as final validation; preserve exact proposal discovery while
memoizing repeated pure analysis with immutable results and bounded lifetime.

*Status: implemented on the post-1.772 branch.*

## 2026-09-27: Supported body instrumentation is protected regardless of syntax

*Historical decision: superseded by the October 2 decision below. The
implementation and regression results recorded here describe this earlier
contract, not the current guarantee.*

The owner approved one preservation rule for recognized body-transforming
instrumentation: when Towel establishes that an instrumenter reaches the
original body, preserve that instrumentation whether it arrives through
`@deco`, an ordinary call, or a class-construction hook. For example,
`typechecked(method)` in a metaclass must receive the same protection as
`@typechecked` on that method. Project code recompiling a method's source
belongs to the same supported category when its flow is established.

This refines the September 25 and 26 decisions. Observations of the new
helper's name, namespace membership, lookup, stack frame or source layout
remain excluded. A metaclass, base class or lookup hook alone is not grounds
for refusal. Existing interfaces, including Protocol requirements, remain
protected. Unknown explicit decorators retain their conservative treatment.
Arbitrary dynamic instrumentation is not generally resolved: this is
explicit support for selected metaprogramming, not a claim that decorators
are nonreflective or that all reflective behavior is preserved.

Binding and argument flow matter. An unrelated call to an instrumenter is
not evidence that it transforms this class; neither is an overridden hook
that does not run. Tests must cover equivalent supported spellings and
positive examples of namespace observation and unrelated instrumentation.

*Status: implemented on the post-1.772 branch. Independent regressions cover
local bindings, argument-specific source compilation, AST rewriting, overridden
hooks and explicit `super` dispatch. The hostile metaclass fixture preserves its
assignment traces; the overridden-hook runtime control permits extraction.*

## 2026-09-27: Keep caller-side refinements at the call site

The owner requires extraction boundaries to preserve type refinements on
which remaining caller code depends. In
`if obj.cache is None: obj.cache = compute()`, both the test and assignment
matter when subsequent caller code reads `obj.cache` as nonoptional.
Moving only the assignment into a side-effecting helper loses the fact too.
Keep those statements at the call site; extract eligible computation within
or around them. Assertions establishing a caller's refinement follow the
same rule.

This is not a ban on narrowing inside helpers. A guard and all its dependent
code may move together when no refinement must survive in the caller. A
returned value assigned at the call site can also carry its precise type.
Do not discard smaller valid windows because a larger window crosses this
boundary. Filter such windows before maximal-block pairing; finding the
defect only after pairing can hide the smaller extraction entirely.

The regression suite is `tests/test_narrowing_boundaries.py`. It checks the
packaging cache-initialization defect before signature validation, successful
typed extraction inside a retained guard and assignment, movement of a whole
guarded computation, later rebinding, and sibling scopes. The existing
`test_narrowing_refusal.py` protects refinements needed by call-site thunks.
The early filter recognizes explicit None tests and operations that consume
their nonoptional result. It distinguishes an ordinary later read from such
an operation, accounts for an enclosing guard that already supplies the fact,
and keeps comprehension-local bindings separate from caller bindings.
Returning an object does not return refinements of that object's attributes.
Final checker validation remains the backstop for contexts requiring more
type information, including bare arguments/returns and arbitrary TypeGuard
calls. Broader nested-block
liveness remains separate work; a boundary filter alone does not supply it.

Parameterizing `value is None` as an independent Boolean also loses the
relationship to a separately passed `value`. Decline this construction when
explicit declarations prove the value is optional and a helper operation or
unambiguously resolved project callee needs it nonoptional. Keep the predicate
with its subject and discover smaller valid windows. A consumer accepting
None, a redundant guard on an already narrowed value, and a class thunk used
by `isinstance` are positive controls, not grounds for refusal. Unknown types
and dynamic bindings retain checker validation rather than speculative
declines. `tests/test_parameterized_narrowing.py` records these distinctions,
including the imported producer and consumer from the packaging failure.

*Status: implemented and covered by targeted regressions on the post-1.772
branch; this is not a claim of complete static narrowing analysis.*

The owner explicitly requires the intent of these tests to remain attached
to them. Their outcomes express this decision, not the latest engine output.
A failure calls for investigation; changing the expectation requires evidence
that the test misstates the decision or a separately agreed policy revision.
Record that rationale with the decision and the regression. The rule in
`CONTRIBUTING.md`, *Preserve the intent of policy regressions*, applies to
other decision-linked tests as well.

## 2026-09-27: Construction changes must speed up typed extraction

The objective is faster valid typed extractions. Rejecting an invalid shape
earlier is useful when its analysis costs less than the work it avoids.
Measure elapsed time with the actual checker enabled, prospective checker
calls, successful output, and the early analysis's own cost. Moving a check
before a proposal counter, by itself, is not a performance improvement.

Precisely distinguish candidate-pair declines, distinct emitted proposals,
signature attempts, invalid extractions and unverifiable extractions.
Accurate signatures should inform construction and avoid preventable
annotation-search retries; project validation remains a final backstop.
Keep exact valid discovery and use positive regression cases alongside
refusals. Memoization follows measured repeated inputs and observable purity,
with bounded lifetimes and immutable cached results. Do not optimize by
silently suppressing valid opportunities.

The first signature should retain a relationship between an input type and
the result, rather than writing independent unions and discovering the loss
through a rejected project check. Existing generic candidates that express
that result relationship precede the ordinary signature. A fixed result such
as `bool` does not itself motivate generic inference. The existing final
checks and fallback candidates remain available.

Treat an actual checker-reported `Any` result differently from missing type
information. In particular, mypy reveals `NotImplementedType` but treats it
as `Any` in a return statement, granting comparison methods an exception
that a generated helper does not receive. Preserve that result alternative
in the helper's first return annotation; do not erase the input types or
try unrelated generic signatures. `tests/test_signature_construction.py`
protects first-check success for these cases. The strict comparison fixture
in `test_annotation_ladder.py` consequently needs only one ordinary attempt:
the previous targeted retry rediscovered this same return alternative. Its
stopping rule for an irreparable call-site error is unchanged.


Batch distinct Pyright reveal requests for the same checker project into
one coherent revision. Keep file-specific diagnostic attribution, exclusions,
failure reporting, project revision invalidation and final consumer checking.
Tests in `tests/test_pyright_reveal_batches.py` require parity with individual
probes on both server and command-line paths; reducing exchanges at the cost
of different answers or narrower validation is a regression.


## 2026-09-27: Release documentation must agree with its validation evidence

The owner requires regression tests for documented validation results,
including the platforms tested, resources used and elapsed time. Treat the
environment, flags, concurrency, units and source revision as part of a
measurement. The 1.772 Sphinx-only rerun's 5,659.6 seconds may be rounded to
5,660 seconds or about 94 minutes; it may not be attributed to the earlier
four-project run. Host memory, VM allocation and observed process memory
are different quantities, and none alone establishes a minimum requirement.

`tests/test_release_documentation.py` compares current automation claims with
the workflow files and Python classifiers, and historical claims with the
retained release outputs in `tests/release_evidence/1.772/`. The latter
records identify operator-reported context separately from values present
in machine output. Configured CI is not evidence of a completed run. A
future configuration change must not rewrite which platforms an old release
tested; the untested Windows platform remains explicit.

Tests must also demonstrate that false counts, timings, resource allocations,
typing claims and coverage claims are rejected, while line wrapping is
irrelevant. They run offline without timing the pytest host or rerunning a
corpus. Add new evidence for a new release. Revising historical expectations
requires corroborating evidence and a recorded explanation, under the
policy-regression rule in `CONTRIBUTING.md`; do not change them merely to fit
new output or silence a failure.

## 2026-09-27: Recover valid blocks without moving unrelated scope constraints

List-valued AST fields should admit the same independently evaluable
expression differences as scalar fields. A store/delete target, pattern or
control statement is not an expression value and retains its separate rules.
Case bodies and except-star handler/finally suites are extraction sites;
patterns, guards, subgroup dispatch and cleanup remain in their caller.
These additions do not imply complete nested-block liveness analysis.

A nonlocal declaration or private name elsewhere in a function must not
exclude a block that neither uses that cell nor moves that private spelling.
Inspect the statements and exact columns being replaced, including a suffix
sharing a line with code that stays. Local-variable annotations establish
bindings but their annotation expressions do not execute; never turn a name
used only there into a runtime argument. CPython's symbol table includes such
names, so using it without removing those annotation expressions does not
prove a runtime lookup. Class annotations, nested function signatures,
assignment values and annotation targets can execute and remain protected.

`tests/test_candidate_recovery.py` and `tests/test_scope_guard_boundaries.py`
require successful useful extraction and equivalent runtime traces, alongside
negative controls for the actual hazards. An unchanged program is not a
passing substitute for their positive capability assertions.


### Complete preview and generated helper inputs (September 27, 2026)

Preview must use the same executor and options as dry, including formatting,
checker refusals, later fixed-point passes, caps and final cold validation.
A single structural analysis cannot promise what dry will apply; `--quick`
must remain explicit and labelled partial, not an upper bound. The complete
preview shows the final diff and helper inventory, with private paths mapped
back to input paths. Tests compare actual output bytes and inventories and
require no input content, mode, inode or mtime changes, including on failure.

Helper inputs are determined after expression substitution. If an attribute
name differs, its whole lookup is parameterized before visiting its receiver:
otherwise an unused child parameter can exhaust the parameter budget. A free
name captured only in the resulting caller-side thunk is not a separate
helper input. Retain nested free reads, binding operations and returned values.
This is construction of new calls, not permission to remove effectful
arguments from existing calls. The generated-parameter regressions require
useful extraction and unchanged runtime traces. Older call-mapping fixtures
now actually read the free variables whose mappings they assert.


Generated helpers introduced during the current private staged run may be
reused when the proposal proves a whole-body identity call with the same
plain positional parameters and the same module host. Keep the existing
definition and signature; normal import, binding and project type checks
still apply. Never use a helper-shaped name alone as provenance: a function
already present in the input retains its independent monkeypatch behavior.
A proposal must not turn an existing generated helper into a forwarding
layer or split two identical generated bodies merely to add another layer.
Equivalent module helpers from independent batches may instead share the
selected safe home through a module alias. Both names must be proved generated
during this run; their plain positional signatures and bodies must match, and
removing a definition must discard no evaluated defaults, decorators or
annotations. Annotations are limited here to inert strings and `None`.
The existing import-cycle and effect checks choose the home; materialization
also proves that the alias reads an earlier import of that exact module and
helper. Existing calls keep their bindings, without a forwarding call. Same-name
collisions, same-module consolidation and general consumer redirection remain
outside this bounded change. The regressions
cover three, four and eight modules, runtime effects, strict-mypy compatible
and incompatible calls, defaults, decorators, receiver and shadowing cases.

The fifth audit caught a remaining spelling-based forwarder refusal when an
input function's whole body matched another function's prefix. Provenance is
required for this refusal at every site, not just when both sites are whole
bodies. The regression compares an ordinary name with a helper-shaped input
name and requires useful extraction with unchanged runtime and monkeypatch
behavior. The older no-forwarding fixture now represents an actual private
stage with a helper absent from its original input; its assertions remain
unchanged. A reserved-looking spelling alone must not replace that setup.

The full-corpus Pyparsing run exposed an import-resolution performance defect:
`from package.module import *` was also searched as an attribute of the parent
package. Cyclic reexports then generated longer and longer impossible qualified
names. The star import's target must be a module; resolve at that module or a
descendant exported submodule, never at a shorter parent-package prefix.
Ordinary `from package import name` retains its real attribute/submodule
ambiguity. This is a correction to the search space, not a heuristic work limit
or a cache of incomplete cyclic verdicts. The regression counts filesystem
probes rather than asserting wall time, protects both ordinary and Protocol
bases, and rereads a changed dependency while reusing the caller AST. Do not
replace its bounded-work assertion with a longer timeout or relax Protocol
protection to recover speed.


### Generated annotations must not add evaluation (September 27, 2026)

The Tornado corpus run found that strict type checking accepted a generated
module-level helper whose annotation evaluated
`tornado.websocket.WebSocketHandler` while `tornado.websocket` was still
initializing. Its parent package did not yet expose that submodule, and its
classes had not been defined. Importing the output therefore raised an
`AttributeError`. Binding an annotation's root name does not prove that its
attribute path is ready or that evaluating it is inert.

The same distinction applies to operators and subscriptions: an imported
class can implement a metaclass `__or__`, and a class imported as `list` can
implement `__class_getitem__`. Copying or unquoting their annotation expressions
would introduce calls that the original program did not make. These are
effects of constructing the new helper, not merely observations of its name
or source layout. A familiar type spelling is not a proof of inert evaluation.

Where the host evaluates annotations, keep generated compound annotations
quoted as whole expressions. Retain precise checker types, including unions,
generic arguments and observed return alternatives; later signature variants
must not undo that quotation. Constructed tuple returns must apply the rule to
the complete tuple, not merely to each element: a runtime-only import can
shadow `tuple` with a class whose subscription has effects while the checker
still resolves the builtin. Quote the whole expression without nesting string
literals around its component types. Existing name-availability checks still
govern simple names. Materialization may qualify an atomic typing name through
a fresh hygienic import or an existing, uniquely bound, preceding typing import;
that rewrite relies on the import binding rather than an arbitrary attribute
spelling. A host that already defers annotations can retain its own spelling
convention. Do not add a module-wide future import: that would change
the evaluation of annotations belonging to the original program.

The regressions require useful typed extraction, a fresh-process import and
unchanged runtime effects, including existing annotation metadata evaluation.
They also preserve checker precision and source-AST immutability. String
annotations are a deliberate safety property here, not a reason to weaken
the type assertions, refuse an otherwise valid extraction, or restore bare
compound spelling merely to match an older textual expectation.


## 2026-10-02: Reflection and self-instrumentation are outside the preservation contract

The governing principle is positive: **Towel must be sound for programs that
do not use reflection or self-instrumentation**, including through code they
call. Every accepted transformation of such a program must preserve its
behavior. If the required preservation cannot be established, decline the
transformation. A counterexample within this scope is a Towel defect to fix
or refuse, not grounds for another exclusion from the guarantee. This is the
soundness requirement, not a claim that testing constitutes a proof of it.

The owner explicitly removed any check or guarantee protecting programs that
perform reflection or directly instrument their own class structure. This
supersedes the September 27 exception for supported body instrumentation and
the earlier special protections for source readers, frame inspection and body
transformers. The earlier decisions and their validation results remain a
record of the contracts and implementations tested at those dates.

Towel does not preserve observations of source, ASTs, bytecode, frames,
tracebacks, namespace membership or generated helper structure. Nor does it
preserve instrumentation that directly rewrites class or module dispatch,
or uses those observations to compile, rewrite, wrap or register functions
or classes. Applying the transformation with
`@deco`, `f = deco(f)`, an import hook, a metaclass or an executed construction
hook does not change this boundary. Recognized libraries receive no exception:
typeguard and numba body transformations, inline-snapshot's call-site source
reading and pytest's assertion rewriting are examples of excluded behavior.

This is an exclusion from the guarantee, not a requirement to detect reflection
and refuse the program. Remove the project-wide instrumentation flow, body
transformer allowlists, source-reader exceptions and reflection-only guards
and warnings, including namespace-dictionary and patch-API scans. Ordinary
lexical bindings and direct imported-module attribute assignments remain
subject to binding checks. A program using these features may receive extractions whose
reflective behavior differs; callers must decide whether those changes suit
their program.

Ordinary calls, decorators and hooks remain subject to the normal correctness
rules for behavior that does not depend on reflection or instrumentation.
Preserve ordinary evaluation order and effects, lexical binding, control flow,
receiver behavior, existing interfaces and Protocol requirements. The presence
of a decorator or hook alone is neither a promise of reflective compatibility
nor a reason to refuse extraction. Checks needed for those ordinary semantics
must be justified on that basis, rather than as a disguised reflection scan.
Source-location requirements of external type and build tools remain separate:
TypeVar, Literal and cast analysis and Babel catalog extraction still constrain
where source may move.

*Status: implemented in the October 2 follow-up. The current
[release preparation](../maintainers/PRODUCTION_READINESS.md#1792-release-preparation) links
its performance evidence and distinguishes it from earlier validation
checkpoints; final release validation remains separately required.*


## 2026-10-03: Users can protect a function explicitly

The owner holds the 1.792 release until users have a scoped escape hatch for
reflection-sensitive code. The October 2 preservation contract remains:
reflection and self-instrumentation are not automatically detected or
protected. This adds explicit user control.

A `# towel: no-extract` directive (optionally followed by whitespace and a reason) immediately after the final signature
colon protects a `def` or `async def`, including a method. The complete
definition and nested bodies remain intact. No extraction, clustered
replacement, helper reuse or insertion may bypass that protection, and
later passes must retain it. The protected function is not a helper provider.
Its source remains available for ordinary binding and type analysis.

Unmarked code remains eligible. A function marker does not freeze the whole
module or class namespace, absolute line positions, or unmarked callers and
callees. Users must protect whichever frames their code observes; a warning
or factory callee can depend on its caller's frame. Existing file/directory
exclusions provide the broader escape hatch.

In 2.0.1, a space and a reason may follow the directive. Strings remain ordinary
strings. A directive on a parameter line, above the definition or after an
inline suite produces a warning and leaves the function eligible. The [scope guide](../CLI_GUIDE.md#protect-a-function)
shows the syntax.

*Status: implemented with focused checks. Independent consumer validation and
the fresh release gates are required before the release hold can be lifted.*

## 2026-10-02: Annotation imports need an immutable false guard

This supersedes September 24's assumption that imported `TYPE_CHECKING` flags
never run and its exclusion of programs that assign `typing.TYPE_CHECKING`.
That assignment is ordinary Python. A new helper import can create a cycle
when a generated annotation import reads the changed flag.

Generated checker-only imports now use `if 0 > 1:`. Both operands are exact
integer literals: no mutable name, user operator or concurrent assignment can
change the result. Strict mypy and Pyright both accept the imported type and
reject a wrong argument using it. A literal `if False` hides the type from
Pyright; `if 1 == 0` adds strict comparison diagnostics. No checker warnings
are suppressed to obtain the chosen form.

Existing imported-flag guards keep their original behavior and are never
extended. A name they already import may still be reused in an annotation,
which adds no executable import. Runtime import and effect analyses skip only
proved immutable false guards. Uncertain conditional imports remain possible
runtime edges without attesting that their dependencies are unconditional.

*Status: implemented; focused runtime and real-checker regressions cover the
mutation counterexample and useful extraction. Final release gates remain
separately required.*

## 2026-10-02: Cross-module callables retain caller-side lookups

The absence of a project-local assignment does not prove that two modules
resolve a builtin identically. Ordinary code outside the scanned project, a
callback or another thread can rebind a module attribute. This supersedes the
September 23 policy that let cross-module helpers read bare builtins when no
such assignment was found.

By default, cross-module bare builtin reads decline, except for `__debug__`.
`--parameterize-builtins` explicitly permits caller-side lookup thunks such
as `lambda: len` and `lambda: print`. Repeated uses retain repeated lookups;
only the existing first-effect, single-use proof permits eager evaluation.
Same-module names stay bare. Other module-resolved callables receive lookup
thunks without this builtin-specific flag. A new clustered caller cannot join
an eager parameter when its binding requires deferred module lookup.

Typed thunks preserve their callable result types: for example,
`Callable[[], Callable[..., int]]` for `lambda: len`. These changes preserve
ordinary binding behavior without restoring reflection scans.

*Superseded in the default mode, for module-level functions, classes and
imports, by [Relaxed mode passes arguments by value](#2026-11-14-relaxed-mode-passes-arguments-by-value)
(2026-11-14). In force as written under `--strict`, and for builtins in both
modes.*

*Status: implemented with focused rebinding and real-mypy regressions;
final release validation remains separately required.*

## 2026-10-02: A shared helper must exist during ordinary import reentry

A module can be imported again while its body is still running. A leading
import therefore establishes that the module object exists, not that every
definition in it has executed. Likewise, importing a child does not establish
that all later imports in its package initializer have run. An ordinary call
to `importlib.import_module`, including a call in an external dependency, can
expose either situation without reflection or self-instrumentation.

New module-level helpers shared across files are defined after the preserved
header, docstring and future imports, before ordinary imports or executable
statements. Their annotations are inert strings. Type declarations retain
their dependency-safe position; a shared helper that needs those names while
executing declines sharing. Reusing an existing function cannot move that
function: its availability must instead follow from its existing position.
Same-file placement retains its existing dependency rules. Wildcard imports
that could overwrite a generated helper binding also decline sharing.

Package initializers count as present when examining a child's leading
imports. Neither those initializers nor directly imported modules are
necessarily finished, so their own imports do not count as completed.
Imports that may reach a submodule do not prove that it has loaded: `from pkg import a`
can read an ordinary value of `pkg.a` without importing `pkg.a`. Loading a
submodule for the first time can replace that value even when the submodule
contains only inert definitions. Sharing declines when it would add that
package binding or advance a later import. This uses import facts, without
scanning assignments or callees to predict future namespace changes. Later
passes retain the first-definition import boundary, including when that
definition is a generated helper.

A newly loaded top-level module, which has no parent-package binding, must
contain only literal bindings and inert definitions, with no ordinary
imports. Absence of user-code calls is insufficient: a name read or constant
arithmetic can still raise an exception. This permission does not advance
an import already written later in the borrower.

Absolute future imports require standard-library provenance because they
must precede the helper and still execute at runtime. Relative imports from
a module called `__future__` receive ordinary import and annotation treatment.

*Status: implemented with focused ordinary-import regressions; final release
gates remain separately required.*


## 2026-10-04: Literal CI mypy strict policy reaches every typed check

IDNA's pinned CI runs `mypy --strict idna`, while its project has no mypy
configuration. Checking only mypy's defaults accepted a generated helper
returning `Any`; the annotated codec methods then failed CI's
`no-any-return` check. The earlier decision to defer project-own CI command
discovery is extended for this concrete defect.

Towel reads literal unconditional mypy `--strict` commands with existing
project path targets in ordinary GitHub workflow jobs. Direct `mypy`,
`python -m mypy` (including a literal versioned interpreter), and
`uv run --frozen mypy` are supported. CLI flags and targets go through mypy's
own option parser for inference, baseline, candidate and cold confirmation.
Explicit CLI targets override configured `files`, `packages` and `modules`;
per-module rules retain their native precedence over CLI strict flags. The
annotation ladder follows that same strict policy and override precedence.
The source workflow, job, step and line are retained as policy provenance.

Conditional or computed strict declarations, custom execution contexts,
unsupported shell/YAML forms and conflicting literal policies refuse typed
verification with a diagnostic. A run spanning strict targets and files
outside those targets must be narrowed. Non-strict CI commands with other
flags keep the existing configured/default behavior: discovering their
flags, platform matrices, checker versions, dependencies and other CI tools
remains deferred by `project-own-check.md`. This reader does not execute CI
or establish full CI parity. A bounded strict-only probe retained an IDNA
core extraction; configured lint rules may still decline it. The codec
signatures that its actual strict checker rejects are refused without casts
or diagnostic suppression.

Unsupported workflow shell text is classified conservatively for this narrow
strict policy: lexical quotes and backslashes can hide a possible `mypy` or
`--strict` spelling, including inside command substitution. Recognizing those
spellings does not interpret or accept the shell construct; verification refuses
it rather than selecting weaker defaults. Standalone acceptance still requires
an exact literal command. A wholly literal `echo` or `printf` example remains
ordinary text, including singlequoted substitution examples. Consequently an
ambiguous unsupported script may be refused even when no checker would execute;
full shell/CI interpretation remains deferred.

## 2026-10-06: Caller ownership includes implicit protocols and exceptional exits

An explicit `ast.Call` is not the only way an expression can produce a resource.
A property, subscription, operator, iterator or context manager can return an
object with an observable finalizer. A name lookup may also add the caller's last
surviving reference before another callee deletes the original binding. Only a
literal constant proves that the expression's result needs no retention from
syntax alone. Newly bound opaque values are returned and rebound at the caller,
in the original local cleanup order. Iterator and manager targets are included.
This covers ordinary object lifetime, independently of the reflection exclusion.

Binding snapshots compare the actual binding nodes' source positions, including
columns, rather than walking an enclosing compound statement wholesale because
its header precedes a nested block. Later reads within the same suite count too.
The existing definite-assignment and reassignment guards still apply.

A helper that raises cannot return its newly owned values to its caller. An
outer handler or manager may continue after those helper locals are released,
while the original caller retained them. Such partial extractions are refused
until exceptional ownership transfer can be proved. A complete manager or try
statement remains eligible subject to normal binding and lifetime checks.

A returned value retained solely for lifetime has a hygienic underscore binding
when occurrence counts prove the original name has no binding or reference
outside the extracted block, including nested free references. This keeps
configured unused-binding lint rules applicable without discarding owned values.
Assignment and tuple order are unchanged; outside reads, rebindings, deletions,
parameters and global/nonlocal declarations preserve the original spelling.

*Superseded in the default mode by
[Relaxed mode is the default; strict mode keeps exact lifetimes](#2026-11-14-relaxed-mode-is-the-default-strict-mode-keeps-exact-lifetimes)
(2026-11-14), which keeps only its resource guard. In force as written under
`--strict`.*

## 2026-10-06: Tiny helpers must repay their interface cost

This historical calibration was superseded in 1.949 by the
[complete generated-syntax rule](#2026-11-08-complete-extractions-must-repay-their-generated-syntax).
The status and formula below describe the October 6 checkpoint.

**Status:** focused unit and integration controls pass; final native, artifact
and release validation of this audit follow-up are pending. This is an output-quality rule, separate from
the preservation requirement and existing forwarding-only rejections.

A physically long signature or wrapped call does not demonstrate useful shared
logic. Conversely, repeated suppliers and an unread ownership holder may be
necessary for soundness. Do not remove them by comparing initial values; assess
whether the complete abstraction is worth emitting instead.

The initial calibration applies only to a helper with at most two meaningful
straight-line statements. Ignore global/nonlocal declarations, pass and constant
expression statements, including docstrings. A helper containing branching,
loops, exception handling, nested definitions or scopes, comprehensions,
conditional expressions or boolean short-circuiting is outside this narrow
filter. Ordinary safety and forwarding checks still apply to those helpers.

Let `a` be the complete formal count, including positional-only, ordinary and
keyword-only parameters, variadic slots, any real receiver and the ownership
holder. Let `w` be the number of lambda nodes in the rendered replacement calls,
after argument-ownership rewriting,
`s` the number of sharing sites, and `m` the meaningful statement count. The
first two direct inputs are cheap. Accept this filter only when:

```text
max(0, a - 2) + ceil(w / s) <= m * (s - 1)
```

For two simple statements, five direct formals and two sites, the interface
cost is three and the shared-work budget is two: decline. With three sites the
budget is four, so this filter permits it, subject to all other guards. The
calibration runs after clustering and again at materialization. It counts
complete rendered interfaces and wrapper burden, not source line wrapping. It makes no whole-program optimality or performance claim.

The existing API `skip_trivial_helpers=False` bypasses this filter and the
optional forwarding policy; it does not disable semantic checks or unconditional
no-logic rejections. No new CLI opt-out is added. Changes to the calibration
require behavioral and useful-extraction controls, with the decision updated
alongside the implementation (`unification/profitability.py`).

## 2026-11-08: Complete extractions must repay their generated syntax

The product audit found that the two-statement filter above admitted the
README's four-statement example even though its eleven lines became eighteen.
Its cost input also retained only the final ownership call, omitting the box
assignment and deletion prefix. Version 1.949 replaces that narrow policy.

Count each AST statement, expression, argument, keyword and comprehension clause
as one syntax unit. Identifier length, source locations and physical line
wrapping do not affect the count. Estimate the original repeated work as the
helper's meaningful body cost multiplied by its number of sharing sites; ignore
global/nonlocal declarations, pass and constant expression statements when
estimating that work. Require the complete generated helper plus every complete
rendered caller replacement to have a strictly smaller cost. The helper's
signature, annotations, receiver and lifetime holder count; so do the ownership
box assignment, independent deletions, indexing and supplier wrappers at every
site. No statement-count or control-flow exemption remains.

This is an intentionally conservative selection heuristic, not a semantic
argument or an exact source-size calculation. Caller expressions substituted for
helper parameters can contain additional work that the estimate does not credit.
Soundness checks still run independently. The existing API option
`skip_trivial_helpers=False` permits small semantic transformations, and safety
fixtures use it explicitly when declining the example would make the test
vacuous. Default CLI controls must still demonstrate useful transformations.
The previous README example is a permanent decline/opt-out regression; useful
multi-site computations and before/after behavior are positive controls.

*Superseded in the default mode, where it speaks of the lifetime holder, the
ownership box and the deletions, by
[Relaxed mode is the default; strict mode keeps exact lifetimes](#2026-11-14-relaxed-mode-is-the-default-strict-mode-keeps-exact-lifetimes)
(2026-11-14): the default mode generates none of them, so they cost nothing
there, and the previous README example is a decline regression under `--strict`
only. The counting rule itself is unchanged in both modes.*

## 2026-10-06: Rendered-variant refusals require fresh checker requests

**Status:** the inner memo is removed and focused controls pass; final native,
artifact and release validation remain pending. This supersedes the proposed
configuration-context repair to that memo, not the qualified outer rehearing rule.

A refusal is reusable only when its complete checker inputs are known unchanged.
Matching source rendered by Towel, configuration and the files earlier errors
name is insufficient: a changed `.pyi` provider made a previously cached error
disappear under a fresh check. Absent providers and external stub roots likewise
belong to the source-resolution closure, not merely the known-error locations.
A configuration guard cannot repair an incomplete dependency sensor.

Remove this inner memo instead of treating that incomplete key as a certificate.
Every rendered variant submitted to project checking calls `_new_type_errors`.
The checker can still own incremental state; Towel does not equate a repeated
request with starting a fresh checker process. Final independent project
confirmation remains required.

The outer completed-proposal rehearing cache is separate: it retains only a
completed definitive refusal for the exact candidate at an unchanged full-project
revision with its supported checker/rendering/configuration context. Custom,
plugin-dependent or unknown contexts do not qualify. Installed checker tools
and support dependencies must stay immutable during the run. These prerequisites
do not certify arbitrary mutable provider roots or enable inner variant replay.
Historical performance samples retain their original identities and predate
this removal; no performance benefit or cost is claimed without a new measure.

## 2026-10-08: Retained proposals need source and lifetime proofs

Exact constant occurrences, leading-thunk ordering and fresh IF-local outputs
are useful extensions of the existing transformation rules. Each must preserve
the independent instantiation, binding, compiler-identity and ownership proofs;
none is permission to generalize arbitrary expressions or control flow.

Constant substitution uses field/index paths for individual occurrences.
Equal-value replacement is insufficient, and differing columns share a
parameter only when their complete type-and-value vectors agree. Literal pools
need original source and compiler evidence; compound pools remain intact.

The complete eligible leading-thunk prefix may reorder contiguous slots within
each positional segment before the existing inliner. Fixed arguments and the
positional-only boundary do not move. Every caller must prove an immutable
result: first-use timing alone does not justify holding an opaque temporary in
an eager parameter. Defaulted, keyword-only and variadic signatures retain
their order.

A contiguous block inside an IF-only suite may initialize fresh locals needed
by its caller. Calls stay branch-local and return all later-read and lifetime
outputs in original compiler order. Certificates bind original source, site
and suite paths, and the aligned complete output tuple receives a fresh proof.
Prior reads or bindings, captures, deletion and repeated writes remain
conservative. This does not admit loop, try, with or match ancestry, waive frame
ownership, or automatically add further nested callers to the initial pair.

Required narrowing must also survive signature construction. A checker-witnessed
nullable rejection that corresponds to the original caller's operand or
declared output obligation ends the ladder before `Any` can conceal it.
Optional-aware consumers and nullable output declarations are positive controls;
reading a guarded subject alone does not justify refusal. Arbitrary callee names
and unsupported control-flow correlations supply no proof.

*Status: implemented with API and actual CLI regressions, including both
configured checkers, errors, finalizers, identity and conservative controls.
See the October coverage in [Adversarial review](../maintainers/ADVERSARIAL_REVIEW.md#october-proposal-and-cache-regressions).
The reflection exclusion adopted October 2 is unchanged.*

*Superseded in the default mode, where it requires every caller of a leading
thunk to prove an immutable result and where it speaks of lifetime outputs, by
[Relaxed mode is the default; strict mode keeps exact lifetimes](#2026-11-14-relaxed-mode-is-the-default-strict-mode-keeps-exact-lifetimes)
(2026-11-14). In force as written under `--strict`.*

## 2026-10-10: Share immutable facts without caching admission

*Amended on 2026-10-18 by the entry and subsequent maintainer amendment below:
1.946 may reuse source correspondence within one owned immutable analysis.
The other admission and materialization obligations are unchanged.*

Repeated analysis may reuse immutable facts within a verified owner and source
lifetime. It may not reuse a verdict about a caller's mutable tree or skip the
fresh source correspondence, function identity, suite identity and aligned
output proofs that admit an extraction. Cheap local rejection may precede an
expensive source proof, and an engine-owned native-pure pair may defer that
proof until unification succeeds. Both original and aligned proofs are still
required before constructing the helper.

Scoped IF facts, compiler-literal summaries and return-read facts have separate
bounds and cleanup. Direct calls, unknown owners, warning-capable sources,
disabled memoization and unsupported source objects retain their native paths.
Only exact native strings or bytes enter the purity boundary: custom subclasses'
hash, length, encoding and callback behavior cannot become cache-key work.
Parser configuration and source bytes remain part of the relevant keys.
LRU mapping views snapshot keys so normal value promotion cannot invalidate
their own iterator.

Warning classification is a lexical proof of when parsing can be shared,
never a change to native warning policy. On CPython 3.12, raw literal text
outside a formatted-string replacement field differs from a raw format
specification, whose escapes can warn. Track each string's OP-brace depth;
quoted or literal braces do not change it. Uncertain escapes, numeric-keyword
syntax and nested nonraw strings retain native warning/error behavior.

*Status: implemented with bounded-cache, scoped-owner, mutation, fork, disabled
and native warning-policy regressions. A profile or repeated-input census is
diagnostic evidence, not a whole-production-path speedup or release approval.*

## 2026-10-18: One analysis may reuse its source-correspondence proof

From the release after 1.946, the proof that a module still corresponds to its
source (`if_binding_transfer._source_corresponds`, which admits each fresh
output from an `if` block) may be memoized within one whole analysis. The memo
is keyed on the exact inputs: the module object, its source and its exact tree.
It applies only to trees the engine owns, whose analysis never mutates them
(`memoized_per_node`; `TOWEL_CHECK_AST_IMMUTABLE` checks this), and it ends
with the analysis. It is bypassed under `memoization_disabled`, and a caller's
tree, or a call outside an analysis, is still proved afresh every time. The
other admission proofs of the 2026-10-10 entry (function identity, suite
identity and aligned outputs) are unchanged; reusing any of them needs its own
decision.

The reason is measured, not assumed. On 2026-10-18 the frozen candidate
`0b3494c` was profiled against published 1.792 (`44d7795`) on Rich
(`9d8f9a3`), with one Towel worker, on a shared macOS host running Python 3.12.
Interleaved R,F,F,R wall times were 90.5 s and 90.7 s for 1.792 and 97.4 s and
97.6 s for 1.946, which is 6.9 s or 7.6% slower, with both versions applying 15
extractions. In an unprofiled instrumented run, `_source_corresponds` was
called 1,964 times and took 10.5 s, more than the whole difference. 1,947 of
those calls (99.1%) repeated the module object, source and exact tree of an
earlier call. There were 17 distinct inputs, every call ran inside one
analysis, no tree changed between calls, and every result was true. A memo of
this shape would remove about 10 s. That would make 1.946 about 4% faster than
1.792 on Rich, an estimate that has not been measured. A byte-identical faster
serializer, which the 2026-10-10 rule allows, saved only about a quarter of the
dump time (roughly 2 s), so it does not answer the regression.

The memo is exact: under the engine's invariant that analysis never mutates its
trees, a repeated call can only return the earlier answer. It is deferred
rather than shipped because changing a correctness rule during the 1.946
release would void that release's validation freeze; 1.946 ships with the
regression documented in [RELEASE_1_946.md](../maintainers/RELEASE_1_946.md#where-the-remaining-time-goes-profiled-on-0b3494c).
When the memo is implemented, `test_scoped_repeated_admissions_reprove_actual_tree`
and `test_warmed_source_fact_never_validates_mutated_owner` change from
"reprove every call" to "reprove after a detected mutation, and outside an
analysis", and the change must leave proposals and output byte-identical on
Click, Rich, Voluptuous and Towel's own source.

*Original disposition: decided 2026-10-18 (review item 7, option a), deferred
until after 1.946.*

**Subsequent maintainer amendment:** implement the memo in 1.946, preserve
mutation protections, rerun the full Python 3.11–3.13 suites and compare generated
output with caching enabled and disabled. The implementation explicitly registers
only the pipeline's owned module/source pairs for one analysis. Caller-owned
trees retain every existing mutation refusal. With immutability checking enabled,
a changed warmed owner raises an error; source/parser changes cannot borrow the
old proof. Materialization explicitly disables proof reuse, even inside an active
analysis. Function identity, suite identity and aligned-output proofs are unchanged.
Existing caller-mutation tests are retained unchanged; new tests cover scoped reuse,
source/configuration boundaries, diagnostics, cleanup and independent verification.
This amendment supersedes the deferral, not the other correctness obligations.
The estimated speedup above remains unmeasured.


## 2026-10-19: Definition-time builtin mappings belong to the original caller

Ordinary replacement of module-level ``__builtins__`` can cause functions in
one module to capture different mappings. Moving a read into a helper can change
its value or raise ``NameError``. A caller-side lookup lambda created later can
capture another mapping too; ``--parameterize-builtins`` cannot repair that
identity change.

When the module's mapping may be replaced, conservatively decline every explicit
read that can fall back from globals to it. This includes arbitrary custom
mapping keys and currently module-bound names, which can fall back after
deletion. Also decline implicit imports and class construction: they read
``__import__`` and ``__build_class__`` directly from the captured mapping,
regardless of same-spelled locals. CPython 3.13.7 implements these paths in
[`LOAD_GLOBAL`](https://github.com/python/cpython/blob/v3.13.7/Python/bytecodes.c#L1355-L1385),
[`LOAD_BUILD_CLASS`](https://github.com/python/cpython/blob/v3.13.7/Python/bytecodes.c#L1106-L1113)
and [`import_name`](https://github.com/python/cpython/blob/v3.13.7/Python/ceval.c#L2547-L2580).
The guard models mapping dependencies, not a closed list of standard builtins.

Possible replacement includes explicit/conditional bindings, a nested scope's
``global __builtins__``, and wildcard imports. A provider's explicit ``__all__``
can export ``__builtins__``; this is ordinary interface behavior within the
preservation contract. Do not assume underscore-prefixed names are excluded
or execute a provider to prove its exports. Module binding facts include
callable defaults and annotation expressions in the definition's enclosing
scope, including positional/keyword-only defaults of ``def``, ``async def``
and nested lambda expressions. This uses the shared collector, not another cache.

Also treat any ordinary AST attribute store/deletion whose attribute is
``__builtins__`` as a possible replacement of any module's mapping. A receiver
can pass through ordinary calls and aliases, including ``configure(target)``;
this rule deliberately does not try to prove its identity harmless. Circular
imports can expose a module before its functions are defined, so scanning only
the participating module is insufficient. Take one fresh project-wide hazard
boolean per analysis, before workers start. Excluded runnable files still
contribute. Unreadable files/directories or exceeding the file limit yield a
hazard, not an absence proof. Retain existing unparsed-program refusals and the
exception for excluded files that cannot parse here. The source-local predicate
also records this attribute-write fact. Do not extend the scan to reflective
namespace operations or retain ASTs in the project-wide boolean.

Classify dependencies in the frame that evaluates them. Defaults and eager
annotations run in the enclosing frame. Nested function/lambda bodies capture
the module-current mapping when created; do not flatten those bodies into the
original caller's read set. A generator expression evaluates only its outer
iterable in that caller frame. Cover list/set/dict comprehension bodies
conservatively for Python 3.12+ inlining even on a Python 3.11 host. Include
receiver/index reads of attribute/subscript assignment targets, including
comprehension targets.

Apply the same rule to original pair sites and additional clustered sites,
before constructing helper parameters or lookup lambdas. Do not evaluate names
into new defaults or extend reflection scans. Explicit lexical locals,
parameters and cells, compiler-constant ``__debug__``, and blocks without
captured-mapping dependencies retain useful extraction under the other guards.
Mutating a shared mapping is distinct from replacing it. Existing opt-in lookup
thunks keep their timing and behavior for other cases.

*Status: implemented with fresh-process mapping-replacement, wildcard-provider,
shared-mutation, method, cross-module, CLI and fixed-point regressions. Final
integrated gates remain separately required.*

## 2026-11-14: Relaxed mode is the default; strict mode keeps exact lifetimes

A user-perspective audit of 1.949 found that the rules protecting object
lifetimes decide what a first run looks like. The quick start's own result has
callers of the form `_towel_arguments = [(amount,)]`, `del amount`,
`return helper(…, _towel_arguments.pop())`, and the same rules decline most
blocks short of a whole function body as `owned_binding_frame_boundary`. The
owner read the audit and decided: "I want a relaxed mode and it should be the
default. I think we went too far with strictness. I agree with your audit's
findings. I want this to be usable and pleasant."

Towel therefore has two modes.

- **Relaxed mode** is the default.
- **Strict mode** is 1.949's behaviour, exactly: every guarantee, refusal and
  generated form of the entries below as they were written. It is selected by
  `--strict` on `towel dry` and `towel preview`, and by `strict=True` on
  `UnificationRefactorEngine`. The JSON result names the mode that ran.

**What relaxed mode preserves.** What a program computes and does: return
values, output, exceptions, and the order of the side effects its calls
perform.

**What relaxed mode assumes.** Strict mode withdraws every assumption listed
here.

1. **Finalization.** The program does not depend on when or in what order
   objects are finalized once it has stopped using them. The Python language
   reference leaves that to the implementation: "An implementation is allowed
   to postpone garbage collection or omit it altogether". CPython makes it
   deterministic, and strict mode preserves what CPython does.

   CPython itself changed it between two minor versions. Measured on
   2026-11-15 with a class that prints in `__del__`, for
   `def f(a, b): local1 = Noisy(); local2 = Noisy(); return 1` called with two
   temporaries: CPython 3.11.14, 3.12.12 and 3.13.7 release
   `a, b, local1, local2` as the frame exits; CPython 3.14.7 and 3.15.2
   release `local2, local1, b, a`. Strict mode's exactness is therefore stated
   for CPython 3.11 to 3.13, the versions its proofs were written against. On
   3.14 and later strict mode declines an extraction whose proof assumes the
   earlier order, and one predicate in `unification/argument_ownership.py`
   answers whether the running interpreter's release order is certified.
   Relaxed mode promises no release order and is the same on every version.
2. **Plain values.** Reading an attribute, subscripting, comparing and
   arithmetic on the program's objects have no side effects. They can still
   fail, and where one fails is preserved. Nor has testing a value's truth
   (`__bool__`, or `__len__` used as truth), which also gives the same answer
   twice: where `if a and b:` becomes `if helper(a, b):` and the helper is
   `return a and b`, the helper tests `a` and, when `a` decided, the `if`
   tests the value it got back a second time (extended to truth tests on
   2026-11-16, for
   [expression candidates](#2026-11-16-expressions-are-candidates)).
3. **Stable module names.** A function, class or module bound at module
   level is not rebound while a helper runs.

The second and third assumptions came with the owner's rule for arguments,
given with the first: "relaxed mode should avoid eta expansion of arguments
except in cases where it is clearly necessary (if there even are such
cases)." What follows from them is in
[Relaxed mode passes arguments by value](#2026-11-14-relaxed-mode-passes-arguments-by-value).

2. **Closed lambda metadata.** From 2.0 a lambda whose body reads only its own
   bindings may escape an extracted block when its parameter names are kept.
   Its values, defaults and keyword calls are preserved; its `__qualname__`
   changes to name the helper that now creates it. Relaxed mode assumes a
   program does not depend on that metadata. Strict mode keeps 1.949's
   `created_object_escapes` refusal for these lambdas.

**What follows from the first assumption.** In relaxed mode:

- A caller calls its helper directly. There is no ownership transfer: no
  `_towel_arguments` box, no `del`, no `_towel_owner` parameter, and no
  `owned_binding_frame_boundary` or `ownership_parameter_budget` refusal. With
  `f(Noisy("argument"))` and a body that binds `y = Noisy("local")`, the
  original finalizes the argument and then the local as `f` returns; the
  relaxed helper's frame finalizes the local first.
- A helper returns only the names later code reads. No name is returned solely
  to keep its object alive, so there is no `_towel_keep_*` binding, and a
  block is not refused as `conditionally_bound_return` for a name nothing
  reads again, or as `owned_binding_exception_boundary`. A `handle =
  Noisy("handle")` that nothing reads after the block is finalized when the
  helper returns, not when the function does.
- Returned names are not checked against the original frame's release order;
  they are returned in the order the block first assigns them.
- An argument the helper evaluates first, once and on every path is passed by
  value whatever its result, not only when the result is an immutable literal.

**The resource guard.** One part of object lifetime is not left to the
implementation: an object lives while it is reachable. Where a block binds a
local that the original kept reachable until the function returned, relaxed
mode lets the helper's return release it. That is a change the language
permits a program to observe only through a finalizer, and for nearly every
object the first assumption covers it. It does not cover an object whose
finalizer destroys something the program can still reach another way:

```python
tmp = tempfile.TemporaryDirectory()
path = os.path.join(tmp.name, "report.txt")
# ... end of the duplicated block ...
os.listdir(tmp.name)  # or any later use of `path`
```

A plain helper returning `path` would delete the directory on its return,
before the caller lists it. For each recognized constructor call, relaxed mode
therefore applies one of three rules:

- A call managed by a `with` statement wholly inside the block needs no extra
  retention: that statement still controls cleanup.
- A result bound directly to a local that is never rebound, deleted or augmented
  afterwards is returned under that same name (`tmp, path = helper(…)`). The
  stability check includes later statements in the containing function, so
  extracting a shorter prefix cannot lose an alias before a later rebinding.
  Calls inside loops, including loops enclosing the block and comprehensions
  with assignment expressions, are refused: textual order does not prove
  stability across iterations. This applies to weak referents too.
- Otherwise the block is declined as `resource_lifetime_unproven`, with a plain
  explanation suggesting a `with` statement or `--strict`. This includes
  containers, attributes, subscripts, unpacking, conditional expressions,
  results passed into another call, and objects retained only by an alias of
  a rebound direct target. A resource inside a `try` or `with` left in the
  caller is also refused, because an exceptional exit cannot return it.

Later extraction passes leave calls to generated resource-owning helpers in
place: their returned owners must not disappear inside another helper. An
imported generated helper is also left in place when its body is unavailable
to this guard. Ordinary factories remain outside the constructor list.

The list comprises `tempfile.TemporaryDirectory`, `NamedTemporaryFile`,
`TemporaryFile` and `SpooledTemporaryFile`; `multiprocessing.Pool` (including
its defining module `multiprocessing.pool.Pool`) and
`multiprocessing.pool.ThreadPool`; `tkinter.PhotoImage` and `BitmapImage`;
`mmap.mmap`; `weakref.finalize`; builtin `open`, `io.open`, `io.FileIO`,
`os.fdopen`, `socket.socket`, `socket.socketpair` and `socket.create_connection`. Files and sockets qualify because descriptors and locks can
be observed without holding the owning object. Import aliases are resolved
in their lexical scope, including re-exports through project modules; a
shadowing local or parameter is not that import.
The list and its criterion are in `unification/resource_guard.py`.

A weak reference is the other way a program reaches an object it no longer
names: `watcher = weakref.ref(target)` in the block, `watcher() is not None`
after it. The original answers true until the function returns; a helper that
returned only `watcher` would answer false. A local passed directly to
`weakref.ref`, `weakref.proxy`, `weakref.WeakMethod` or `weakref.finalize` is
kept by the same stable-name rule (for `WeakMethod`, the receiver of the
bound method). A mapping passed directly to `weakref.WeakValueDictionary`
is retained by this rule too, to hold its initial values strongly. Rebinding or an unrecognized ownership shape declines the
block instead of returning a name that no longer owns the object.

The guard is a list of known constructors, not a proof of resource ownership.
It reads syntax only. A program that keeps some other resource alive only
through a local it never reads again, obtains one through an unrecognized
factory (including a constructor passed through a parameter default,
`functools.partial`, or a tuple-unpacked copy), or registers one in a `WeakSet`, a `WeakKeyDictionary`, or a weak dictionary
filled after construction needs
`--strict`, or better a `with` statement or an explicit reference.

**What this supersedes.** In the default mode this entry supersedes, and under
`--strict` it leaves in force as written:

- the owner's standing rule at the head of this file, as applied to
  finalization;
- ["What Towel preserves"](#2026-09-22-what-towel-preserves) (2026-09-22), as
  applied to finalizers;
- ["Caller ownership includes implicit protocols and exceptional exits"](#2026-10-06-caller-ownership-includes-implicit-protocols-and-exceptional-exits)
  (2026-10-06), of which the resource guard is what remains;
- ["Complete extractions must repay their generated syntax"](#2026-11-08-complete-extractions-must-repay-their-generated-syntax)
  (2026-11-08), where it speaks of holders, the box and deletions;
- ["Retained proposals need source and lifetime proofs"](#2026-10-08-retained-proposals-need-source-and-lifetime-proofs)
  (2026-10-08), where it requires an immutable result of a leading thunk and
  speaks of lifetime outputs;
- the sentence of [the 2026-10-08 proposal review](proposals/REVIEW_2026-10-08.md)
  ruling out "a flag whose purpose is to bypass these obligations". The flag
  now exists with the opposite sense: `--strict` restores the obligations, and
  the default does without those that rest on finalization alone.

The first assumption changes nothing else in those entries. In particular it
keeps the reflection boundary of 2026-10-02.

*Status: implemented for 2.0. Strict mode is pinned by the tests and goldens
that shipped with 1.949, which run it unchanged; relaxed mode by its own
tests, the audit's scenario cases and a relaxed pass over the hostile
batteries, whose only differences are twelve fixtures that record when a
`__del__` runs.*

## 2026-11-14: Relaxed mode passes arguments by value

Where two blocks differ in an expression, the helper takes a parameter and
each call passes its own expression. Through 1.949 the expression was passed
as itself only if it was a constant, a name the call site was sure to
resolve, a tuple of those, or a sign on a constant. Anything else was wrapped
in a zero-argument `lambda:` at every site, and the helper called it where the
block had evaluated the expression. The audit's reviewers would not merge the
results: `lambda: parse_user`, `lambda: IsStr`, `lambda: "Point"`,
`lambda: 'pybabel init …' + lang`. The owner decided: "relaxed mode should
avoid eta expansion of arguments except in cases where it is clearly necessary
(if there even are such cases)."

Such cases exist. A thunk is the only way to keep a call inside a loop running
once per iteration, to keep `box.width` under `if box:` from being read when
`box` is `None`, and to read `account.balance` after `account.settle()`, not
before. The rule below passes everything else by value. It rests on the second
and third assumptions of
[Relaxed mode is the default; strict mode keeps exact lifetimes](#2026-11-14-relaxed-mode-is-the-default-strict-mode-keeps-exact-lifetimes),
and strict mode withdraws both.

**Passed by value, in relaxed mode.** A differing expression is passed as
itself when one of these holds for it at every call site.

1. *It gives the same value wherever it is evaluated, and cannot fail or warn.* A
   constant, a definitely bound frame-private local, a stable module function,
   class or import (the third assumption), or a tuple of eligible values.
   Unary `not` qualifies on any literal constant, unary `+` and `-` on
   `int`, `float` and `complex` literals, and `~` on `int` literals.
   These numeric types are exact. A boolean qualifies only for `not`,
   since `~True` can warn. An enclosing binding or a local captured in a
   closure can change before its original use. An ordinary builtin can change too.
   A module-level name qualifies when the module's own code agrees with the
   assumption: every statement binding it is a `def`, a `class` or an import,
   one of them stands at the top level outside any branch or `try`, nothing
   deletes it, and no function declares it `global`. Module data (`LIMIT = 3`,
   or `json = None` in an `except ImportError`) does not qualify. A name
   defined below the function that reads it qualifies only if nothing stands
   between them that can run the function before the name exists: no call,
   and no definition whose decorators, defaults or annotations call
   something, and no class with decorators, keywords, a base that may define
   `__init_subclass__`, or an attribute whose value may define
   `__set_name__`. An import counts as code that runs: through a circular
   import, the imported module may call the function before the name exists.
   What stands between them includes the rest of every statement that
   encloses the function: the statements after it in its class body, `if`
   branch or `case`, the creation of each enclosing class, and the
   decorators of the function and of each definition around it. Inside a
   loop, `try` or `with` only names bound above the enclosing top-level
   statement qualify.
2. *The helper evaluates it exactly once on every path, and nothing it does
   before could change its value or fail.* Passing by value moves the
   expression to the call, ahead of every step the helper takes before it,
   so each step must preserve its dependencies and exception order. The
   prefix can read a parameter, a private local it has already bound, or a
   stable module name admitted at every site. A first store to a private
   local qualifies. A store to an existing local may run a finalizer.
   A global, nonlocal, attribute or subscript store ends the prefix, including
   a global or nonlocal assignment in a walrus expression. Displays and
   branches with identity tests qualify when each step meets the same rule.
   The expression may itself call something, read attributes and
   subscripts, and fail; it is then evaluated at the call exactly where the
   block would have evaluated it first, and two such expressions keep the
   block's order. Every name it reads must qualify under rule 1 at its site
   and retain its binding across the prefix. Anything that can fail ends the
   prefix, whatever the second assumption says: a plain value has no side
   effects, but it can raise, and the exception a program raises, and when,
   must not change. So an attribute read, a subscript, an operator, a
   comparison, formatting a value (an f-string field runs `__format__`, and
   through it `__str__` or `__repr__`), hashing a key that is not a constant
   (`__hash__`), and iterating (`__iter__`) all end it. So does entering a
   `try`: raised at the call, what the expression raises (a property raising
   `OSError`) would escape a handler that caught it in the block. And so does
   the lookup of the method a call is an argument of: in
   `db.paginate(current_user.following_posts(), …)` the lookup of
   `db.paginate` comes first and may fail, so the inner call keeps its
   lambda.
3. *It is a list or dict display of constants and the helper evaluates it at
   most once per call.* `[0.0, 0.0]` makes a new object each time it runs, and
   so does a call. This rests on the first assumption, and strict mode keeps
   the lambda: what the block adds to the list (`consume([0])` appending an
   object with a finalizer) would otherwise live until the helper returns.

A concatenation such as `'pybabel init -l ' + lang` meets the same test as
any other expression and has no rule of its own: it can fail (`TypeError`
when `lang` is `None`), so it keeps its lambda where the block evaluates it
after a call, under `and`, `or` or a condition, or in a loop. The audit's
microblog example is such a case: the block runs the extract command and
may raise before it builds the string.

**A lambda is kept** where none of those holds, which is where it is
necessary: the expression contains a call, `await` or `yield` that would
otherwise run before something the block does first, more than once, or on a
path that skipped it; or it can fail (an attribute read, a subscript, a
division) and would be evaluated on a path that skipped it, a different number
of times, or outside a handler that could catch the failure; or what the block
does before reading it could change its value.

A parameter has one kind for all its sites. If one site needs a lambda, the
others pass lambdas too, and `lambda: "Point"` remains possible beside a site
that needs `lambda: shape.kind`.

**A differing callee** is an argument like any other. `parse_user` against
`parse_product` passes the function (`helper(parse_user, path)`);
`client.get_profile(…)` against `client.get_preferences(…)` passes the bound
method where rule 2 allows it and `lambda: client.get_profile` otherwise, which
the helper calls as `__param_0()(user_id)`. Relaxed mode never generates
`lambda *args, **kwargs: f(*args, **kwargs)` and never declines a pair as
`forwarded_callee`; strict mode does both as before.

**A function of names the block binds**, in both modes. Where the differing
expression reads a variable that exists only inside the block (a loop
variable, a local the block assigns, a comprehension's target), no argument
evaluated at the call can stand for it. Through 1.949 such blocks were declined
as `unification_failed`. The parameter is now a function of those names:
`item.weight_kg` against `item.volume_l` in a loop passes
`lambda item: item.weight_kg`, and the helper calls `__param_0(item)` where the
block read the attribute; an argument-less method call is taken whole
(`lambda value: value.strip()`). The function is called where the expression
was evaluated and as often, so this is not a matter of the mode; it rests on
the instantiation check like every other parameter. It is declined when the
function could not take every block-bound name the expression reads, and
when the expression does not read those names first and on every path:
`value if flag else 0` reads `value` only when `flag` is true, and a function
called as `__param_0(value)` would read it, unbound, when `flag` is false.

**What relaxed mode gives up here, exactly.**

- *A module function replaced while a helper runs.* If the block calls
  something that rebinds `plain` in its own module (through `sys.modules`,
  `setattr`, or a patch applied from another module) and then calls `plain`,
  the original calls the replacement and the helper calls the function it was
  passed. `tests/test_by_value_arguments.py` pins this by its counterexample.

A program that depends on any of these needs `--strict`.

**What this supersedes in the default mode**, and leaves in force under
`--strict`:
["Cross-module callables retain caller-side lookups"](#2026-10-02-cross-module-callables-retain-caller-side-lookups)
(2026-10-02) for functions, classes and imports (builtins are not affected);
["Retained proposals need source and lifetime proofs"](#2026-10-08-retained-proposals-need-source-and-lifetime-proofs)
(2026-10-08), where it lets only a leading thunk be evaluated at the call; and
the `forwarded_callee` decline of [the dethunking proposal](proposals/dethunking.md),
item 2.

*Status: implemented for 2.0, with `tests/test_by_value_arguments.py`: the
audit's cases 06, 07, 21, 24 and 42, the shapes it quoted from microblog,
csvkit and dirty-equals, and hostile programs run before and after in both
modes.*

## 2026-11-16: A block that awaits becomes an async helper that each site awaits

Through 1.949 a block holding `await`, `async for`, `async with` or an async
comprehension was declined as `frame_sensitive_block`, with `yield`. The
design record had already found the refusal over-broad: "An `async def` helper
awaited at each site would be sound", for 904 of 1,168 such pairs on anyio,
httpcore and starlette ([decline capabilities](proposals/decline-capabilities.md)).
The user-perspective audit of 1.949 met it in its two async scenarios.

Since 2.0, in both modes, such a block is extracted into an `async def` helper,
and each site awaits it: `response = await helper(…)`, `return await
helper(…)`, or `await helper(…)` alone. A method helper is an `async def`
method awaited as `await self.helper(…)`.

**Why this preserves behaviour.** Awaiting a coroutine runs it in the task
that awaits it, at once and without a scheduling point of its own: control
reaches the event loop only where the helper's body suspends, and its body is
the block. So the task suspends at the same `await`s, in the same order, with
nothing in between. Everything delivered to a task is delivered at the `await`
where it is suspended, which is now inside the helper: a cancellation, a
timeout from `asyncio.timeout` or a cancel scope entered outside the block
(they cancel the task), and an exception thrown in by `throw()`. It is raised
there, runs the `finally` and handlers the block holds, which moved with it,
and crosses the helper's boundary into the caller's handlers as any exception
leaves a function, with the two exceptions below, which a coroutine's boundary
changes. `asyncio.current_task()` is the same task, the context
variables are the same context (an awaited coroutine runs in its awaiter's
context), and a task group or timeout entered outside the block is entered
around the call. Strict mode's lifetimes hold as well: a coroutine's frame
releases its locals when the coroutine returns, in the order a function's
frame does (measured on 2026-11-16 on CPython 3.11, 3.12 and 3.13: arguments,
then locals, for both), and the coroutine itself is released as the `await`
completes. Strict mode's certificate for handing a whole body's arguments over
to its helper is written for a plain `def` only, so a whole coroutine body it
would certify as a function is declined there as
`owned_binding_frame_boundary`; every other pair is judged as its synchronous
twin is.

**What is outside the contract.** What changes is one more frame: on the
stack `sys._getframe()` and `inspect.stack()` walk, in a traceback, and in the
coroutine chain `Task.get_stack()` and `cr_await` expose. Reading those is
reflection, outside the contract as it is for every helper.

**What is checked, what is refused.**

- A candidate is a run of whole statements of one suite, so an `async with`
  or `async for` is either wholly inside the block, with its enter and exit,
  or wholly around it. Duplicates that straddle one, from inside its body to
  after it, form no candidate.
- An expression that awaits is never made a parameter: a `lambda:` cannot
  hold `await`, and passing it by value would move the suspension to the call.
  Such a pair is `unification_failed`.
- No call is written as `return await helper(…)` in an async generator, where
  `return` takes no value; a block that returns from one is
  `frame_sensitive_block`.
- **Exceptions a coroutine's boundary changes.** A `StopIteration` that
  leaves a coroutine becomes `RuntimeError("coroutine raised StopIteration")`
  (PEP 479). In the original it reached the function's own handlers as
  itself, and became a `RuntimeError` only at the function's boundary. Any
  call, attribute or operator can let one out of the block (`next(items)` on
  an empty iterator is enough), and Towel does not try to show that the block
  cannot. So a block that awaits is declined, as
  `coroutine_exception_boundary`, where its function would see the
  exception's type: under a `try` whose handler may catch `StopIteration` or
  `RuntimeError`, under a `with` or `async with`, whose exit receives it, or
  in an async generator, whose boundary words the `RuntimeError` differently.
  A handler is known not to catch them only when it names builtin exception
  classes that the module never rebinds, or classes the module defines with
  an undecorated `class` statement, which can never be a base of a builtin
  exception. Second, a `GeneratorExit` that `close()` delivers at an `await`
  inside the helper is raised again in the caller once the helper returns
  (PEP 380), even where the block stopped it and went on; a block is
  declined for the same reason where, inside it, an `await` stands under a
  handler that may catch `GeneratorExit`, a `finally` that may return,
  break, continue or suspend, or a `with` or `async with`. A
  `StopAsyncIteration`, and a `GeneratorExit` the block raises itself, leave
  a coroutine unchanged (measured on CPython 3.13). The independent review of
  this lane found the first of these on 2026-11-16.
- **Generators stay refused.** A block holding `yield` or `yield from` is
  declined with its own reason, `generator_block`: as a helper of its own it
  would be a separate generator, and sharing it would need `yield from` with
  every value sent, thrown and returned forwarded, which Towel does not write.

*Status: implemented for 2.0, with `tests/test_async_helpers.py`: the audit's
scenarios 27 and 28, and hostile programs run before and after in both modes
(a cancellation delivered inside the helper, an exception crossing its
boundary, a timeout and a task group entered outside the block, the running
task's identity, an awaiting body strict mode leaves alone, duplicates straddling an
`async with`, an awaiting difference, an async generator's early
`return`, and the exceptions a coroutine's boundary changes).*

## 2026-11-16: Relaxed mode reads a module both modules import alike

With `--cross-module`, a helper in one module replaces code in another, and a
name the code read in its own module is read in the host's. Through 1.949 every
such module name became a parameter (a `lambda: re` in strict mode, `re` itself
in relaxed mode since [Relaxed mode passes arguments by value](#2026-11-14-relaxed-mode-passes-arguments-by-value)).
A function copied character for character into two modules that each begin
`import re` came out as `helper(…, re)`, which no reviewer would merge.

In relaxed mode a name that every participating module binds only by one and
the same absolute import (`import re` in each, or `import os.path as osp` in
each) is read bare in the helper; the host already holds the import. What
each import binds is compared, not its spelling: `import os.path` binds `os`
to the package, as `import os` does, while `import os.path as os` binds it to
the submodule, so those two do not count as alike. Each module's `re` is then
the object `sys.modules` holds under that name, so the two lookups give the
same module. Each module must also have run its import before the statement
that defines the function holding its block, on every path: the helper reads
the host's binding, which exists whenever it runs, and a borrower that calls
its function before its own `import` would otherwise succeed where it raised
`NameError`. A module that imports later keeps passing the name. This rests on the third assumption of
[Relaxed mode is the default; strict mode keeps exact lifetimes](#2026-11-14-relaxed-mode-is-the-default-strict-mode-keeps-exact-lifetimes),
taken for module names bound by an import: the module's own code never rebinds
the name (checked as `stable_module_names` checks it), and nothing outside it
does either. A program that patches one module's import (`mock.patch("pkg.b.re")`)
while the other keeps the real one needs `--strict`, which passes the lookup
to the helper as before.

*Status: implemented for 2.0, with `tests/test_cross_module_plain_case.py`.*

## 2026-11-16: Relaxed mode reads a builtin bare across modules

*This extends the owner's decisions of 2026-11-14 in one place he has not
approved in so many words; it is a single commit so that it can be dropped.*

[Cross-module callables retain caller-side lookups](#2026-10-02-cross-module-callables-retain-caller-side-lookups)
(2026-10-02) refused a cross-module helper that reads a builtin such as `len`,
because a module's `len` could be rebound by code Towel cannot see, and
`--parameterize-builtins` turned the refusal into `lambda: len` arguments. That
refusal was the commonest reason `--cross-module` shared nothing: nearly every
block of real code calls a builtin.

In relaxed mode a builtin means the same in every module unless something in
the project could give one participating module its own binding of the name:

- the module binds it: a definition, an assignment, an import, a `global`
  declaration, a `del`, a star import, or a store into `globals()` or
  `vars()` by a constant key;
- the project's files write it into one of the modules, as the scan of
  [A helper never takes a builtin as a parameter](#2026-09-23-a-helper-never-takes-a-builtin-as-a-parameter)
  finds (`pkg.b.len = fake`);
- or any file of the project stores an attribute of that name on anything
  (`module.len = fake` in a function handed the module, `for x.len in …`,
  `setattr(x, "len", …)`, `monkeypatch.setattr(x, "len", …)`,
  `mock.patch("pkg.b.len")`), since the receiver may be the module. This is
  coarse on purpose: a class whose instances have a `len` attribute keeps
  `len` a refusal across modules in that project.

The project is the host's (its `pyproject.toml` or `setup.cfg`, or the
directory its packages are imported from); a project too large to read whole
counts as writing every name. Otherwise the helper reads `len` bare in its
host, as any function there does. Strict mode keeps the 2026-10-02 refusal,
and `--parameterize-builtins` passes every builtin in both modes.

**What relaxed mode gives up.** Code the project does not contain that
rebinds a builtin in one module: a dependency or plugin that sets
`pkg.b.len`, including one the block itself calls while it runs
(`tests/test_cross_module_plain_case.py` pins that counterexample: the original
sees the new `len`, the helper in the other module does not). This is not
reflection; it is the case the 2026-10-02 entry was written for, and the
reason this rule needs the owner's approval. Such a program needs `--strict`.

*Status: implemented for 2.0, with `tests/test_cross_module_plain_case.py`.*

## 2026-11-16: Relaxed mode moves equal literals into a shared helper

*Like the builtin rule above, this is a single commit so that it can be
dropped.*

Separately compiled modules have separate pools of constants, so an equal
string literal in two modules may be two objects, and a literal moved into a
helper in another module is a different object from the one its site held.
Through 1.949 a cross-module helper therefore received every literal its
sites had in common as a tuple argument (`helper(("[^a-z0-9]+",), …)`), so that
each literal stayed in its own module's pool.

In relaxed mode the literals move into the helper with the code around them,
as they do within one module, and the refusal of a helper that would hold
them in another module (`literal_pool_boundary`) applies in strict mode only. Whether two equal immutable values are one
object is the implementation's choice: the language reference says that for
immutable types "operations that compute new values may actually return a
reference to any existing object with the same type and value". The moved
literal is the host's object, so its identity changes against every other
equal constant of the borrowing module too, not only against the host's: a
program that compares such literals with `is`, in one module or across two,
needs `--strict`, which keeps the tuple.

*Status: implemented for 2.0, with `tests/test_cross_module_plain_case.py`.*

## 2026-11-16: Expressions are candidates

**Decision.** One expression repeated inside statements that otherwise differ
is a candidate, as a run of whole statements is. The user-perspective audit
of 1.949 (case 44) showed a five-line condition written in an `if` in two
functions and in a generator's `if` clause in a third; Towel answered "No
duplicates found!", and the owner asked, "Aren't repeated expressions the
main thing we refactor?" The helper is `def helper(free variables): return E`
and each site becomes `helper(arguments)`, standing where the expression
stood.

**Which expressions.** A complete expression of a function body, at a place
where it is evaluated for its value, whose own text spans `--min-lines`
lines: a condition, an argument, a returned or assigned value, a
comprehension's element or condition. Not a candidate, each because the
helper could not do what the expression did, or would be nothing:

- one holding `yield`, `await` or an asynchronous comprehension (the helper
  would be a generator or a coroutine);
- one holding an assignment expression, which binds a name of the site's
  function (every one, not only those read afterwards: none needs a liveness
  analysis, and a codebase the size of Django loses 58 expressions);
- one that loads `super` or `__class__`, which need the method's class cell;
- a single call, whose helper would only forward (its arguments are still
  candidates), and an expression of constants alone;
- one under seven syntax units, which the
  [cost rule](#2026-11-08-complete-extractions-must-repay-their-generated-syntax)
  could not accept at two sites even with no argument;
- an expression that is not a value where it stands or is evaluated at
  another time: a callee, an assignment target, an annotation, a field of an
  f-string, `*x`, a slice, a pattern, a `type` statement, and anything inside
  a `lambda` or a nested definition.

**Why it is sound.** The call stands exactly where the expression stood, so
nothing outside the expression moves relative to anything else, and its
short-circuit and conditional parts stay inside the helper. What changes is
the frame. The expression's free variables are read at the call instead of
where the expression read them, which differs only if a name is unassigned or
changes in between. An expression binds nothing (no assignment expression),
so a local can change only through a nested function's `nonlocal`, which is
declined (`rebound_external_binding`); a module name is not passed at all,
and the helper reads it when the expression did; a local that may be
unassigned would be passed in a lambda, which is declined
(`thunk_of_possibly_unbound_local`), as is a lambda that would close over the
variable of a comprehension around the site. A site inside a comprehension
passes the comprehension's variables that are bound by then; a later
clause's variable is the comprehension's own and unassigned there, whatever
the function has bound under the same name. Differing parts become
parameters by the rules that serve statements, and every guard a block of
statements passes is asked of the expression as the one-statement block
`return E`.

**Truth tests.** Python compiles `if a and b:` to jumps that test each
operand once, and `return a and b` hands back an operand that the caller's
`if` tests again. The same holds for `or`, `not`, a conditional expression
and a chained comparison, wherever a site uses only the truth of the value:
an `if`, `while` or `assert`, a comprehension's `if`, a conditional
expression's test, a `case` guard, and an operand of `not`, `and` or `or`
so used.

- *Strict mode* writes the helper that tests exactly as the sites did: `return
  True if E else False` where every site only tests the value, `return E`
  where every site uses it, and declines a helper whose sites disagree
  (`truth_test_repeated`). Every other expression is evaluated to a value
  that is tested once wherever it stands, and has the one form. A traced
  program (140 lines of truth tests, attribute reads and releases, on CPython
  3.13 and 3.14) is identical before and after.
- *Relaxed mode* writes `return E` everywhere, the helper a reviewer would
  write, under assumption 2 of
  [Relaxed mode is the default](#2026-11-14-relaxed-mode-is-the-default-strict-mode-keeps-exact-lifetimes):
  a truth test has no side effect and may run twice.

**Lifetimes in strict mode.** The helper binds nothing, so no object is held
on both sides of its frame: the call needs no ownership transfer. The
objects the expression creates and drops are created and dropped by the same
code, inside the helper; the arguments are further references to objects the
site's frame holds for the whole call. So strict mode extracts an expression
whose whole assignment it declines (`owned_binding_frame_boundary`): the
binding stays in the caller. Under a handler or a manager there is one more
condition (the review of 2026-11-16). A helper that raises stays on the
traceback, and its frame holds its arguments, until the handler is done or
for as long as the program keeps the exception; `x = None` in the `except`
clause would no longer release `x`. So there every name the expression reads
must be a module name or a parameter its function never binds again, deletes
or lets a nested function rebind; otherwise strict mode declines it
(`owned_binding_exception_boundary`). A comprehension's variable never
qualifies: the comprehension releases it when it fails. Outside a handler or
a manager, the exception leaves the site's frame too, and that frame holds
the same objects for as long.

**Pairs.** Two expressions pair when they stand in different functions, have
the same root (its kind, operator, number of operands, argument and clause
layout: what no parameter can absorb) and unify with at least seven syntax
units left in common. Unlike two runs of statements of the same kinds, most
expressions with one root are unrelated (497 of the 655 same-root pairs in
rich 13 at the default threshold), and an unrelated pair is neither counted
nor reported. A key over the children's kinds was measured and rejected: it
lost 81 of the 158 pairs that do unify.

**Overlap.** The existing rule decides between an expression and the
statements around it: the proposal covering more lines is kept. A
one-statement candidate and the expression that is its whole value cover the
same lines; the statement's proposal is kept, so no output of an earlier
release changes for it.

**What is given up.** Where a statement and the expression that is its whole
value tie, the statement's helper is kept, though the expression's would be a
line shorter. An expression inside a `lambda` is not a candidate. A lambda or
generator inside the expression that reads a variable its function assigns is
left to the closure guards, which decline it. In a typed run a condition
holding a type test (`is not None`, `isinstance`) that the code it governs
relies on is refused by the type checker: inside a helper the test no longer
narrows what follows.

*Status: implemented for 2.0, with `tests/test_expression_sites.py`
(which expressions, and that the running interpreter tests truth where the
engine assumes it does), `tests/test_expression_pairing.py`,
`tests/test_expression_extraction.py` (audit case 44 in both modes),
`tests/test_expression_guards.py` (hostile programs run before and after in
both modes) and `tests/test_expression_reasons.py`.*

## 2026-11-15: Redirect to an existing function only within a clean consumer scope

**Status: implemented for 2.0.** Supersedes “No existing function is redirected
to another” under the following conditions. Eric: “Yes, strict mode should
redirect under your conditions.”

A plain, undecorated module-level function may supply a duplicate when its
whole body matches and every positional parameter is supplied exactly once.
The function keeps its signature and body. Every caller must reach its name;
import cycles and import-time effects remain grounds for declining. A scan
of the analyzed program rejects a redirect on a possible rebinding, including
module definitions, stores, imports and deletes, global stores, attribute
writes, setattr/delattr, and patching calls. The diagnostic names the source
file and line. Relaxed mode redirects when this scan is clean. Strict mode
also requires a complete consumer scope, inferred by the same project/package
anchors as rename-helpers or declared with --complete-scope on dry or preview,
and no ownership transfer at any redirected calling site.

## 2026-12-01: Preserve dependencies and exception order when passing arguments by value

Master control's 1827Z ruling applies Eric's decisions 20261115T0038-a7ak
and 20261115T1903-frht. AKB 20261130T2359-z2de confirms that an ordinary
callback changing module data is in scope in relaxed mode. The release
brief is `briefs/effect-order-fix.md` at `201beb8` in the 2.0.2 release plan.

Both choosing an argument by value and inlining a previously deferred
argument move a computation earlier. Bernstein's dependence conditions
exclude read/write, write/read and write/write conflicts. A callback has
unknown reads and writes. A possible exception adds an ordering constraint
even when those sets are empty. For example, moving `~1.5` before
`global X; X = 5` changes the value seen by the exception handler.

Each caller supplies one set of eligible names. In either mode its local
names must be definitely bound and private to its frame. Relaxed mode also
admits stable module functions, classes and imports that the caller resolves.
The prefix can read a module name only when every site resolves it at
module scope and the helper placement permits it. Strict mode permits no
external reads in that prefix. Both modes
keep the order of an argument and any visible store. A declaration inside
a class uses its compiled spelling. If a function uses both the private and
expanded spellings of a binding, extraction leaves the affected binding
in place. This applies to parameters and private locals as well as globals
and nonlocals. For example, `global __X` and `_C__X = 5` inside class
`C` refer to the same global.

The compiler's scope classification distinguishes plain locals from closure
cells. A hand-written walk would need to reproduce Python's rules for
comprehensions, nested scopes and class-private names. Compiled code objects
provide an independent check through `co_cellvars`. Precise analysis of all
writers could recover some captures that are never rebound. The release
defers them conservatively.
