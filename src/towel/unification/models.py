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

"""Data models for the anti-unification refactoring system: parsed and
analyzed modules, functions and classes with their context, candidate block
pairs, the helper template and clustered-site records, replacements and
proposals, applied changes, and the typed reasons a pair is declined.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import (
    TYPE_CHECKING,
    Dict,
    List,
    Literal,
    Mapping,
    NamedTuple,
    Sequence,
    Optional,
    Set,
    Tuple,
    Union,
    FrozenSet,
    Hashable,
)
import ast
import hashlib
import re

from ..canonical_ast import canonical_dump
from .block_comments import HelperComments, SiteComments
from .splicing import BlockColumns

MethodKind = Literal["instance", "classmethod", "staticmethod"]
"""How a helper placed in a class binds its receiver."""


@dataclass
class CodeBlockPair:
    """Represents a pair of potentially duplicate code blocks."""

    file_path: str
    function1_name: str
    function2_name: str
    block1_range: Tuple[int, int]
    block2_range: Tuple[int, int]
    block1_nodes: List[ast.stmt]
    block2_nodes: List[ast.stmt]
    file_path2: str
    # The class and enclosing function of each block's function, when it has them.
    class1_name: Optional[str]
    class2_name: Optional[str]
    enclosing_function1_name: Optional[str]
    enclosing_function2_name: Optional[str]
    function1_ancestry: List[str]
    function2_ancestry: List[str]
    scope_analyzer1: "ScopeAnalyzer"
    scope_analyzer2: "ScopeAnalyzer"
    root_scope1: "Scope"
    root_scope2: "Scope"
    source1: str
    source2: str
    function1_node: "FunctionNode"
    function2_node: "FunctionNode"

    @property
    def is_cross_file(self) -> bool:
        """Whether the two blocks live in different files."""
        return self.file_path2 != self.file_path


@dataclass
class MethodInfo:
    """Describes how a function participates as a method within a class."""

    kind: Optional[MethodKind]
    implicit_param: Optional[str]
    # False when a decorator or special method name makes the receiver's
    # meaning unknowable statically; such blocks get module-level helpers.
    receiver_known: bool = True


@dataclass
class ClassInfo:
    """A class statement found during analysis: its name, dotted qualname, and file."""

    name: str
    qualname: str
    file_path: str


@dataclass
class ClassInsertionPlan:
    """The class holding both duplicates that takes the helper, and how it binds the receiver."""

    class_name: str
    file_path: str
    method_kind: MethodKind
    implicit_param: Optional[str]


@dataclass(frozen=True)
class ClusterContext:
    """Where a clustered call site sits: its class, and how its function binds a receiver."""

    class_name: Optional[str]
    method: MethodInfo


@dataclass(frozen=True)
class HelperHome:
    """Where a helper is placed: the file, and the class or function within it that hosts it.

    ``method_param_name`` is the helper's own receiver parameter when it
    becomes a method; a call site's ``implicit_param`` (see
    ``Replacement``) is the receiver name in the method that hosts the call.
    """

    file_path: str
    insert_into_class: Optional[str]
    insert_into_function: Optional[str]
    method_kind: Optional[MethodKind]
    method_param_name: Optional[str]


@dataclass(frozen=True)
class ArgumentHandoff:
    """Certified whole-body parameter ownership, copied only while rendering.

    Parameters are in compiler cleanup order; the caller transfers their
    reversed tuple to the helper's final parameter. AST/source identities
    prevent applying a certificate to a different function or call.
    """

    parameters: Tuple[str, ...]
    box_name: str
    captures: Tuple[Tuple[str, str], ...]
    function_name: str
    function_line: int
    function_dump: str
    call_dump: str
    helper_name: str
    module_dump: str


class ExpressionPlace(NamedTuple):
    """Where the expression a call replaces stands, as its syntax tree node records it.

    ``line_range`` and ``columns`` of the replacement may reach further, over
    parentheses that only grouped the expression. ``exact_truth`` says the
    helper returns ``True if E else False`` for this expression ``E``.

    ``statement_line`` is the first line of the statement that holds the
    expression (of the whole ``if`` for an ``elif``), where a type checker
    can be asked what the expression's names are. ``comprehension_iterables``
    gives, for each variable a comprehension around the expression binds by
    name, the iterable it ranges over: the variable does not exist at that
    line, and an element of its iterable has its type.
    """

    start: Tuple[int, int]
    end: Tuple[int, int]
    exact_truth: bool = False
    statement_line: int = 0
    comprehension_iterables: Tuple[Tuple[str, str], ...] = ()


@dataclass
class Replacement:
    """Represents a replacement call to the extracted function/method."""

    line_range: Tuple[int, int]
    node: ast.stmt
    file_path: Optional[str] = None
    class_name: Optional[str] = None
    method_kind: Optional[MethodKind] = None
    implicit_param: Optional[str] = None
    # The comments of the block this call replaces, which move into the helper.
    comments: SiteComments = SiteComments()
    # Where the block begins on its first line and ends on its last. Those
    # lines can hold statements the block does not (``a = 1; b = 2`` with
    # the block at ``b``, or ``if x: b = 2``), and the splice keeps them.
    # Every block the engine finds records its columns; None stands for a
    # block of whole lines, as a replacement built by hand is.
    columns: Optional[BlockColumns] = None
    argument_handoff: Optional[ArgumentHandoff] = None
    # Set when the call replaces an expression inside a statement
    # (``expression_sites``), not statements: ``node`` is then the call as an
    # expression statement, written where the expression stood, and its value
    # is used there.
    expression: Optional["ExpressionPlace"] = None


GENERATED_HELPER_NAME = re.compile(r"_{1,2}extracted_func(?:_\d+)?")
"""The names the materializer gives helpers, until ``rename-helpers`` gives them meaning."""


def is_generated_helper_name(name: str) -> bool:
    """Whether ``name`` is one this tool gave a helper it inserted."""
    return GENERATED_HELPER_NAME.fullmatch(name) is not None


@dataclass(frozen=True)
class ReusedFunction:
    """An existing module-level function that one duplicate site is the whole body of.

    The proposal leaves this function untouched and rewrites the other sites to
    call it, so no helper is emitted. ``line_range`` spans the definition so
    overlap filtering keeps competing proposals from editing it underneath.
    """

    name: str
    file_path: str
    line_range: Tuple[int, int]


@dataclass
class RefactoringProposal:
    """Proposed refactoring."""

    file_path: str
    extracted_function: ast.FunctionDef
    replacements: List[Replacement]
    description: str
    parameters_count: int
    return_variables: List[str] = field(default_factory=list)
    insert_into_class: Optional[str] = None
    insert_into_function: Optional[str] = None
    method_kind: Optional[MethodKind] = None
    method_param_name: Optional[str] = None
    source_digests: Tuple[Tuple[str, str], ...] = ()
    # When set, ``extracted_function`` is that existing definition (for display)
    # and every replacement already calls it by name; nothing is inserted.
    reused_function: Optional[ReusedFunction] = None
    # The call sites declare types, so parameters the copied annotations left
    # bare may be filled by a type inferrer when the proposal is applied.
    wants_type_inference: bool = False
    # ``(module, name)`` pairs an inferred annotation needs imported into the
    # helper's module, such as ``typing.Any``; filled when the proposal is applied.
    required_imports: Tuple[Tuple[str, str], ...] = ()
    # ``(module, name)`` pairs an annotation needs that must not run at import
    # time: the helper's module may not import them without closing a cycle,
    # and a name wanted only by an annotation never needs to exist at runtime.
    type_checking_imports: Tuple[Tuple[str, str], ...] = ()
    # Imports and type-variable declarations belonging to this annotation
    # variant. Rendered before a fresh module helper or the host of a method;
    # annotation fallbacks must drop this preamble along with its annotations.
    helper_type_declarations: Tuple[ast.stmt, ...] = ()
    # The comments of the sites' blocks the helper carries (``block_comments``).
    helper_comments: HelperComments = HelperComments()
    observed_return_any: bool = False
    """The checker revealed Any for a result; do not mistake that fact for failed inference."""


@dataclass
class RawModule:
    """A module read and parsed, before scope analysis."""

    file_path: str
    source: str
    tree: ast.AST


@dataclass
class ParsedModule(RawModule):
    """A module with its scopes analyzed: what the pipeline's later phases consume."""

    scope_analyzer: "ScopeAnalyzer"
    root_scope: "Scope"
    class_infos: List[ClassInfo] = field(default_factory=list)
    source_digest: str = field(init=False, repr=False, compare=False)
    """SHA-256 of ``source``, computed once here for every consumer of the module."""

    def __post_init__(self) -> None:
        self.source_digest = source_digest_of(self.source)


