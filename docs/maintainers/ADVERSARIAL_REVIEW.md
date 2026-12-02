# Adversarial review

[Maintainers' records](README.md) · [Documentation index](../README.md)

A cumulative log of adversarial counterexamples and their repairs, across the
September and October 2026 audit rounds. Each row records fixture coverage and, where
noted, ecosystem checks at that time.

The [October 2 decision](../design/DECISIONS.md#2026-10-02-reflection-and-self-instrumentation-are-outside-the-preservation-contract)
supersedes the reflection, frame/source-reading and body-instrumentation
protections recorded below. Their passing and failing results remain historical
evidence; they do not describe the current checks or guarantee.

The review used executable counterexamples, independent agents, fault injection, consumer projects' own tests, and repeated transformations. Passing evidence establishes the tested cases, not universal equivalence of arbitrary Python programs.

Fixture counts below are as of each round; at `5ff2458` (September 19, 2026) `tests/hostile_cases` holds 129 fixtures (87 transformed, 42 rejected) and `tests/hostile_crossfile` 12 (11 transformed).

**Contents**

- [Confirmed repairs](#confirmed-defects-repaired) · [Hostile execution battery](#additional-hostile-execution-battery)
- [Filesystem boundary](#filesystem-boundary) · [Performance and isolation](#performance-and-isolation) · [Final verification](#final-verification)
- [Second review: September 13](#second-review--production-readiness-september-13-2026)
- [Third review: September 17–19](#third-review--september-1719-2026)
- [October proposal and cache regressions](#october-proposal-and-cache-regressions)
- [Measurement environment](#measurement-environment)

## Measurement environment

Every time, memory and disk figure in this document was measured on an Apple
M5 Max with 18 cores and 128 GiB of memory, writing to an APFS internal
volume. Unless a figure says otherwise it was taken with the machine
otherwise idle and with Towel's CLI defaults, and a figure that names a
commit was taken at it.

Where a figure concerns a project Towel was checking, the checker is that
project's own rather than Towel's: the Sphinx measurements run mypy 1.19.1
and pyright 1.1.407 from Sphinx 9.1.1 at `e44a40e`, and the mypy costs they
describe belong to that version.

## Confirmed defects repaired

| Counterexample | Repair and executable evidence |
|---|---|
| Properties, subscription, operators and protocol targets own finalizable values without an explicit call; nested bindings were classified at an ancestor's header | Retain opaque own-scope values and use actual binding/read positions; `test_protocol_lifetime_regressions.py` executes the protocol and nested-compound cases. |
| An unused caller argument finalizes after a helper local; exceptions bypass a returned ownership tuple | Refuse unsafe partial frame splits and certify whole-body argument transfer; `test_frame_ownership_engine.py` and `test_argument_ownership.py` check proposals, fixed points, normal/exceptional cleanup and unsupported captures. |
| Optional formatter discovery imports a project-owned tool in the parent | Isolated discovery and owned persistent Black/isort workers; `test_isolated_format_tools.py`, `test_audit_io_safety.py` and `test_formatting_protocol_boundary.py` execute shadow modules, parent exits and mutable typing guards. |
| Recovery remedies split or execute hostile path spellings | Shell-quote each argument and place portable option terminators correctly; `test_audit_io_safety.py` executes the advertised chmod/move remedies. |
| A malformed Pyright publication silently clears known diagnostics | Validate publications atomically, abandon the warm session and require cold fallback; `test_pyright_diagnostic_boundary.py` checks malformed and valid updates. |
| An ordinary lowercase factory's result is finalized when the extracted helper returns, before its caller finishes | Retain opaque call results, aliases and derived values; preserve relative compiler-local cleanup order or decline. The factory defect also reproduced in published 1.772; `test_release_audit_regressions.py` covers factory, alias and multiple-finalizer cases. |
| An aliased or custom context manager suppresses an exception before a local is bound, but extraction eagerly reads that local on a path that originally avoided it | Treat all context managers as potentially suppressing; `r1792_aliased_suppress_conditional_read.py` and definite-assignment/binder-observability tests cover the conditional read. Published 1.772 reproduced the defect without types; its default typed CLI declined the audit's exact input. |
| Optional naming metadata fails after a successful in-place or out-of-place source publication, and the CLI reports the published operation as failed | Warn and exit successfully for optional sidecar I/O/validation failures, preserving collisions and symlink targets. `test_cli_sidecar_publication.py` checks actual publication and source execution; source-publication failures still fail. |
| An extracted call fits the formatter width at column zero but exceeds it after insertion into a method | Format generated snippets at their destination depth and check their unwrapped AST; `r1792_formatting_destination_indentation.py` and `test_generated_code_formatting.py` cover Ruff, Black and execution. |
| A clean configured mypy check fails when reachability probes explicitly target excluded tests and their imports | Filter probe requests per checker before constructing the batch; `test_mypy_judged_as_configured.py` keeps covered extraction and the clean check while excluded imports contain syntax unavailable at the configured target. |
| Moving `self.__value` into another lexical class loses Python's private-name mangling | Reject private-name extraction across lexical classes; preserve same-class extraction. Read-only private properties prevent tests from accidentally accommodating the wrong attribute. |
| `[xs for xs in xs]` resolves its first iterable in the containing scope | Correct comprehension evaluation order and scope isolation; execute list/set/dict/generator cases. |
| Assignment expressions in comprehensions leak bindings to their containing scope | Reject these candidates until their flow is represented; ordinary comprehensions remain useful. |
| Callbacks rebind imported globals or closure cells between reads | Reject snapshots of visibly rebound bindings, including caller parameters captured by nested functions. Preserve tested read-only closures/imports. Detect direct calls to selected namespace-reflection operations; aliased/dynamic reflection and opaque external rebinding remain outside the model (aliases bound by import or assignment have been resolved since the fifth audit; fixtures r124, r127, r128). |
| Extracting a loop-body slice moves `break`/`continue` outside its loop | Reject loop transfers without an enclosing loop in the extracted block. Whole internal loops remain eligible. |
| A method receiver is also an explicit generalized operand | Remove only the original receiver parameter position when converting a helper call to method dispatch. Do not remove an arbitrary argument named `self`. Monte Chess's own tests exposed this defect. |
| Hatch `src` discovery emits `src.humanize` instead of `humanize` | Recognize verified Hatch layouts, preserve named setuptools package prefixes, and reject declared unsupported backend configurations. Actual built wheels establish the import names. |
| Rendering a proposal mutates its helper AST/name; call construction aliases input expressions | Deep-copy materialization and call ASTs. Repeated rendering gives the same result and leaves the proposal unchanged. Generated proposals record source digests; immutable byte plans reject stale inputs. |
| Python 3.10 tokenization hides helper names in f-string expressions | Rename resolved AST names using UTF-8 byte positions, preserving surrounding text. Verified historically on 3.10 and 3.13; the release minimum is now 3.11. |
| Global token replacement changes unrelated object attributes or shadowing locals | Resolve lexical module bindings, preserve unrelated names, and reject unsupported class/nested or dynamic cases visibly. |
| A file-qualified rename leaves other modules importing a deleted name | Repair importing modules across the target, preserving their local aliases and re-export names. Test direct/relative imports and module aliases. |
| A later invalid rename or second-file write error leaves earlier edits applied | Stage a complete rename/refactor batch; atomically replace each file; roll back caught failures. Test I/O errors, KeyboardInterrupt, SystemExit, process death, recovery failure, conflicting external edits, and durability faults. |
| A pending transaction in a child directory is missed by a larger parent batch | Inspect every affected path's ancestor journals before starting. Recovery refuses conflicting target bytes. |
| An unrelated ancestor `.git` directory becomes a guessed Python import root | Anchor unconfigured paths at the explicit source directory or classic package ancestry; Git location alone cannot define module names. Test real imports from flat and packaged source trees. |
| CRLF normalization makes unchanged input appear stale | Capture original bytes independently of rendered source; verify execution and on-disk result. |
| Copying directly into a new destination leaves a partial tree after failure | Copy into a private sibling before publishing the completed copy; preserve symlinks without following their targets. |
| Unexpected compiler exceptions become silent candidate rejection | Expected unsupported extraction has a distinct exception; unexpected unifier/extractor/scope failures propagate. Fault-injection tests assert the failure reaches the caller. |

## October proposal and cache regressions

The post-1.792 changes add the following permanent executable coverage. These
are supported boundaries and regression evidence, rather than a claim that all
Python programs or a future release have been certified. The earlier review
results below remain tied to their original sources and environments.

| Boundary | Repair and executable evidence |
|---|---|
| Equal-valued constants at different positions were conflated | Substitute exact occurrence paths and reuse only matching complete caller columns. `test_occurrence_constants.py` and `test_occurrence_constant_cli.py` cover useful extraction, type distinctions and independent positions. |
| Moving literal occurrences changes compiler-pool identity | Verify compiler/source provenance, compound pools and formatted-string parts. `test_compiler_literal_pools.py`, `test_fstring_literal_pools.py` and `test_literal_byte_provenance.py` cover identity and conservative refusals. |
| Eager thunk parameters retain opaque temporaries longer than the original expression | Require immutable results at every caller before inlining. `test_thunk_result_lifetimes.py` compares callbacks, finalizers and early errors through the actual CLI. |
| Parameter discovery order prevents safe leading-thunk inlining | Order only contiguous certified slots within each positional segment. `test_thunk_parameter_ordering.py` and `test_thunk_ordering_cli.py` retain signature, effect, ownership and unsafe-extra-caller controls. |
| A signature fallback hides a required Optional refinement | Associate checker diagnostics with original operands and declared obligations before allowing `Any`. `test_optional_converter_narrowing.py` exercises both checkers, useful nullable controls and actual typed CLI refusals. |
| A fresh local initialized in an IF cannot reach continuation code through the helper | Certify original sites, normal-exit outputs and aligned return order, keeping calls branch-local. `test_if_binding_transfer.py` and `test_if_fresh_bindings_cli.py` preserve false-path unbound errors and ownership. |
| An inlined comprehension's captured target changes its containing cell | Keep affected source-associated sites in their original frame, including evaluated defaults and nested generators. `test_captured_comprehension_cells.py` and `test_comprehension_cell_capture_cli.py` exercise native 3.11–3.13 behavior and useful uncaptured companions. |
| Cached analyses outlive their source or warning policy | Bound immutable facts to their verified owner and context, bypass custom source subclasses, and reprove admissions. `test_if_transfer_source_facts.py`, `test_pair_if_proof_order.py`, `test_lexical_fast_path_memo.py` and `test_return_source_uses.py` cover disabled, mutation, fork and cleanup paths. |
| Reading mapping values changes LRU order during view iteration | Snapshot iterator keys without suppressing normal value promotion. `test_bounded_cache_views.py` covers keys, values, items and mutation. |
| A raw f-string literal on CPython 3.12 is conservatively treated like a warning-capable raw format specification | Track per-string OP-brace depth while retaining native warning parsing for uncertain escapes. `test_parsing_warnings.py`, `test_parsing_warning_cache.py` and `test_analysis_sources.py` preserve warning/error/filter behavior. |

The execution oracle also has a measurement boundary. Retained-binding checks
use lexical correspondence rather than subtracting all same-spelled comprehension
targets; the first iterable still reads the containing scope. Unsupported scope
paths and original executions that time out remain uncertified, even when
completed observations match. An instrument correction does not turn an old raw
alarm into accepted product evidence.

## Additional hostile execution battery

A deterministic 30-case battery exercised every accepted proposal and fixed-point compositions. Cases include mutable aliasing, overloaded arithmetic, augmented assignment, exceptional control flow and `finally`, context managers, early returns, mutable defaults, positional-only and keyword-only arguments, Unicode names, generators, loop transfers, nested callbacks, builtin shadowing, comprehensions, and assignment expressions. Fifteen accepted proposals and fifteen per-case applied transformations preserved the observations; a combined fixture also preserved behavior through three successive transformations. Rejected cases remain unchanged.

The ordinary fixture review separately compiles and executes changed functions and direct methods before accepting a golden output. The generic oracle is sampled and still cannot establish arbitrary external effects, complex construction, or deeper returned-callable behavior. Consumer projects' own tests provide independent evidence for actual transformations.

## Filesystem boundary

Each plan stages all original bytes and replacement images before modifying a target. Replacements are atomic per file, not globally atomic across a batch. Journals support rollback after process death; a completed transaction can leave a cleanup journal without invalidating its committed files. Before rollback, recovery validates every manifest record, original backup, and current target.

Apply and recovery require exclusive write access. An adversarial writer injected exactly between a snapshot check and `os.replace` can still be overwritten: portable check/replace is not compare-and-swap. Advisory locking cannot constrain an unrelated editor. This limit is documented rather than hidden behind a claim of concurrent-writer safety. Read only trusted local recovery journals. File modes and content are tested; the application is intended for ordinary POSIX source files, not arbitrary filesystem metadata or special files.

## Performance and isolation

Candidate blocks/signatures are computed once per function and shared by pairing and clustering during analysis. Exact-gate buckets preserve candidate order. Independent exhaustive enumeration over all 26 fixtures confirms the same candidate pairs. An isolated pairing benchmark measured 3.82× improvement for duplicate-heavy functions and 10.75× for diverse functions; these are pairing measurements, not whole-project speed claims.

Profiling the new rebinding guard exposed repeated module scans consuming 94.3% of one fixture analysis. A frozen analyzer-owned hazard summary reduced that same profiled analysis from 97.446 seconds to 6.153 seconds, preserving all 30 proposals and all 446 checked block decisions. The semantic battery also passes after this optimization.

Every engine owns a bounded analysis session. Cached module/scope/function graphs are shared by reference and treated as read-only; `TOWEL_CHECK_AST_IMMUTABLE=1` verifies on every reuse that analysis left the AST unchanged. Content checks defeat same-size/same-mtime edits. Tests cover cache capacity, source-byte budget, working-directory changes, independent engines, invalidation, and mutation poisoning. Each engine and the import-testing harness require sequential use.

Before the rebinding-summary optimization, a large More-itertools module produced thousands of expensive unification candidates and an estimated analysis time above twenty minutes. That exploratory analysis was stopped before writing. The qualifying consumer run refactored a smaller module and ran the consumer's full test suite. Large-project scalability remains a limitation, even with faster candidate generation.

## Final verification

Final interpreter, consumer, artifact, and scan results for that round are recorded in the [historical alpha audit](OPEN_SOURCE_AUDIT.md); the current disposition and evidence are in [PRODUCTION_READINESS.md](PRODUCTION_READINESS.md). Evidence files preserve the commands, counts, source manifests, and original counterexample paths. No claim of production stability or universal preservation is made.

The final concurrent interpreter matrix exposed a test isolation defect: regression copies shared the system temporary parent and therefore its transaction lock. Each stability run now uses a private temporary directory; the runtime correctly rejected the conflicting writer.

## Second review — production readiness, September 13, 2026

A second round of executable counterexamples, followed by seven public
consumer projects run under the CLI defaults and then the 39-project
ecosystem check (`scripts/ecosystem_check.py`), found the defects below. Each
is repaired and covered by a fixture in `tests/hostile_cases` or
`tests/hostile_crossfile`, which execute before and after fixed-point
refactoring and assert identical program output.

| Counterexample | Repair |
|---|---|
| `k in d` unified as equal while `d[k]` and `d[k + 1]` were parameterized; the template substituted the parameter at both positions | Every replacement is verified by instantiating the helper with the call's arguments and comparing against the original block up to renamed binders. Disagreement between unification, substitution, and renaming now rejects the proposal. |
| `self.email` versus `self.phone` evaluated once at the call site instead of at each read; properties with effects and conditional reads reordered | Only names, literals, and containers of those are hoisted. Other expressions become zero-argument thunks evaluated inside the helper at the original position. |
| A block assigned `factor`, which a closure defined earlier read through a cell; the helper assigned its own local | Reject blocks that rebind a name read by any nested scope outside the block, and blocks whose own closures read a name the caller rebinds afterwards. |
| `del x` and `except ... as e` unbound a helper local; the caller's variable survived | Reject deletion, explicit or implicit, of a name bound before the block or declared global/nonlocal. |
| `match` capture names were unknown to scope analysis and passed as undefined arguments | Match patterns bind in the scope analyzers and the binding collector. |
| A block beginning with `global counter` took the declaration into the helper; the caller's later `counter += 1` became a local write | Reject blocks whose scope declarations are still referenced outside them. |
| `seq[start:stop]` versus `seq[i]` parameterized a slice and rendered `lambda: start:stop` | Slices and starred items are never parameterized. |
| A `_lazyclassproperty`-decorated method received `cls`; the helper was emitted as an instance method and called through the class with one argument too few (pyparsing) | Receiver dispatch is used only when every decorator is known to preserve the receiver; otherwise the helper is module-level with the receiver passed explicitly. Materialization also verifies every generated call binds to the helper's signature. |
| Clustering added a replacement nested inside a block already replaced; the write failed with overlapping ranges (toolz) | Cluster candidates may not intersect any covered range. |
| On a second fixed-point pass, a fresh `__param_0` collided with a helper parameter of that name; call generation raised IndexError (boltons) | Generated parameter names skip every identifier the blocks mention; duplicate signatures are refused. |
| Flit-packaged projects were refused in directory mode (boltons, markdown-it-py) | Flit's single module is located from `[tool.flit.module]` or the project name, beside `pyproject.toml` or under `src`. |
| Each block's live variables were an independent set, so a second call unpacked the helper's tuple in a different order or under other names that alpha-renaming had unified (boltons: 53 URL tests, traceback frames) | The union of live variables is ordered by the template's names and mapped to each block through the renames; the instantiation check compares assignment targets with the helper's return. |
| A block that returned early and also bound live variables was rendered as an assignment, so `return self` became `cls = self` (boltons cachedmethod) | Such blocks are rejected; the instantiation check refuses an early return alongside returned variables and requires a `return` call for helpers that return early. |
| A docstring line beginning with `import` placed the cross-module import inside the docstring (boltons tbutils) | Import position comes from the parsed module: after the docstring and leading imports. |
| Two modules each defined `_extracted_func_4` because counters were seeded only from files touched by one proposal (boltons dictutils/fileutils) | Counters consider every file in the analysis, so helper names are unique across the project. |
| A list or set display was classed as pure and hoisted eagerly, so `acc.append([])` inside a loop appended one shared list every iteration | Only tuples of names and literals are eager; every other display is a thunk evaluated in place. |
| An assignment expression inside a parameterized expression would bind its target in the thunk's scope rather than the caller's | Expressions containing a walrus are never parameterized. |
| Two local classes with the same name were treated as one, so a method helper landed in the wrong class (cachetools) | Method insertion requires a unique module-level class; materialization fails rather than silently falling back to module level. |
| A tab-indented class received a space-indented method, and the file no longer compiled (pathspec) | Helpers take the class body's own indentation character and unit. |
| A free variable bound only on some path before the block, and read only on some path inside it, was read eagerly at the call and raised `UnboundLocalError` (glom `err`) | A definite-assignment analysis passes locals that are not certainly bound as thunks. |
| The same for a parameter whose argument was a bare local name bound only inside a `try` body (glom `cur`/`ret`) | Uncertain name arguments go through the same definite-assignment rule as free variables. |
| A direct `warnings.warn(stacklevel=...)` inside the block reported the helper's caller one frame off (pluggy) | Direct `warnings.warn` with `stacklevel` and frame-inspection calls are rejected; pluggy's indirect case is the documented `BROKEN_KNOWN` in the ecosystem check. Since then: every `warnings.warn`, any `stacklevel=` call, and a frame read anywhere in the enclosing function decline the block (r123–r129). |
| A queued proposal whose file an earlier application had changed aborted the whole batch with "Stale proposal" (pygments, pyflakes) | The fixed-point loop drops the stale proposal, invalidates its files, and re-analyzes them; the post-application filter considers every participating file. |
| A function nested inside a method was treated as a method of the lexical class: its first parameter became the receiver, so `decorator(f)` produced `f._extracted_func_6(...)` (click) | A function is a method only when the scope analyzer places it directly in a class body. A nested function keeps the class for name mangling but gets no receiver, and a helper without a method context stays at module level. |
| An annotated assignment with a value, `captured_style: Optional[X] = None`, was not counted as a binding, so the helper returned only the other variable and the caller read it unbound (wcwidth) | Annotated assignments and assignment expressions bind their targets in both the reassignment classifier and the block binding collector, so they take part in live-variable returns. |
| A block that began at an `elif` was extracted and its call rendered as a sibling statement after the outer `if`, so the branch ran unconditionally; the generated template compiler emitted unbalanced parentheses (jinja2). The nested_structures golden had recorded the same misplacement, preserved only by mutually exclusive type tests. | An `elif` is never a block start; its body and its own branches remain candidates. The golden was regenerated. |
| Analyzing one 2,167-line test module ran for more than nine minutes: every safety guard re-walked the whole enclosing function for each of 444,250 candidate pairs (pyflakes) | Block guards are memoized per (guard, function, block), since a block takes part in every pair it forms. |
| A variable bound only inside a branch that raises, `if x is None: msg = ...; raise ValueError(msg)`, was returned by the helper, which reached `return msg` unbound on the path where the original fell through (platformdirs) | A helper may return a variable only when it is definitely bound at the block's exit or entered as a parameter; otherwise the proposal is rejected. |
| A helper that became a method of one test class was also called, through `self`, from identical blocks in sibling classes that the clustering pass had gathered from the same file (pyflakes) | When the pair's blocks sit in classes, a cluster candidate must be a method of one of those classes with the same receiver kind; blocks elsewhere in the file keep their code. |
| `fstring_rules(ttype)` is defined in a lexer class body and called while that body runs; its first parameter was taken for the receiver, so the helper became a method of the common base class and the call read `ttype._extracted_func_1(String)` on a token object (pygments) | An instance method whose first parameter is not named `self` has an unknown receiver: its helper stays at module level and the parameter is passed explicitly. |
| `gen_rubystrings_rules()` takes no parameters and runs while its lexer class body executes; the missing first parameter defaulted to `self`, so the helper became a method of the base lexer and the call read `self._extracted_func_3(...)` where no `self` exists (pygments) | A class-body function with no positional parameter has nothing to dispatch on; its helper stays at module level. |
| Two blocks differing only in `from jsonschema import X` were unified: an import alias is not an expression, but a differing primitive field parameterized the whole alias node, and the instantiation check alpha-renamed the imported name as if it were a binder, so a second fixed-point pass built a helper importing the template's name for every caller (jsonschema) | Only expressions may become parameters; an import's name is renamable only through `as`, in both unification and the instantiation check. |
| An import inside a block binds a name the caller reads afterwards, and the binding collectors did not count imports, so the helper did not return it (jsonschema `Validator`) | Imports bind their aliases, or the first component of a dotted name, in both the reassignment classifier and the block collector. |
| `self.body: list[NodeNG] = []` inside a method: `NodeNG` is imported only under `TYPE_CHECKING`, yet it was passed to the helper as a free variable, so the call raised `NameError` where the original never evaluated the annotation (astroid) | Inside a function body no annotation is evaluated, whatever the target; annotations contribute no free variables, are neither compared nor parameterized by unification, and are ignored by the instantiation check. |
| `frame, stmts = self.lookup(self.name)` inside a block: the binding collector recorded only bare-name targets, so the unpacked names were not returned and the caller read `frame` unbound (astroid) | Assignment and `with` targets bind every name inside a tuple, list, or star. |
| Two nested functions of one outer function shared a block, so the helper was inserted into that outer function; a third occurrence in a module-level function of the same file was clustered onto it and called a name that does not exist at module level (prompt_toolkit) | When the helper's home is the pair's deepest common enclosing function, clustered call sites must lie inside that function. |
| The deepest common enclosing function was found by comparing ancestry *names*, and two classes each had an `_all_children` method with nested duplicates, so the helper went into one class's method while the other class's method called it (prompt_toolkit) | The insertion function must be the one function of that name whose source span encloses both blocks' functions, and clustered sites must lie within that span; otherwise the helper stays at module level. |
| `if self.test == "graph": if num1 != num2: return False / elif not num1 >= num2: return False` followed by further checks was extracted as a value-producing helper called by `return helper(...)`, so on the paths where neither branch returned the caller returned `None` instead of continuing; `nx.is_isomorphic` answered False for isomorphic graphs (networkx, 540 tests) | Complete return coverage now means every path leaves the block by return, raise, break or continue, decided by the definite-assignment analysis; a branch that merely contains a return no longer counts. |
| Two duplicated blocks sat in nested handler classes inside one test's `get_handlers`, and another test class had a `get_handlers` too; the helper is placed inside its blocks' common enclosing function by name, and the name resolved to the wrong `get_handlers`, so the definition landed in an unrelated method and the call sites raised `NameError` at runtime (tornado `IncorrectContentLengthTest`, 2 tests) | Every free variable is already a parameter, so a module-level helper is equally correct; the engine hoists the helper to module level whenever its enclosing function's name is not unique in the file. Fixture `r101_same_named_method_forces_module_helper`. |
| Two protocols each define a `BaseEndpoint`, and subclasses in each import their own; the common-ancestor search resolved a base name by matching any class of that name in the project, so a helper for blocks in the OAuth 2 subclasses was inserted into the OAuth 1 `BaseEndpoint` and every OAuth 2 endpoint raised `AttributeError` (oauthlib, 77 tests) | A base name is resolved as the referencing module would: a class of that qualname in the same module, else the class in the module named by one of the module's own unconditional imports (relative, absolute, aliased, or dotted through a module import); anything else contributes no ancestor. Cross-file fixture `xf9_same_named_base_class` and `tests/test_import_resolution.py`. |
| A third occurrence of an accepted helper's block bound `edge_id`, read later in its function after a *conditional* rebinding; the clustering pass's orphan check subtracted every name rebound anywhere afterwards, so the site joined the cluster with no return and the read raised `UnboundLocalError` (networkx GEXF, 8 tests) | A later read of a name the block binds is safe only when every path from the block's end to that read rebinds it first, decided by the definite-assignment analysis; otherwise the occurrence keeps its code. |

Cross-file fixtures confirm that a block reading a module-level function,
class, import alias, or `__file__` with a different meaning in each module
receives that object from the caller rather than resolving it in the helper's
module.

## Third review — September 17–19, 2026

The 141-project corpus run of September 17 (the first rows, with the
repairing commit) and the fifth audit's executable counterexamples, property
tests and harness of crafted inputs (the rest) found the defects below. Each
is repaired and covered by a fixture in `tests/hostile_cases` (r102 to r145)
or `tests/hostile_crossfile` (xf11 to xf15); a fixture marked *rejected* is
one the engine must now leave unchanged, the rest are transformed with
identical program output.

| Counterexample | Repair |
|---|---|
| An 86-character generated call under Black's default line length where the project declares 79 in `setup.cfg` (pycodestyle's dog-food test) | The formatter follows the line length the project declares in any tool section (`49af7c5`). |
| `memoryview[int]`, copied from tornado's own signatures, written bare raised `TypeError` at import where `memoryview` is not generic | A subscripted annotation is written bare only when it evaluates at definition time (`33ea6d2`). |
| A union of two forward references was written `'A' \| 'B'`, a `TypeError` at definition (Towel on itself) | The union is quoted as one string (`9b4062f`). |
| With the output directory beside the original clone, the cycle guard resolved the package's absolute imports against the original, where the closing helper import did not exist; `sphinx.transforms` broke on import | A package's own absolute imports are resolved inside the tree being refactored (`9b4062f`). |
| Inconsistent subtype verdicts from mypy let every member of a union absorb every other, emptying it; `_joined` raised `IndexError` (sphinx) | A member absorbs another only on a definite `True` (`c3ddf01`). |
| The import sorter reordered imports under `if TYPE_CHECKING:` and the guard refused the whole file (trio) | The guard allows nested reordering and keeps the file as assembled when a sorter does anything else (`4a58da2`). |
| A helper hosted in a submodule that does `from . import name` was imported by the package initializer, which the submodule then imported half-initialized (beautifulsoup4, invoke) | `from . import name` is an edge to the package `__init__`, the cycle search starts from the host's package initializers, and the initializer the submodule already imports is the host (`7fadbbc`). Fixture xf11; xf12 pins a cycle that runs only through package initializers, where the helper moves to the participating module that closes none. |
| With Black on, a forwarding helper wrapped over the three-line minimum paired with another of its shape and extracted a third, without end (h2) | The trivial-helper filter recognizes assign-then-return and unpack-then-return forwarders; mypy's module names for a non-identifier directory are kept out of annotations (`98aa37b`). |
| A reuse target preceded by `@overload` stubs was verified against the first stub (rfc3986) | The last definition is the runtime binding (`bc55b75`). |
| Two blocks differing only in a lambda parameter's name (`lambda value: value * factor` against `lambda other: ...`) or an assignment expression's target (`found :=` against `hit :=`) were declined | The instantiation check renames lambda parameters within their own lambda, and walrus targets are block-level binders for the unifier. r103, r104. |
| A lambda created in the block over the loop target `x`, which the caller rebinds after the block (`x = 99`): the closures kept the helper's cell where the original saw the rebinding | A closure defined inside the block whose free name the caller rebinds afterwards declines the pair, whether the block bound the name or read it. r105 (rejected). |
| `sorted(dir())` in the block listed the helper's locals instead of the function's | Argument-free `dir()` is a namespace read like `locals()` and `vars()`. r106 (rejected). |
| A module global nothing binds (`MISSING_A`), read only under `if flag:`, was passed eagerly and raised `NameError` at every call | A bare name is hoisted only when the call site resolves it on every path, and passed as a thunk otherwise. r107. |
| Repeated passes over identical functions that bind a live variable stacked helpers into forwarder chains, each returning the next one's result | A helper returning live variables admits every same-file site whose call assigns them; a proposal that would reduce a helper an earlier pass inserted to a forwarder is declined (`existing_helper_becomes_forwarder`). r108 (four sites, two reading a second name). |
| Twelve name shapes passed eagerly where the original read them only on some path: a failed optional import, a `TYPE_CHECKING` import, a module-level `except ... as` name, an unmatched `match` capture, a class attribute read bare in a method (of a module, nested, or function-local class), an enclosing function's name bound later, deleted, or bound conditionally, a module `def`, class or import bound after the call, a comprehension variable, and a lambda parameter | `available_argument_names` is rebuilt on control flow: a name is eager only when definitely bound at the site (locals bound on every path before the block, module names bound on every path before the function's top-level statement and never deleted, enclosing bindings made before the inner definition); the rest are thunks. A comprehension variable and a lambda parameter are binders, not free names. r109 to r122. |
| `eval("total + doubled + k")`, `sorted(locals())` or `dir()` after the block saw the helper's frame, and an aliased spelling (`e = eval`, `bi.eval` through `import builtins as bi`, `from warnings import warn as w` with `stacklevel`) slipped past the guard | The frame-reading builtins, `eval`/`exec`, `sys._getframe` and `inspect.currentframe` anywhere in the enclosing function's own scope decline the block (`frame_read_in_function`); aliases bound by import or assignment are resolved to a fixed point over the module. r123 to r128 (rejected). |
| Two sites calling `warnings.warn("plain")` without `stacklevel` became one: the warnings registry deduplicates per call site, so the second run's warning vanished | Every `warnings.warn`, in any spelling, and any call with a `stacklevel=` keyword decline the block. r129 (rejected). |
| A resource or finalizable object bound in the block was finalized when the helper returned, changing later observations | A name bound from an expression containing a call is returned and rebound at the site, including ordinary factories and aliases (`lifetime_bound_names`). Multiple results retain their original compiler local-slot order; incompatible occurrences are declined. r130, r131, `r1792_factory_finalizer_continuation`, `r1792_factory_finalizer_order`. |
| An aliased or custom suppressing manager left a local unbound, but extraction read it eagerly outside its conditional branch | Definite assignment and binder observability assume any context manager may suppress exceptions, including a later manager's entry failure. `r1792_aliased_suppress_conditional_read` and the generated binder-observability battery. |
| A naming sidecar write failed after successful source publication, producing a failure exit despite changed source | Naming metadata is optional; write failures report successful source publication with a warning. Real in-place/out-of-place collisions and injected I/O failures are exercised in `test_release_audit_regressions.py`. |
| An async comprehension in the block moved into a synchronous helper, which is a `SyntaxError` | Async comprehensions decline the block. r132 (rejected). |
| A form feed, U+2028, `\x1c` or `\x85` in a comment or string above the block: `str.splitlines` counts them as line ends and the parser does not, so every splice below shifted by a line | Sources are split on LF alone (`source_text.source_lines`), matching the tokenizer's line numbers; a literal round trip is pinned too. r133 to r139. |
| A shared free name nothing binds, read only on a branch no run takes, was hoisted into an eager argument and raised `NameError` at every call (found by the new property test); a helper defined below its callers and called once at import time raised the same way | A shared free variable follows the same rule as a differing argument: eager only when the site resolves it on every path, else a thunk; a same-module helper reads a module name bare. r140, r141. |
| Module data a callback rebinds through `global` between the block's two reads was declined (`module_data_lookup`), and a same-spelled local at a third site could have joined a helper that reads the module's name | A free name both sites resolve at module scope, or nowhere, is read bare by a same-module helper; a clustered occurrence whose same-spelled name is a local of its function does not join. r142, r143. |
| `__class__`, the cell zero-argument `super()` reads, is not a module name; a method helper hosted in the base class would have read the base's | `__class__` stays a parameter of a method helper. r144. |
| `gf = s._getframe` then `gf().f_code.co_name` inside the block named the helper | A name assigned a frame- or stack-reading function is an alias of it; every block calling one is declined, like the direct spellings. r145 (rejected). |
| Two modules that neither import each other and both print at import time: hosting the helper in either makes importing one run the other's print | A host whose import would run module code the borrower's imports do not already run is refused (`import_time_effects`); a module-level helper may move to a participating module without that. xf13 (rejected). |
| A script whose `print("loading app")` precedes its imports received the helper import above it | A helper import goes after the module's last leading import (after the docstring when there are none), so the leading statement keeps its place. xf14. |
| `_winconsole.py`, importing `msvcrt` and imported by the package only under `sys.platform == "win32"`, hosted a helper for `shop.cli`, which then raised `ModuleNotFoundError` on macOS; `ctypes.windll`, `signal.CTRL_C_EVENT` and `os.startfile` did the same (round 4) | What the documentation places on some platforms or versions only is a requirement like an absent package (`known_platforms`, `new_import_requirement`), and a module the program imports only under a condition hosts only for a borrower that already loads it (`conditionally_imported_host`). `tests/test_platform_only_hosts.py`. |
| A borrower patching `time.sleep` after its imports got the helper import above the patch, so the host bound the unpatched `sleep`; a module with no docstring or import got the import above its `#!` line or its encoding declaration (round 4) | The import goes after every statement ahead of the first definition that imports or can run code, and never above a `#!` line, an encoding declaration, a file-wide `# type: ignore` or the leading comment block; a write that would change how Python decodes the file is refused. `tests/test_import_position.py`. |
| oauthlib (1.732 candidate ecosystem run): a same-file pair's helper hosted in a shared ancestor class defined in `introspect.py` read `BearerToken` bare, a name only `pre_configured.py` imports, and 55 tests raised NameError | When placement puts a helper that reads module names bare into another module, the pair is decided again with every name a parameter. xf15. |
| A block starting at the second statement of a `;` line (`a = n + 1; b = a * 2`) was replaced with its whole line, deleting `a = n + 1`, and one ending at the first statement of a line deleted the statement after it (1.772 audit) | The call replaces exactly the block's text, from its first statement's column to its last one's, and keeps what else its first and last lines hold, including a one-line compound body's header and a backslash continuation (`splicing.py`). `r7sp_block_starts_after_a_semicolon`, `r7sp_block_ends_before_a_semicolon`; a property splices every run of statements of generated `;`-heavy modules and compares trees. |
| A thunk the helper evaluated after a lambda's default, a set display's hashing, `[*x]`, or a read of a global nothing binds was passed eagerly, so its effect moved in front of theirs (1.772 audit); one in dead code after a `raise` was evaluated at the call although the original never reached it | `thunk_inlining._PrefixNames.after` checks each step before the thunk. An unproven name read, an operation that can call user code or raise, or a store visible outside the frame ends the prefix. The `r7sp_thunk_after_*` fixtures cover each shape and a thunk in dead code after a `raise`. A property test runs the expressions the inliner passes over with objects that record their use. |
| A tool directive on a line a block shares with a statement that stays (`a = 1; b = 2  # noqa: E702` with the block at `b`) moved into the helper, so ruff reported E702 on the call's line and an unused `noqa` in the helper; one after a statement the block ends before stayed on the call's line and was copied into the helper, where coverage.py then excluded the call | Such a pair is declined (`directive_on_shared_line`) for every directive form, and for a line coverage excludes; a plain comment there still moves. `r7sp_directive_on_a_shared_line`. |
