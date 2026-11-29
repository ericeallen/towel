# Known limitations

Towel checks every change it makes against what your code does, but it reads
your code as text and structure; it cannot see code that looks at itself.
This page's example ran with Black installed. Save this as `audit.py`, whose
functions record which function called them:

```python
import inspect


def record_login(user, log):
    caller = inspect.stack()[1].function
    log.append((caller, "login", user.name))
    log.append((caller, "seen", user.last_seen))
    return len(log)


def record_logout(user, log):
    caller = inspect.stack()[1].function
    log.append((caller, "logout", user.name))
    log.append((caller, "seen", user.last_seen))
    return len(log)
```

```bash
towel preview audit.py
```

```diff
Note: formatting generated code with Black (project configuration).
Would apply 1 refactoring(s).
Analysed 1 Python file (2 functions).
Would change 1 file(s):
  audit.py: 1 refactoring(s)
    - Extract common code from record_login and record_logout
--- before/audit.py
+++ after/audit.py
@@ -1,15 +1,16 @@
 import inspect


-def record_login(user, log):
+def __extracted_func_0(user, log, _param_0):
     caller = inspect.stack()[1].function
-    log.append((caller, "login", user.name))
+    log.append((caller, _param_0, user.name))
     log.append((caller, "seen", user.last_seen))
     return len(log)


+def record_login(user, log):
+    return __extracted_func_0(user, log, "login")
+
+
 def record_logout(user, log):
-    caller = inspect.stack()[1].function
-    log.append((caller, "logout", user.name))
-    log.append((caller, "seen", user.last_seen))
-    return len(log)
+    return __extracted_func_0(user, log, "logout")
Input files were not changed.
```

After this change `caller` would name `record_login` or `record_logout`, not
the function that called them: `inspect.stack()` now sees one more frame.
Mark each function whose frame or source matters with `# towel: no-extract`
after the signature’s colon. You can add a reason after a space.

```python
def record_login(user, log):  # towel: no-extract reads the caller's frame
```

Towel then leaves that function's definition and body exactly as they are.
To leave a whole file or directory alone, pass `--exclude NAME`
([command reference](CLI_GUIDE.md#protect-a-function)).

## What Towel cannot see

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

Towel does not look for reflection or self-instrumentation, so it is up to you
to protect code that uses them:

- **Reflection**: `inspect.stack()`, `sys._getframe()`, a `stacklevel` that
  code Towel does not move uses to name its caller (see [Warnings](#warnings)),
  `locals()`, reading a function's source, bytecode or `__qualname__`, or
  listing a module's names (a new helper is a new name).
- **Self-instrumentation** includes typeguard, numba, inline-snapshot and
  pytest's assertion rewriting. Pytest normally rewrites test files. An
  ordinary module under `src/` can be refactored even if pytest tests it.
  Use `--exclude tests` to skip the test directory, or put
  `# towel: no-extract` on the `def` line of a function in a rewritten module.

### Warnings

`warnings.warn(..., stacklevel=N)` names the frame `N` levels above the call.
When Towel moves such a call into a helper, the helper adds one frame, so Towel
writes `stacklevel=N + 1` (and `stacklevel=2` for a call that gives none). The
warning then names the same caller as before; at the default level it names the
original function, at the line of its helper call. Towel does this only where
that is certain:

- the call is a direct call of `warnings.warn`, through a name the module
  binds to the `warnings` module or to `warn` and to nothing else, by
  `import warnings`, `from warnings import warn` or an assignment such as
  `_warn = warnings.warn`;
- the block uses the `warnings` module, `warn` and `warn_explicit` in no other
  way (passing one as an argument, storing it, `getattr(warnings, ...)`), and the
  module never lets one reach a value other than a name (an attribute, a
  container, an argument, `functools.partial`): where it does, any code could
  reach `warn` (a property read, an operator), and Towel moves no block of
  that module;
- the stacklevel is a whole-number literal of 1 or more, not a variable, an
  expression or `**kwargs`, and the call passes no `skip_file_prefixes`;
- the call runs in the block itself, not in a lambda, comprehension or nested
  function;
- the helper is new and in the same module as every block it replaces;
- a block holds at most one warning at the default level, and stands on lines
  of its own.

Otherwise Towel leaves the block alone (`unadjustable_stacklevel`). So it does a
block that passes `stacklevel` to any other call, or calls a function of the
same module whose code, including its comprehensions, lambdas and nested
functions or classes, issues a warning that may name a frame above it, by its
own name or a name assigned it (`_deprecated = _raw_deprecated`). A method,
including one under `@classmethod`, `@staticmethod` or `@property`, counts
where its name is read; a class whose `__init__` or `__new__` does so counts
where it is called; a lambda counts by the name assigned it. Where such a
function reaches a value other than a name (a container, an argument,
`functools.partial`), has any other decorator (a setter, a registering
decorator), is a dunder method other than a constructor (`__call__`,
`__iter__`, `__getattr__`), or is a lambda used as a value, Towel moves no
block of that module.

What stays outside the promise is code Towel cannot see reaching such a
function: a function in another module that warns for its caller, a longer
chain of calls, and same-module code reached without its name being read,
such as a method fetched by `getattr(obj, name)` or `hasattr`, or called by
name from C (a `keys` method run by `**obj`, a `write` method run by
`print(..., file=obj)`), a class constructed without a call of its name
(`cls()`, `type(self)()`, a subclass, `copy`, `dataclasses.replace`), and a
module's own `__getattr__` reached through the module object. Any of these
can still name the helper once the call to it moves: mark such code with
`# towel: no-extract`.

## What Towel leaves alone

- **Code it cannot make smaller**, and code whose copies differ in more than
  values ([every reason](WHY_LEFT_ALONE.md)).
- **Code that yields.** A block with `yield` stays where it is.
- **Copies in different modules**, unless you pass `--cross-module`
  ([sharing across modules](CROSS_MODULE.md)).
- **Files it cannot read or parse.** A run skips them with a warning and says
  how many it skipped. With `--strict`, a file that does not parse stops the run
  instead, which names the `--exclude` that would leave the file out; a file
  that cannot be decoded as text is still skipped with a warning.
- **Code under a formatter or linter directive** such as `# fmt: off` or
  `# pylint: disable`, and copies whose comments carry different directives.
- **Changes the type checker rejects**, in a project it can type-check
  ([typed projects](TYPING.md)).

[Relaxed and strict](RELAXED_AND_STRICT.md) explains relaxed mode's three
assumptions and how to drop them.

## Resources and platform

Python 3.11 to 3.15 on a POSIX system (macOS or Linux). Applying changes needs
POSIX filesystem semantics. Parallel analysis forks worker processes, as macOS
and Linux both allow; where Python cannot fork, analysis runs on a single core. Windows is not a
supported or validated release platform.

Memory, not cores, limits the largest projects; set `TOWEL_WORKERS=1` on a
small machine. [Requirements](REQUIREMENTS.md) and [performance](PERFORMANCE.md)
give figures.

## Time limits and interrupts

If a time limit expires inside a weak-reference callback, Towel stops at
its next deadline check. If a terminal stops reading Towel’s output, a
time limit or Ctrl-C can wait until the terminal resumes reading. Resume
the terminal to let Towel finish exiting. Both behaviors are recorded in
the [2.0 release notes](https://github.com/ericeallen/towel/releases/tag/v2.0).

## The full specification

[The correctness model](design/CORRECTNESS_MODEL.md) states every check
Towel makes, every reason it declines, and what it does not model, for
contributors and for anyone auditing a result.

[Documentation index](README.md)