def source_digest_of(source: str) -> str:
    """The SHA-256 hex digest of a module's source text."""
    return hashlib.sha256(source.encode("utf-8")).hexdigest()


class FunctionArtifact(NamedTuple):
    """A function (sync or async) discovered during analysis, with its context.

    A NamedTuple so it can be passed straight into the engine's positional
    consumers while still offering named-field access; field order is the
    contract those consumers unpack.
    """

    file_path: str
    node: Union[ast.FunctionDef, ast.AsyncFunctionDef]
    source: str
    scope_analyzer: "ScopeAnalyzer"
    root_scope: "Scope"
    class_name: Optional[str]
    enclosing_function: Optional[str]
    ancestry: List[str]
    source_digest: str = ""
    """SHA-256 of ``source`` when known; empty when the artifact was built by hand."""

    @property
    def module_digest(self) -> str:
        """The digest of the module source, computed here only when the pipeline did not."""
        return self.source_digest or source_digest_of(self.source)


if TYPE_CHECKING:
    from .scope_analyzer import ScopeAnalyzer, Scope


FunctionNode = Union[ast.FunctionDef, ast.AsyncFunctionDef]
"""A function definition of either kind."""

TerminationReason = Literal["fixed_point", "iteration_cap", "time_limit"]
"""Why a fixed-point driver stopped: nothing left to apply, or the cap was reached."""

