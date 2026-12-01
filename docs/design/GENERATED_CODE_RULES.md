# Generated code, in full

[Design index](README.md) · [Documentation index](../README.md)

This specification was written for 1.949 and describes strict mode (`--strict`) in full. Relaxed mode, the default from 2.0, makes the assumptions listed in
[Relaxed mode is the default; strict mode keeps exact lifetimes](DECISIONS.md#2026-11-14-relaxed-mode-is-the-default-strict-mode-keeps-exact-lifetimes)
and [Relaxed mode passes arguments by value](DECISIONS.md#2026-11-14-relaxed-mode-passes-arguments-by-value),
and where those entries differ from this page, they win. The user's guide is [Reading Towel's output](../GENERATED_CODE.md).

This guide explains the shape of extracted helpers and the checks behind them.
For precise supported boundaries, see [Known limitations](CORRECTNESS_MODEL.md).

On this page:

- [Extracting a shared helper](#extracting-a-shared-helper)
- [Protect a definition](#protect-a-definition)
- [Comments and formatting](#comments-and-formatting)
- [Where helpers live](#where-helpers-live)
- [Arguments and evaluation](#arguments-and-evaluation)
- [Fresh locals inside an IF](#fresh-locals-inside-an-if)
- [Choosing a worthwhile helper](#choosing-a-worthwhile-helper)
- [Equal-looking and unused arguments](#equal-looking-and-unused-arguments)
- [Why some arguments are wrapped in lambda](#why-some-arguments-are-wrapped-in-lambda)
- [What verification establishes](#what-verification-establishes)
- [Decorators, instrumentation and reflection](#decorators-instrumentation-and-reflection)

## Extracting a shared helper

Towel uses *anti-unification*, following the work of
[Reynolds and Plotkin](ARCHITECTURE.md#references). It computes the
least-general generalization of matching blocks: their shared structure
becomes the helper body, and differences become parameters.

For example, a shared arithmetic block can become a helper:

```python
def standard_total():
    subtotal = 100
    tax = 8
    total = subtotal + tax
    return total

def express_total():
    subtotal = 100
    tax = 8
    total = subtotal + tax
    return total + 10
```

One extraction of the three shared assignments has this shape:

```python
def __extracted_func_0():
    subtotal = 100
    tax = 8
    total = subtotal + tax
    return total

def standard_total():
    total = __extracted_func_0()
    return total

def express_total():
    total = __extracted_func_0()
    return total + 10
```

The normal fixed-point pipeline can choose a larger matching block instead.
Each caller receives the values it needs. Towel skips trivial extractions
that add indirection without sharing real logic. After reviewing the result,
use the [naming workflow](../NAMING.md) to replace placeholders.

Opaque values also need lifetime protection when later statements do not
read them. A helper may return those values into hygienic `_towel_keep_*`
caller bindings. A partial block is refused if potentially finalizable
values would be held on both sides of the new frame boundary without a proof
that cleanup remains equivalent. This includes exceptional exits that never
reach the helper's ordinary return.

For certified whole-body extraction on CPython, the caller can instead
transfer all original arguments to a final helper holder. Generated code
first stores a reversed argument tuple in a fresh list, deletes the original
argument bindings, evaluates the generated call arguments through that box,
and passes `box.pop()` last. The holder releases the original frame's argument
references in their original order ahead of helper locals. Other references,
including a temporary tuple used by a starred call, can keep the objects alive
longer. Its body need not read `_towel_owner`: that
argument exists to retain the references until the correct cleanup point,
including arguments that the original body never used. Only internal generated thunks may gain fresh
capture factories, whose inner callable still takes no arguments;
user-written lambda signatures stay intact. Unsupported
captures, runtime type-parameter cells, parameter rebinding and unavailable
cleanup evidence cause refusal. Annotation-only native type parameters remain
on the original function. Custom formatters must preserve the generated AST.
The final holder counts against the helper parameter budget. See the
[ownership implementation](ARCHITECTURE.md).

Eligibility can differ across Python versions. In
`[(x, y) for x in xs for y in ys]`, Python 3.11 captures the parameter `ys`
in a closure cell. The ownership proof refuses that whole-body extraction.
Python 3.12 and later inline list comprehensions, so this particular cell
requirement disappears; the remaining guards still apply.

Generated calls pass helper arguments by position. For projects whose declared
Python floor or existing syntax establishes Python 3.8 or newer, synthetic
`__param_N` arguments are positional-only: for example,
`def __extracted_func_0(__param_0, /):`. Leading arguments before a synthetic
parameter join that positional-only group. Older or undeclared targets keep
ordinary parameters. Reusing a helper introduced during this run preserves
its existing signature.

## Protect a definition

A `# towel: no-extract` directive (optionally followed by whitespace and a reason) immediately after a function signature's
final colon makes that definition opaque to refactoring:

```python
def frame_sensitive(value):  # towel: no-extract
    return inspect_caller(value)
```

Its definition and body, including decorators and nested bodies, stay intact.
Its line position can change and its module can gain a helper. Unmarked callers
and callees remain eligible, so mark each frame whose identity matters. Other
functions remain eligible. The [scope guide](../CLI_GUIDE.md#protect-a-function) explains
multiline signatures, methods, caller frames and whole-file exclusions.

## Comments and formatting

Comments attached to moved code travel with it, including `# type: ignore`
and `# pragma: no cover`. Blocks with differing tool directives are left alone:
a shared line cannot retain two different directives.

A block is also left alone when a region directive opened outside it covers
it, such as `# fmt: off`, `# ruff: disable`, `# isort: off` or
`# pylint: disable`.

With the optional formatting tools installed, inserted code follows the
project's formatter configuration: `ruff format` when the project configures
ruff, otherwise Black, using each modified file's effective configuration,
exclusions and declared line length. Nested configurations are resolved for
the helper destination and every rewritten call site separately. Added imports are
sorted with ruff's import rules or isort when the project uses them. Install
these tools with `pip install "code-towel[format]"`; `--no-format` disables this
formatting and import sorting. Each tool respects the files its configuration excludes.

When Ruff is configured and installed, Towel also checks each modified
file with its configured lint rules. A proposal is declined if it introduces
a diagnostic or the check fails. An existing diagnostic is retained only on
an unchanged line, in the same named lexical scope, with the same code,
message and column. Moving a warning into a helper can therefore decline an
extraction. This check remains active with `--no-format`. Towel does not add
suppressions or apply lint fixes.

Sorting must not change the order of existing imports, because that order can
affect execution. If the sorter would reorder the file's existing imports,
Towel skips import sorting for that file and reports it.

Helper annotations are described in the [typing guide](../TYPING.md).

## Where helpers live

A block shared by methods of one class can become a class-private helper,
called as `self.__extracted_func_0(...)` when the completed helper needs that
receiver or its class frame. A reference to `self` used only in a caller-side
lookup supplier does not justify adding an unread receiver to the helper.
Name mangling protects it from
accidental overrides by ordinary differently named subclasses. Towel adds
such a method only to the class that already held the duplicated code.

A block shared across classes becomes a module-level helper taking the
receiver as an argument. You decide during review whether a different class
design would be better.

If a duplicate is an existing function's entire body, that function calls the
new helper like every other copy. Other callers are not redirected to the
existing function: patching or rebinding that function must not change their
behavior. Compatible helpers generated during the current run can be shared;
this does not make input functions interchangeable.

Across modules, [host and import checks](../CROSS_MODULE.md) must establish that
each caller can reach the helper without advancing a module load or replacing
an ordinary parent-package binding. Cross-module sharing is opt-in. A fresh
shared helper appears before ordinary imports and effects, after the header,
docstring and future directives. Signature annotations that need bindings are
quoted so the definition needs no later bindings and a partially initialized
host can supply it. Reusing a generated helper requires its existing definition
to be available before operations that could reenter its module.

New imports needed only for annotations use `if 0 > 1:`. This immutable false
comparison never runs its body, while mypy and pyright still read the imported
types. Existing mutable `TYPE_CHECKING` guards keep their original behavior.

## Arguments and evaluation

Differing subexpressions become parameters, but moving an expression to a
call's argument list can change when or how often it runs. Towel chooses the
argument form accordingly:

- Literals, definitely bound frame-private locals, and tuples of those can
  be passed eagerly. Relaxed mode also admits available, stable module
  functions, classes and imports.
- A name that may be unavailable or rebound before its use stays deferred.
  This includes closure cells, module data and ordinary builtin lookups.
- Other expressions are deferred so their original evaluation order, count
  and conditions are retained.
- Expressions using names bound inside the extracted block are lambda-lifted:
  the deferred function receives those names as arguments.

Constants are generalized by their exact occurrence, not by replacing every
equal-looking literal. In `x + 1 + x * 2` versus `x + 2 + x * 2`, the offset
can become a parameter while the multiplier stays `2`. Shared constant columns
must agree across every caller in both type and value; `False`, `0` and `0.0`
are distinct, as are positive and negative floating zero. Compiler-pooled
literal identities need separate source and interpreter evidence. Towel keeps
compound literal pools intact or declines a move whose identity it cannot prove.

The leading-thunk rule requires one unconditional evaluation before any
conflicting access or possible failure. A first store to a private local
can precede it. A store visible outside the frame, including a walrus
assignment to a global or nonlocal, ends the prefix in both modes. An
exception raised by the argument must leave earlier stores visible.
Strict mode additionally requires an immutable result at every caller.
Contiguous eligible thunk parameters can be reordered within their
positional-only or ordinary signature segment to follow that evaluation order.
They never cross a fixed parameter or the `/` boundary. Defaults, keyword-only
and variadic signatures are left alone. Calls, properties, subscriptions and
unknown name results stay deferred: an extra parameter reference could delay a
temporary's finalizer or change cleanup when a later operation raises.

When a same-module helper and all its callers resolve a name at module scope,
the helper can read it directly. It need not receive a module-level class,
import or later-defined function as a parameter. Cross-file helpers still
parameterize such names.

By default, a cross-file helper cannot read bare builtins from its host on
another caller's behalf, apart from the interpreter constant `__debug__`.
`--parameterize-builtins` explicitly permits caller-side lookup thunks such as
`lambda: len`; each original use then reads the caller's current binding.
The first-effect, single-use proof also requires an immutable result at every
caller; an unknown builtin lookup result remains deferred.
Safe same-module builtin reads stay bare when the captured mapping is unchanged.
CPython captures a function's builtin mapping at definition. If a module's
`__builtins__` may be replaced, Towel conservatively declines every explicit read that
can fall back from globals to that mapping (`builtin_mapping_replaced`). This
includes arbitrary custom keys and names currently bound in the module: a later
deletion can expose fallback. Implicit imports depend on `__import__`, and class
construction depends on `__build_class__`; same-spelled locals do not redirect
those operations. `--parameterize-builtins` cannot bypass the refusal, because
a lookup lambda created later can itself capture another mapping.

Possible replacement includes explicit or conditional bindings, nested global
declarations and wildcard imports: a provider's `__all__` can export
`__builtins__`. Module binding facts include callable defaults and annotation
expressions in their enclosing scope, recursively following lambda defaults.
An ordinary attribute store/deletion of `receiver.__builtins__` anywhere in the
analyzed program makes every module uncertain: the receiver could be a module
passed through an unknown alias. One fresh boolean records this per analysis;
excluded runnable files still count. Unreadable input or exceeding the scan's
file limit is hazardous rather than evidence of absence. Existing unparsed-file
refusals remain unchanged; excluded non-parsing files are non-program input.
This ordinary attribute scan does not inspect reflective namespace operations.
The source-local predicate includes the same attribute-write fact.

For captured-mapping dependencies, definition defaults and eager annotations
execute in the caller's frame. Nested function/lambda bodies capture the
module-current mapping when created, so their bodies are not treated as the
original caller's reads. A generator expression contributes only its outer
iterable to that frame. List/set/dict comprehension bodies are conservatively
covered for Python 3.12+ inlining on all supported host versions. Attribute and
subscript assignment targets still read their receiver/index expressions,
including comprehension targets.

Explicit lexical local, parameter and cell reads remain eligible, subject to
the other guards. Compiler-constant `__debug__` and blocks without captured-mapping
dependencies remain eligible too. Mutating one shared mapping is distinct from
replacing it. Blocks that differ in which builtin they use still decline.

## Fresh locals inside an IF

A matching block inside an IF suite can initialize fresh locals that the caller
reads later. The generated call stays inside that suite and assigns back every
later-read and lifetime-required output. The original condition remains in the
caller. Nested IF suites and an internal IF with definite outputs on both arms
can qualify; the proof covers normal exits and preserves exceptional exits.

If the original outer condition was false, a subsequent read of an uninitialized
local still raises `UnboundLocalError`, even if a module global has the same
name. A source-bound certificate checks each original site and rechecks the
complete ordered output tuple after alignment. Earlier reads, prior bindings,
repeated writes, deletion and closure capture prevent this exception to the
nested-binding guard. Loop, try, with and match ancestry are outside this
IF-only certificate; their existing whole-block extraction rules still apply.
Additional nested occurrences do not join the initial pair through clustering.
Ownership and parameter-budget checks remain independent requirements.

## Choosing a worthwhile helper

Correctness does not imply that an abstraction is useful. Towel compares the
shared work with the complete generated helper and every replacement caller.
Its conservative syntax-cost estimate counts statements, expressions, parameters,
keyword arguments and comprehension clauses. Names count once regardless of
length; line wrapping adds no benefit. The final signature, annotations, lookup
suppliers, ownership boxes, deletion statements and calls all contribute cost.

The repeated work is estimated from the helper body at each sharing site.
The generated syntax must cost strictly less. Branches, comprehensions and larger
bodies contribute their structure instead of bypassing the rule. A short pair
may therefore remain unchanged while a larger computation or more sharing sites
repay the same interface. Differing caller expressions can make this estimate
conservative. It is a readability heuristic, not a proof of maintainability or a
promise to minimize source lines.

The [recorded calibration](DECISIONS.md#2026-11-08-complete-extractions-must-repay-their-generated-syntax)
gives the exact cost and sharing rule. The existing Python API
`skip_trivial_helpers=False` bypasses this output-quality filter, while semantic
and unconditional no-logic checks remain active. The CLI has no new opt-out.

## Equal-looking and unused arguments

Names with the same spelling need not denote the same value. `Row` in two
modules has two independently mutable bindings; two imported aliases can also
start as the very same class and later be rebound independently. A supplier
such as `lambda: Row` reads that caller's binding where the original code did.
If the helper constructs two objects, it calls the supplier twice. A callback
between those constructions may rebind or delete `Row`, so replacing the
supplier with the initially equal class changes ordinary behavior. Class
method monkeypatches must remain visible too. This is independent of reflection.

In one module, a shared free class name can stay a bare lookup. A differing
module-data alias may instead cause a conservative refusal when the lookup
cannot be represented safely. A signature is therefore not minimized by
comparing its arguments' printed names or initial object identities.

A parameter used only inside a caller-side thunk is omitted from the helper's
ordinary free inputs. Repeated differing expressions can share a parameter
only when the substitution still reconstructs every original occurrence with
its evaluation timing and binding. The ownership holder described above is a
separate, necessary reference owner even though the helper body does not read it.

Equal literal arguments of higher-order factories normally remain literals.
The Python API's `promote_equal_hof_literals=True` explicitly permits their
promotion after all sites pass its checks; the default is `False` and the CLI
has no corresponding promotion flag. It does not generalize literals that a
translation or typing tool requires at their original location.

Constant differences inside lambdas and deferred outer expressions are distinct
parts of the substitution. A candidate can therefore involve eager literal
parameters alongside deferred callable parameters; ordinary user-written lambda
signatures must stay intact. This describes the representation, not a claim that
every such candidate is emitted: binding, lifetime, signature, profitability and
project-checker guards still decide whether it is usable.

## Why some arguments are wrapped in lambda

A zero-argument lambda is a *thunk*: it delays an expression until the helper
calls it. For example:

```python
notify(lambda: welcome_email(user))
```

Consider an original block that sends only to active users:

```python
if user.active:
    send(welcome_email(user))
```

Passing the expression directly would change its behavior:

```python
# WRONG: welcome_email(user) runs even when user.active is False.
def notify(message, user):
    if user.active:
        send(message)

notify(welcome_email(user), user)
```

The deferred form preserves the condition:

```python
def notify(build_message, user):
    if user.active:
        send(build_message())

notify(lambda: welcome_email(user), user)
```

The same principle applies inside loops and to expressions that may raise.
A thunk may run repeatedly or not at all, exactly where the original expression
stood. Towel removes the wrapper only when the helper would evaluate it first,
once and unconditionally, making eager evaluation equivalent.

## What verification establishes

For each proposed extraction, Towel substitutes each call's arguments back
into the helper. The result must reproduce the original block up to renamed
binders. Separate checks cover name binding, control flow and evaluation order.
The original Python operators are preserved.

Generator and suspension operations, static local import cycles and
cross-module global declarations are
conservatively rejected. Nested blocks that bind names needed outside the
block are rejected where full control-flow liveness is not supported.
Lexical binding conflicts and comprehension assignment expressions also rule
out affected candidates.

Every engine owns a bounded analysis session with content checks and isolated
AST snapshots. An engine instance and the test import-isolation harness each
require sequential use. See [the API guide](../USAGE_GUIDE.md) for lifecycle rules.

These checks must preserve the behavior of programs that do not use reflection
or self-instrumentation, including through code they call. An accepted change
to ordinary binding, control flow, evaluation order or effects is a defect to
fix or refuse. The [documented model](CORRECTNESS_MODEL.md) describes the
checks and their conservative refusals. Preview the result, inspect the diff
and run your own tests before adopting it.

## Decorators, instrumentation and reflection

Moving code into a helper changes the source and structure seen by reflection
and instrumentation. Towel offers no preservation guarantee for source, AST,
bytecode, frame or namespace inspection, or for instrumentation that compiles,
rewrites or wraps functions and classes using that information. This applies
uniformly to explicit decorators, ordinary calls, import hooks and class hooks.

There is no body-instrumentation allowlist or special refusal protecting these
behaviors. Code under typeguard or numba, inline-snapshot calls and assertions
subject to pytest rewriting may move. The resulting instrumentation, source
observations or diagnostic text may differ. Ordinary nonreflective decorator
behavior, receiver semantics and effects remain within the usual checks.

A private helper avoids accidental overrides; it does not hide a new name from
namespace scans or preserve lookup logging or stack depth. See the
[reflection and instrumentation reference](CORRECTNESS_MODEL.md#reflection-over-a-namespace-and-stack-depth)
and the [October 2 decision](DECISIONS.md#2026-10-02-reflection-and-self-instrumentation-are-outside-the-preservation-contract).