ParameterKind = Literal["value", "thunk", "lifted", "receiver"]
"""How a helper parameter receives its argument: a plain value, a zero-argument
thunk called where the expression stood, a lambda over block-local names, or
the bound receiver of a method helper."""


class RejectReason(StrEnum):
    """Why a candidate pair was declined; the vocabulary of the rejection trace."""

    BARE_NAME_DIFFERS_BY_MODULE = "bare_name_differs_by_module"
    BUILTIN_ARGUMENT = "builtin_argument"
    BUILTIN_MAPPING_REPLACED = "builtin_mapping_replaced"
    BUILTIN_MAY_DIFFER_BY_MODULE = "builtin_may_differ_by_module"
    CLOSURE_CROSSES_BLOCK_BOUNDARY = "closure_crosses_block_boundary"
    CONDITIONALLY_BOUND_RETURN = "conditionally_bound_return"
    CONDITIONALLY_IMPORTED_HOST = "conditionally_imported_host"
    COROUTINE_EXCEPTION_BOUNDARY = "coroutine_exception_boundary"
    CREATED_OBJECT_ESCAPES = "created_object_escapes"
    RESOURCE_LIFETIME_UNPROVEN = "resource_lifetime_unproven"
    OWNED_BINDING_EXCEPTION_BOUNDARY = "owned_binding_exception_boundary"
    OWNERSHIP_PARAMETER_BUDGET = "ownership_parameter_budget"
    CROSS_MODULE_GLOBAL_DECLARATION = "cross_module_global_declaration"
    EXISTING_HELPER_BECOMES_FORWARDER = "existing_helper_becomes_forwarder"
    FRAME_READ_IN_FUNCTION = "frame_read_in_function"
    FRAME_SENSITIVE_BLOCK = "frame_sensitive_block"
    GENERATOR_BLOCK = "generator_block"
    HOST_HAS_STUB = "host_has_stub"
    IMPORT_CYCLE = "import_cycle"
    IMPORT_TIME_EFFECTS = "import_time_effects"
    IMPURE_EAGER_PARAMETER = "impure_eager_parameter"
    INCOMPLETE_LIFETIME_BLOCK1 = "incomplete_lifetime_block1"
    INCOMPLETE_LIFETIME_BLOCK2 = "incomplete_lifetime_block2"
    INCOMPLETE_RETURN_COVERAGE_BLOCK1 = "incomplete_return_coverage_block1"
    INCOMPLETE_RETURN_COVERAGE_BLOCK2 = "incomplete_return_coverage_block2"
    INSTANTIATION_MISMATCH = "instantiation_mismatch"
    MIXED_RETURN_AND_VARIABLES = "mixed_return_and_variables"
    MODULE_DATA_LOOKUP = "module_data_lookup"
    MOVES_ONLY_BINDING = "moves_only_binding"
    MOVES_SCOPE_DECLARATION = "moves_scope_declaration"
    NARROWING_LOST_AT_CALL_SITE = "narrowing_lost_at_call_site"
    NEEDS_CLASS_BODY = "needs_class_body"
    NESTED_BINDING_ESCAPES = "nested_binding_escapes"
    NEW_IMPORT_REQUIREMENT = "new_import_requirement"
    NEW_TOP_LEVEL_PACKAGE = "new_top_level_package"
    NONLOCAL_SAFETY_SKIP = "nonlocal_safety_skip"
    NOT_STRUCTURALLY_SIMILAR = "not_structurally_similar"
    ORPHANED_VARIABLES = "orphaned_variables"
    OTHER_DISTRIBUTION = "other_distribution"
    PRIVATE_NAME_LEXICAL_CLASS = "private_name_lexical_class"
    REBOUND_EXTERNAL_BINDING = "rebound_external_binding"
    OWNED_BINDING_FRAME_BOUNDARY = "owned_binding_frame_boundary"
    LIFETIME_ORDER_UNCERTIFIED = "lifetime_order_uncertified"
    RELATIVE_IMPORT_ACROSS_PACKAGES = "relative_import_across_packages"
    RETURN_VARIABLES_NOT_ALIGNED = "return_variables_not_aligned"
    RETURN_VERSUS_VARIABLES = "return_versus_variables"
    RUN_BY_PATH_IMPORT = "run_by_path_import"
    SCOPE_DECLARATIONS_DIFFER = "scope_declarations_differ"
    SUPER_IN_CALL = "super_in_call"
    TRIVIAL_FORWARDING_HELPER = "trivial_forwarding_helper"
    TRIVIAL_RETURN_BLOCKS = "trivial_return_blocks"
    UNBINDS_EXTERNAL_NAME = "unbinds_external_name"
    DUPLICATE_PROPOSAL = "duplicate_proposal"
    # The values of ``block_comments.ConflictKind``, which names them.
    DIRECTIVES_DIFFER = "directives_differ"
    DIRECTIVE_ON_ARGUMENT = "directive_on_argument"
    DIRECTIVE_OUTLIVES_BLOCK = "directive_outlives_block"
    DIRECTIVE_AROUND_BLOCK = "directive_around_block"
    EXCLUDED_BLOCK_START = "excluded_block_start"
    DIRECTIVE_ON_SHARED_LINE = "directive_on_shared_line"
    LAYOUT_NOT_KEPT = "layout_not_kept"
    FORWARDED_CALLEE = "forwarded_callee"
    THUNK_OF_POSSIBLY_UNBOUND_LOCAL = "thunk_of_possibly_unbound_local"
    TRUTH_TEST_REPEATED = "truth_test_repeated"
    UNDEFINED_NAMES_IN_CALL = "undefined_names_in_call"
    LITERAL_POOL_BOUNDARY = "literal_pool_boundary"
    UNIFICATION_FAILED = "unification_failed"
    UNADJUSTABLE_STACKLEVEL = "unadjustable_stacklevel"
    REPEATED_STATEMENT_GROUP = "repeated_statement_group"
    UNPROFITABLE_HELPER = "unprofitable_helper"
    UNPROVEN_IMPORT = "unproven_import"
    UNSUPPORTED_EXTRACTION = "unsupported_extraction"
    UNSUPPORTED_SYNTAX = "unsupported_syntax"
    UNSAFE_REASSIGNMENT_BLOCK1 = "unsafe_reassignment_block1"
    UNSAFE_REASSIGNMENT_BLOCK2 = "unsafe_reassignment_block2"
    VALUE_PRODUCING_MISMATCH = "value_producing_mismatch"


@dataclass(frozen=True)
class AppliedChange:
    """One call site rewritten by an applied refactoring: what stood there and what replaced it."""

    helper: str
    path: str
    line: int
    before: str
    after: str


@dataclass(frozen=True)
class BlockBindingSnapshot:
    """Summarized binding data for a block: what it binds, reassigns, and what is bound around it."""

    bound_in_block: Set[str]
    reassigned_in_block: Set[str]
    bound_before_block: Set[str]
    bound_after_block: Set[str]
    initially_bound: Set[str]


@dataclass(frozen=True)
class HelperTemplate:
    """The template helper a clustered occurrence must reproduce to reuse it.

    These values are fixed for a given (pair, extracted helper) and are shared
    across every candidate occurrence tested against that helper.
    """

    pair: CodeBlockPair
    func_def: ast.FunctionDef
    func_def_dump: str
    param_order: Dict[str, int]
    preamble_length: int
    free_vars: Set[str]
    enclosing_names: Set[str]
    is_value_producing: bool
    globals_to_declare: Set[str]
    nonlocals_to_declare: Set[str]
    # Names the template block's call site can resolve (see ``available_argument_names``).
    available_names: FrozenSet[str]
    # What the helper returns, in the template block's spelling, and every
    # name that block binds: a clustered occurrence may read after its block
    # only names that map into the former, and its own block must bind them.
    return_variables: Tuple[str, ...]
    bound_in_block: FrozenSet[str]
    # Shared free names the helper reads as bare module references; an
    # occurrence may join only where every read of them resolves the same way.
    module_names: FrozenSet[str]
    # What the template block's function declares ``global`` and ``nonlocal``:
    # an occurrence may join only where its function declares alike.
    declared: Tuple[FrozenSet[str], FrozenSet[str]] = (frozenset(), frozenset())
    source_parameters: Tuple[str, ...] = ()
    deferred_free_vars: FrozenSet[str] = frozenset()


EXPRESSION_COUNT_PREFIX = "expression "
"""What begins the reason a declined pair of expression candidates is counted under."""


def expression_count(counted: str) -> str:
    """``counted``, a reason as a run counts it, for a pair of expression candidates."""
    return EXPRESSION_COUNT_PREFIX + counted


def span_contains(node: ast.stmt, line_range: Tuple[int, int]) -> bool:
    """Whether the source span of ``node`` covers every line of ``line_range``."""
    start, end = line_range
    return node.lineno <= start and end <= (node.end_lineno or node.lineno)


def encloses(outer: FunctionNode, inner: FunctionNode) -> bool:
    """Whether ``inner`` is ``outer`` or lies within its source span."""
    return outer is inner or span_contains(outer, (inner.lineno, inner.end_lineno or inner.lineno))


def proposal_identity(proposal: RefactoringProposal) -> Hashable:
    """What makes two proposals the same refactoring: the helper, its home, and its sites.

    Many pairs of a file of similar functions propose one helper over one
    set of clustered sites; the pair that found it first names it, the rest
    add nothing. The helper's generated name is left out, since each
    proposal mints its own. A site is its span: the same helper over the
    same block yields the same call, since the arguments are the block's own
    expressions in the helper's parameter order.
    """
    return (
        proposal.file_path,
        proposal.insert_into_class,
        proposal.insert_into_function,
        proposal.method_kind,
        proposal.method_param_name,
        GENERATED_HELPER_NAME.sub("", canonical_dump(proposal.extracted_function)),
        tuple(
            sorted(
                (replacement.file_path or proposal.file_path, replacement.line_range)
                for replacement in proposal.replacements
            )
        ),
    )


def identity_digest(identity: Hashable) -> str:
    """``proposal_identity`` as a short digest, the same in every process that computes it."""
    return hashlib.sha256(repr(identity).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class PairTally:
    """How one analysis's candidate pairs ended, apart from those it declined.

    Every candidate pair is declined (counted by reason in ``declined_pairs``),
    only repeats a proposal an earlier pair made (``duplicate_pairs``), or is
    the first to make one of the analysis's ``distinct_proposals``.
    """

    candidate_pairs: int = 0
    duplicate_pairs: int = 0
    distinct_proposals: int = 0


@dataclass(frozen=True)
class SkippedFile:
    """A file an analysis could not read, and why, in words for its user."""

    path: str
    reason: str

    @property
    def omitted_on_purpose(self) -> bool:
        """Left out by policy (a Git ignore or an excluded directory), not unavailable."""
        return self.reason.startswith("Git ignores it") or "excluded from analysis" in self.reason


@dataclass(frozen=True)
class LimitedFunction:
    """Where same-function search was bounded and how many windows were eligible."""

    function: str
    line: int
    windows: int
    limit: int


@dataclass(frozen=True)
class NotExamined:
    """Coverage limits in one analyzed file, counted for the input census.

    ``module_statements`` counts the module's own executable statements
    (not definitions, imports or docstrings; a ``__main__`` block's body
    statement by statement). ``early_return_guards`` counts ``if``
    statements in functions that return on some of their paths only.
    """

    path: str
    module_statements: int
    early_return_guards: int
    limited_functions: Tuple[LimitedFunction, ...] = ()


@dataclass(frozen=True)
class AnalysisCensus:
    """What one analysis looked at: the files it read, their functions, and the files it skipped.

    ``not_examined`` lists, per file that holds any, the code no candidate is
    drawn from, so that a run which finds nothing can say what it did not
    look at.
    """

    files: int = 0
    functions: int = 0
    skipped: Tuple[SkippedFile, ...] = ()
    not_examined: Tuple[NotExamined, ...] = ()

    def with_function_limits(
        self, limits: Mapping[str, Sequence[LimitedFunction]]
    ) -> AnalysisCensus:
        """Keep one observation per definition, from the pass that omitted the most windows."""
        by_path = {entry.path: entry for entry in self.not_examined}
        for path, functions in limits.items():
            if not functions:
                continue
            entry = by_path.get(path, NotExamined(path, 0, 0))
            observed = {(f.function, f.line): f for f in entry.limited_functions}
            for function in functions:
                key = (function.function, function.line)
                previous = observed.get(key)
                if (
                    previous is None
                    or function.windows - function.limit > previous.windows - previous.limit
                ):
                    observed[key] = function
            by_path[path] = replace(entry, limited_functions=tuple(observed.values()))
        return replace(self, not_examined=tuple(by_path.values()))


class LimitedSearchPairs(List[CodeBlockPair]):
    """Pairs from a search that reached a function limit, carrying its census details."""

    def __init__(self, limits: Dict[str, List[LimitedFunction]]) -> None:
        super().__init__()
        self._limits = limits

    def census(self, original: AnalysisCensus) -> AnalysisCensus:
        return original.with_function_limits(self._limits)


@dataclass(frozen=True, slots=True)
class BlockLocation:
    """Where one block stands: its file and first and last lines."""

    path: str
    first_line: int
    last_line: int

    @property
    def lines(self) -> int:
        return self.last_line - self.first_line + 1


@dataclass(frozen=True, slots=True)
class LeftAlone:
    """Similar code a run did not extract: where it is, and the reason it is counted under.

    ``reason`` is a ``RejectReason`` value, with what it names in brackets
    when it names something (``builtin_may_differ_by_module[len]``) and
    ``expression_count`` of that for a pair of expression candidates, or a
    ``DeclineReason`` for a proposal built and then not applied.
    """

    blocks: Tuple[BlockLocation, ...]
    reason: str
    occurrences: int = field(default=1, repr=False)
    """How many declined sites this record represents in a report."""

    @property
    def lines(self) -> int:
        """How much code was left alone: the lines of all its blocks."""
        return sum(block.lines for block in self.blocks)


@dataclass(frozen=True)
class PairVerdict:
    """One candidate pair judged, with what its judgement would trace and count held back.

    A pair whose proposal repeats an earlier pair's is declined as a duplicate
    (``duplicate_proposal``), and which pair is earlier depends on the order
    the pairs are judged in. Forked workers each judge a slice of the pairs,
    so the verdicts are settled afterwards in the pairs' own order, which
    decides the duplicates exactly as one process judging them all would, and
    writes each judgement's trace once.

    ``identity`` is the digest of what the pair proposed, once it got that
    far; ``counted`` is the reason the pair is counted under when it is
    declined for anything but a duplicate; ``before_identity`` and
    ``after_identity`` are its rejection-trace lines, split where the
    duplicate check stands, since a pair found to be a duplicate traces only
    the first and the duplicate's line.
    """

    proposal: Optional[RefactoringProposal]
    identity: Optional[str]
    counted: Optional[str]
    before_identity: Tuple[str, ...] = ()
    after_identity: Tuple[str, ...] = ()
    rebindings: Tuple[str, ...] = ()
    """Redirect warnings, emitted and deduplicated only by the settling parent."""
