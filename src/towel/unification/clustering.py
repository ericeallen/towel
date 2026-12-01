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

"""Adding further call sites to an accepted helper.

Once a pair is accepted and its helper template fixed, the rest of the
file is scanned for blocks that unify with the template and can call the
same helper. A clustered site joins only when it passes the same guards,
for a method helper is a method of the same classes with the same receiver
kind, and, when the helper reads shared names bare, resolves every such
name at module scope too (a same-spelled local of the candidate's function
or of an enclosing one keeps it out); a site whose scope cannot see the
helper is skipped. The per-candidate constant-time filters run before the
semantic guards.

The scan of a file is memoized on the file's content and the template: with N similar blocks in one file, N^2 pairs each produce the same
template, and each used to scan all N sites again. A scan lists every
admissible site; the pair's own blocks and overlaps are filtered out on the
way out, so every pair sees exactly what its own scan would have found.
Cached call nodes and replacements are shared, never copied: nothing
downstream mutates a replacement's node without deep-copying it first.
"""

from __future__ import annotations

import ast
import os

from dataclasses import dataclass
from typing import Dict, FrozenSet, Iterator, List, Optional, Sequence, Set, Tuple, cast
from .resource_guard import ResourceImports, resource_guard

from ..canonical_ast import canonical_dump
from ..diagnostics import REJECTIONS, debugging
from .assignment_analyzer import has_reassignments_without_bindings
from .block_analysis import (
    align_return_variables,
    guarded_resource_crosses_exception_boundary,
    lifetime_order_preserved,
    owned_binding_crosses_exception_boundary,
    expression_arguments_outlive_a_handler,
)
from .block_comments import call_argument_lines, directive_conflict
from .bounded_cache import memoizing
from .cluster_helpers import BuiltClusterHelper
from .run_syntax import run_syntax
from .block_signature import DEFAULT_SIMILARITY_THRESHOLD, extract_block_signature, quick_filter
from .extractor import HygienicExtractor, UnsupportedExtraction
from .unsupported_syntax import unsupported_syntax
from .instantiation import instantiation_mismatch
from .retained_bindings import spell_retained_bindings
from . import argument_ownership
from .argument_ownership import argument_handoff_fits
from .compiler_literals import unsafe_byte_literal_moves, unstable_literal_pool
from .models import (
    ArgumentHandoff,
    CodeBlockPair,
    FunctionArtifact,
    FunctionNode,
    RejectReason,
    Replacement,
)
from .orphan_detector import orphaned_variables
from .scope_analyzer import ScopeAnalyzer
from .statement_facts import bindings_of, statement_shape
from .substitution import Substitution
from .semantic_safety import (
    captured_comprehension_changes_enclosing_cell,
    call_site_names,
    builtins_passed,
    builtin_mapping_reads,
    free_variable_positions,
    function_scope_names,
    thunk_meets_an_inlined_comprehension,
    thunk_reads_possibly_unbound_local,
    module_resolved_names,
    defer_impure_parameters,
    has_impure_eager_parameters,
    moves_scope_declaration,
    nested_scopes_cross_block_boundary,
    block_requires_original_frame,
    created_object_escapes,
    frame_read_outside_block,
    needs_class_body,
    unbinds_external_name,
)
from .warning_frames import moves_unadjustable_stacklevel
from .splicing import BlockColumns
from .expression_sites import (
    ExpressionSite,
    as_expression_call,
    comments_at,
    comprehension_locals,
    expression_signature,
    expression_site,
    is_expression_block,
    replacement_span,
    truth_decides,
)
from .thunk_inlining import inline_leading_thunks, reorder_eligible_thunk_parameters
from .typing_forms import ModuleText
from .visitors import FreeNameCollector, body_without_docstring

from .builtins import CALL_ARGUMENT_BUILTINS
from .engine_state import BlockSite, ClusteredSite, ClusterScanKey, TemplateKey
from .insertion import InsertionPoints
from .placement import HelperPlacement
from .block_analysis import BlockAnalysis
from .function_index import FunctionIndex
from .function_scope import function_names, identifiers
from .annotation_wiring import ProjectPythonVersions
from .parameters import is_generated_parameter
from .models import BlockBindingSnapshot, ClusterContext, HelperTemplate, encloses


@dataclass(frozen=True)
class _ClusterCandidate:
    """A candidate occurrence tested for whether it can share a helper."""

    file_path: str
    function: FunctionNode
    analyzer: ScopeAnalyzer
    nodes: List[ast.stmt]
    # Where the block stands, which its per-block analyses are memoized under.
    site: Optional[BlockSite]
    snapshot: BlockBindingSnapshot
    # Names the block binds for the first time that are read after it.
    return_variables: FrozenSet[str]


def _lines_of(line_range: Tuple[int, int]) -> range:
    """The lines an inclusive range covers."""
    return range(line_range[0], line_range[1] + 1)


class Clustering(InsertionPoints, HelperPlacement, BlockAnalysis, ProjectPythonVersions):
    """Clustering methods of the engine; see the module docstring."""

    def _builtin_parameter_positions(
        self, param_order: Dict[str, int], substitution: Substitution
    ) -> FrozenSet[int]:
        """Where a call may hand its helper a builtin: with ``parameterize_builtins``, at its free variables.

        Each site then passes its own binding of the name
        (``free_variable_positions``); without the flag, nowhere.
        """
        if not self.parameterize_builtins:
            return frozenset()
        return free_variable_positions(param_order, substitution)

    def _cluster_candidate_call(
        self, template: "HelperTemplate", candidate: "_ClusterCandidate"
    ) -> Optional[Tuple[ast.stmt, FrozenSet[int], Optional[ArgumentHandoff]]]:
        """The call replacing a clustered occurrence, and the lines where its code becomes an argument.

        None when the occurrence cannot share the helper. Everything here is a
        function of the template and candidate blocks' structure, the
        candidate's function and module, and the pair's helper, so the caller
        memoizes it on exactly those.
        """
        pair = template.pair
        mapping_reads = builtin_mapping_reads(
            candidate.function,
            candidate.nodes,
            candidate.analyzer,
            pair.source1,
            project_may_replace=self._project_may_replace_builtin_mapping(candidate.file_path),
        )
        if mapping_reads:
            self._debug_decline_site(
                RejectReason.BUILTIN_MAPPING_REPLACED,
                pair,
                candidate.function,
                candidate.nodes,
                sorted(mapping_reads),
            )
            return None
        if not self._declares_alike(template, candidate):
            return None
        cluster_renames: List[Dict[str, str]] = [{}, {}]
        # Clustering scans the pair's own file, so both blocks are in its module.
        module = ModuleText(pair.file_path, pair.source1)
        subst2 = self._unify_memoized(
            [pair.block1_nodes, candidate.nodes],
            cluster_renames,
            (module, module),
            thread_literal_pools=os.path.abspath(pair.file_path)
            != os.path.abspath(pair.file_path2),
        )
        if not subst2:
            return None
        # The helper reads the template's module names bare; a candidate whose
        # same-spelled name is a local of its function or of an enclosing one
        # would read something else through the helper.
        if template.module_names:
            resolved = module_resolved_names(
                candidate.function, candidate.analyzer, template.module_names
            )
            if resolved != template.module_names:
                return None
        if (
            self._rebound_external_names(
                candidate.function, candidate.nodes, candidate.analyzer, candidate.site
            )
            - template.module_names
        ):
            return None
        available = (
            template.available_names,
            call_site_names(
                candidate.function,
                candidate.nodes,
                candidate.analyzer,
                stable_modules=not self.strict,
            ),
        )
        # The candidate's arguments are chosen as a pair's are: a module name
        # the helper may rebind before the candidate's block read it is not
        # read at the call.
        by_value = (
            self._by_value_names(
                pair.function1_node, pair.block1_nodes, pair.scope_analyzer1, available[0]
            ),
            self._by_value_names(
                candidate.function, candidate.nodes, candidate.analyzer, available[1]
            ),
        )
        defer_impure_parameters(
            subst2, pair.block1_nodes, by_value, callees_by_value=not self.strict
        )
        # Unifying another occurrence may require a different,
        # more general helper. Its parameter numbers alone do
        # not identify the meanings of the existing helper's
        # arguments. Only reuse the helper when extraction from
        # this substitution produces the same body/signature.
        oldest_python = min(
            self._declared_python_for(path) or (3, 11)
            for path in (pair.file_path, pair.file_path2, candidate.file_path)
        )
        policy = self._value_policy(
            (
                (pair.function1_node, pair.block1_nodes, pair.scope_analyzer1, available[0]),
                (candidate.function, candidate.nodes, candidate.analyzer, available[1]),
            ),
            cluster_renames,
        )
        run = run_syntax.get()
        memo = run.cluster_helpers if run is not None and memoizing() else None
        key = memo.key(template, candidate.nodes, subst2, policy, oldest_python) if memo else None
        built = memo.built.get(key) if memo is not None and key is not None else None
        if built is None:
            try:
                candidate_helper, candidate_order = HygienicExtractor().extract_function(
                    template_block=pair.block1_nodes,
                    source_parameters=template.source_parameters,
                    substitution=subst2,
                    free_variables=template.free_vars,
                    enclosing_names=template.enclosing_names,
                    is_value_producing=template.is_value_producing,
                    return_variables=list(template.return_variables),
                    global_decls=template.globals_to_declare or None,
                    nonlocal_decls=template.nonlocals_to_declare or None,
                    function_name=template.func_def.name,
                    oldest_python=oldest_python,
                )
            except UnsupportedExtraction as error:
                self._debug_decline_site(
                    RejectReason.UNSUPPORTED_EXTRACTION,
                    pair,
                    candidate.function,
                    candidate.nodes,
                    error,
                )
                return None
            candidate_order = reorder_eligible_thunk_parameters(
                candidate_helper, subst2, candidate_order, policy
            )
            inline_leading_thunks(candidate_helper, subst2, candidate_order, policy)
            built = BuiltClusterHelper(
                canonical_dump(candidate_helper),
                tuple(candidate_order.items()),
                frozenset(subst2.params_used_as_callee),
                frozenset(subst2.inlined_parameters),
            )
            if memo is not None and key is not None:
                memo.built[key] = built
        else:
            built.restore_flags(subst2)
        if dict(built.order) != template.param_order or built.body != template.func_def_dump:
            return None
        if has_impure_eager_parameters(subst2, available):
            return None
        # The helper returns a fixed tuple; the candidate may read after its
        # block only names that map into it, and its call assigns them all.
        aligned = align_return_variables(
            set(template.return_variables),
            set(candidate.return_variables),
            set(template.bound_in_block),
            set(candidate.snapshot.bound_in_block),
            cluster_renames,
            template_order=template.return_variables,
        )
        if aligned is None or aligned[0] != list(template.return_variables):
            return None
        returned = aligned[1]
        if self.strict and not lifetime_order_preserved(
            candidate.nodes, candidate.function, candidate.analyzer, returned
        ):
            if not argument_ownership._supported_runtime():
                self._debug_decline_site(
                    RejectReason.LIFETIME_ORDER_UNCERTIFIED,
                    pair,
                    candidate.function,
                    candidate.nodes,
                    "this runtime's retained-local cleanup order has not been certified",
                )
            return None
        # A name the call rebinds is not orphaned by moving the block; an
        # expression candidate binds nothing a later read could miss.
        if not is_expression_block(candidate.nodes):
            indices = self._get_block_indices(candidate.function, candidate.nodes)
            if indices is None:
                return None
            body = body_without_docstring(candidate.function.body)
            if orphaned_variables(body, indices) - set(returned):
                return None
        # Generate a call node for the candidate
        try:
            call_node2 = self.extractor.generate_call(
                function_name=template.func_def.name,
                block_idx=1,
                substitution=subst2,
                param_order=template.param_order,
                free_variables=template.free_vars,
                is_value_producing=template.is_value_producing,
                return_variables=returned,
                hygienic_renames=cluster_renames,
            )
        except UnsupportedExtraction as error:
            self._debug_decline_site(
                RejectReason.UNSUPPORTED_EXTRACTION,
                pair,
                candidate.function,
                candidate.nodes,
                error,
            )
            return None
        # A ``super()`` the call itself holds runs in a thunk or in the helper,
        # neither of which reads the method's receiver and cell (``SUPER_IN_CALL``).
        if needs_class_body([call_node2]):
            return None
        # The candidate's other code must not lose the only binding of a name
        # it reads, unless the call binds it again (``MOVES_ONLY_BINDING``).
        if self._moves_only_binding(
            candidate.function,
            candidate.nodes,
            bindings_of(call_node2, into_nested_scopes=False),
            site=candidate.site,
        ):
            return None
        # An existing eager free-variable parameter snapshots a module
        # binding before ordinary callees can rebind it between reads. Only
        # a helper with a caller lookup thunk can accept that clustered site.
        # Comprehension targets do not shadow the enclosing function's lookup.
        free_positions = free_variable_positions(template.param_order, subst2)
        eager_free_names = {
            argument.id
            for node in ast.walk(call_node2)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == template.func_def.name
            for index, argument in enumerate(node.args)
            if index in free_positions and isinstance(argument, ast.Name)
        }
        # Nor does the function's lookup see the targets of a comprehension
        # around an expression candidate, which are the names read there.
        if self._rebindable_module_names(
            module_resolved_names(
                candidate.function, candidate.analyzer, eager_free_names, exact=True
            )
            - comprehension_locals(candidate.nodes),
            candidate.analyzer,
        ):
            return None
        if builtins_passed(
            call_node2,
            template.func_def.name,
            candidate.function,
            candidate.analyzer,
            permitted=self._builtin_parameter_positions(template.param_order, subst2),
        ):
            return None
        hidden = comprehension_locals(candidate.nodes)
        if thunk_reads_possibly_unbound_local(
            call_node2,
            self._own_scope_locals(candidate.function, candidate.site) | hidden,
            available[1] - hidden,
        ) or thunk_meets_an_inlined_comprehension(
            call_node2, candidate.function, candidate.analyzer
        ):
            return None
        # Validate candidate call-site does not reference undefined names
        # A lambda the call passes reads its own parameters, not the site's names.
        reader = FreeNameCollector()
        reader.visit(call_node2)
        used2 = reader.used
        if any(is_generated_parameter(n, candidate.function) for n in used2):
            # Skip brittle candidate that leaked placeholders
            return None
        if (
            instantiation_mismatch(
                template.func_def,
                call_node2,
                candidate.nodes,
                cluster_renames[0],
                cluster_renames[1],
                site_function_names=function_scope_names(
                    candidate.function, candidate.analyzer, candidate.nodes
                ),
                preamble_length=template.preamble_length,
                returns_variables=bool(template.return_variables),
            )
            is not None
        ):
            return None
        allowed = set(candidate.snapshot.bound_before_block) | set(
            candidate.analyzer.free_variables(candidate.nodes)
        )
        if any(
            name != template.func_def.name
            and name not in allowed
            and name not in CALL_ARGUMENT_BUILTINS
            for name in used2
        ):
            return None
        if not self.strict:
            # Relaxed mode calls the helper directly: no transfer, no holder.
            return call_node2, call_argument_lines(subst2, 1), None
        safe_call = spell_retained_bindings(candidate.function, candidate.nodes, call_node2)
        ownership = self._frame_ownership(candidate.function, candidate.nodes, site=candidate.site)
        if ownership.split and not argument_ownership._supported_runtime():
            self._debug_decline_site(
                RejectReason.LIFETIME_ORDER_UNCERTIFIED,
                pair,
                candidate.function,
                candidate.nodes,
                "this runtime's frame cleanup order has not been certified",
            )
            return None
        handoff = (
            self._argument_handoff_plan(
                candidate.function,
                candidate.nodes,
                candidate.analyzer,
                safe_call,
                template.func_def,
            )
            if ownership.split and ownership.whole_body
            else None
        )
        if handoff is not None and not argument_handoff_fits(
            template.func_def, self.unifier.max_parameters
        ):
            self._debug_decline_site(
                RejectReason.OWNERSHIP_PARAMETER_BUDGET,
                pair,
                candidate.function,
                candidate.nodes,
                "the final ownership parameter exceeds the helper budget",
            )
            return None
        if ownership.split and handoff is None:
            self._debug_decline_site(
                RejectReason.OWNED_BINDING_FRAME_BOUNDARY,
                pair,
                candidate.function,
                candidate.nodes,
                f"inside={sorted(ownership.inside)}, outside={sorted(ownership.outside)}",
            )
            return None
        return safe_call, call_argument_lines(subst2, 1), handoff

    @staticmethod
    def _declares_alike(template: "HelperTemplate", candidate: "_ClusterCandidate") -> bool:
        """Whether the candidate's function declares ``global`` and ``nonlocal`` as the template's does.

        Only the names either block mentions count: the helper's declarations
        hold for every call, so an occurrence whose function binds a declared
        name locally, or declares one the template's binds locally, would
        read or write another variable through it.
        """
        mentioned = identifiers((*template.pair.block1_nodes, *candidate.nodes))
        names = function_names(candidate.function)
        own = (names.declared_global & mentioned, names.declared_nonlocal & mentioned)
        return own == (template.declared[0] & mentioned, template.declared[1] & mentioned)

    def _add_clustered_replacements(
        self,
        template: "HelperTemplate",
        dce_node: Optional[FunctionNode],
        functions: FunctionIndex,
        replacements: List[Replacement],
        cluster_contexts: Dict[int, ClusterContext],
    ) -> None:
        """Append same-file occurrences that can share the extracted helper.

        Takes the file's admissible sites for the template (scanned once per
        template, see ``_clustered_sites``) and appends, in scan order, each
        that overlaps neither the pair's own blocks nor a site already taken
        and carries the tool directives the pair's blocks do
        (``directive_conflict``), recording the method context needed to
        decide, later, whether that call can dispatch through a receiver.
        Mutates ``replacements`` and ``cluster_contexts`` in place.
        """
        pair = template.pair
        # A call replaces an expression with the parentheses that only grouped
        # it, so its lines can reach past the expression's own (``), (``).
        covered: Set[int] = set(_lines_of(pair.block1_range))
        covered.update(_lines_of(pair.block2_range))
        for replacement in replacements:
            covered.update(_lines_of(replacement.line_range))
        statements = template.func_def.body[template.preamble_length :]
        for site in self._clustered_sites(template, dce_node, functions):
            lines = _lines_of(site.replacement.line_range)
            if not covered.isdisjoint(lines):
                continue
            if (
                directive_conflict(
                    statements, [replacements[0].comments, site.replacement.comments]
                )
                is not None
            ):
                continue
            cluster_contexts[len(replacements)] = site.context
            replacements.append(site.replacement)
            covered.update(lines)

    def _clustered_sites(
        self,
        template: "HelperTemplate",
        dce_node: Optional[FunctionNode],
        functions: FunctionIndex,
    ) -> Tuple[ClusteredSite, ...]:
        """Every block of the pair's file that can call the template's helper, in file order.

        Memoized on the file's content and the template, since every pair
        that produces the template asks the same question of the same file.
        A file whose digest is unknown is scanned afresh.
        """
        pair = template.pair
        module_digest = self._module_digest(pair.function1_node)
        # A traced scan emits pair-specific declined-site diagnostics. Reusing
        # its site list would drop those observable messages; the pure, untraced
        # production scan remains memoized.
        if module_digest is None or debugging(REJECTIONS):
            return tuple(self._scan_clustered_sites(template, dce_node, functions))
        key = ClusterScanKey(
            self._template_key(template),
            pair.file_path,
            module_digest,
            (
                None
                if dce_node is None
                else (dce_node.lineno, dce_node.col_offset, self._sid([dce_node]))
            ),
            self.min_lines,
        )
        cached = self._cluster_scan_cache.get(key)
        if cached is None:
            cached = self._cluster_scan_cache.put(
                key, tuple(self._scan_clustered_sites(template, dce_node, functions))
            )
        return cached

    def _scan_clustered_sites(
        self,
        template: "HelperTemplate",
        dce_node: Optional[FunctionNode],
        functions: FunctionIndex,
    ) -> Iterator[ClusteredSite]:
        """Scan every function in the pair's file for blocks that unify with the template.

        Yields every admissible block, overlapping ones included: which of
        them a pair takes depends on the pair's own blocks, so that choice is
        made by the caller.
        """
        pair = template.pair
        template_site = expression_site(pair.block1_nodes)
        template_signature = (
            extract_block_signature(pair.block1_nodes)
            if template_site is None
            else expression_signature(cast(ast.Return, pair.block1_nodes[0]))
        )
        for entry in functions.in_file(pair.file_path):
            fn = entry.node
            # A helper inserted into the pair's deepest common enclosing
            # function is visible only there and in its nested functions;
            # a block elsewhere in the file cannot call it (prompt_toolkit).
            if dce_node is not None and not encloses(dce_node, fn):
                continue
            analyzed = entry.scope_analyzer.analyzed_tree
            # Where the candidate sits decides, once the helper's home is
            # known, whether it can share a method call.
            candidate_class = self._method_class(fn, entry.class_name, entry.scope_analyzer)
            candidate_info = self._get_method_context(
                fn, candidate_class, analyzed if isinstance(analyzed, ast.Module) else None
            )
            context = ClusterContext(candidate_class, candidate_info)
            # A helper of statements is shared by statements, and a helper of
            # an expression by expressions.
            candidates = (
                self._signed_blocks(fn) if template_site is None else self._signed_expressions(fn)
            )
            for cand_range, cand_nodes, cand_sig in candidates:
                # The size gate and signature filter are constant-time and
                # reject most blocks; the semantic guards each walk the
                # candidate's function, so they run only on survivors. Every
                # check is independent, so the order changes cost, not outcome.
                if cand_range[1] - cand_range[0] + 1 < self.min_lines:
                    continue
                if not quick_filter(template_signature, cand_sig):
                    continue
                if template_site is not None:
                    form = self._in_template_form(template_site, cand_nodes)
                    if form is None:
                        continue
                    cand_nodes = form
                candidate = self._admissible_candidate(
                    entry, cand_nodes, self._block_site(fn, cand_nodes), pair=pair
                )
                if candidate is None:
                    continue
                # Not memoized per candidate: a candidate's call is computed
                # only when its template's scan is, and a scan is memoized
                # whole, so a per-candidate table was never read (no hit on
                # h2, Towel's source, or a file of near-identical functions)
                # while holding a call node per candidate.
                found = self._cluster_candidate_call(template, candidate)
                if found is None:
                    continue
                call_node, arguments, handoff = found
                columns = BlockColumns.of(cand_nodes)
                expression = expression_site(cand_nodes)
                if expression is not None:
                    cand_range, columns = replacement_span(entry.source, expression)
                    call_node = as_expression_call(call_node)
                yield ClusteredSite(
                    Replacement(
                        line_range=cand_range,
                        columns=columns,
                        node=call_node,
                        argument_handoff=handoff,
                        file_path=entry.file_path,
                        class_name=entry.class_name,
                        method_kind=None,
                        implicit_param=None,
                        comments=comments_at(
                            entry.source,
                            cand_nodes,
                            arguments,
                            self._coverage_exclusion(entry.file_path).pattern,
                        ),
                        expression=None if expression is None else expression.place,
                    ),
                    context,
                )

    def _in_template_form(
        self, template: ExpressionSite, candidate: List[ast.stmt]
    ) -> Optional[List[ast.stmt]]:
        """An expression candidate's block in the form of the template's helper, if it has one.

        Relaxed mode has one form, ``return E``. In strict mode an expression
        whose truth the compiler tests by jumps joins a helper in the exact
        truth form only where it is itself only tested, and a helper that
        returns the value only where the value is used (``truth_decides``).
        """
        site = expression_site(candidate)
        if site is None:
            return None
        if not (self.strict and truth_decides(site.expression)):
            return None if template.exact_truth else candidate
        if site.tests_truth != template.exact_truth:
            return None
        return self._in_exact_truth_form(candidate) if template.exact_truth else candidate

    def _admissible_candidate(
        self,
        entry: FunctionArtifact,
        cand_nodes: List[ast.stmt],
        site: Optional[BlockSite],
        *,
        pair: "CodeBlockPair",
    ) -> Optional["_ClusterCandidate"]:
        """The candidate block as a cluster candidate, or None when a semantic guard declines it.

        The same guards the pair stages apply to a block: required execution
        context, escaping nested bindings, rebinding of snapshotted names, scopes crossing the
        boundary, moved scope declarations, reassignment of a name the block
        did not bind, and unbinding of a name bound before it.
        """
        unsupported = unsupported_syntax(cand_nodes)
        if unsupported is not None:
            self._debug_decline_site(
                RejectReason.UNSUPPORTED_SYNTAX, pair, entry.node, cand_nodes, unsupported
            )
            return None
        fn, fpath, analyzer = entry.node, entry.file_path, entry.scope_analyzer
        module = analyzer.analyzed_tree
        resources = (
            None
            if self.strict
            else resource_guard(cand_nodes, module, ResourceImports(fpath, self.import_graph))
        )
        if resources is not None and resources.refusal is not None:
            return None
        if unstable_literal_pool(cand_nodes) or unsafe_byte_literal_moves(
            cand_nodes, module if isinstance(module, ast.Module) else None
        ):
            return None
        for frame_guard in (
            captured_comprehension_changes_enclosing_cell,
            block_requires_original_frame,
            frame_read_outside_block,
            moves_unadjustable_stacklevel,
        ):
            if self._block_rejected(frame_guard, cand_nodes, fn, analyzer, site=site):
                return None
        if self._block_rejected(
            created_object_escapes, cand_nodes, fn, analyzer, site=site, strict=self.strict
        ):
            return None
        if resources is not None and guarded_resource_crosses_exception_boundary(
            analyzer, fn, cand_nodes, resources.names
        ):
            return None
        if self.strict and self._block_rejected(
            expression_arguments_outlive_a_handler, cand_nodes, fn, analyzer, site=site
        ):
            return None
        lifetime_guards = (owned_binding_crosses_exception_boundary,) if self.strict else ()
        for guard in (
            *lifetime_guards,
            nested_scopes_cross_block_boundary,
            moves_scope_declaration,
        ):
            if self._block_rejected(guard, cand_nodes, fn, site=site):
                return None
        if self._nested_bindings_rejected(
            fn,
            cand_nodes,
            entry.source,
            analyzer,
            site=site,
            allow_if_transfer=False,
        ):
            return None
        reassignments = self._get_assignment_reuse(fn)
        if (
            not is_expression_block(cand_nodes)
            and self._per_block(
                "reassignments",
                lambda: has_reassignments_without_bindings(fn, cand_nodes, reassignments),
                site=site,
            )[0]
        ):
            return None
        cand_range = self._block_line_span(cand_nodes)
        if cand_range is None:
            return None
        snapshot = self._build_block_binding_snapshot(
            fn, cand_nodes, cand_range, reassignments, site=site
        )
        if self._per_block(
            "unbinds",
            lambda: unbinds_external_name(fn, cand_nodes, snapshot.bound_before_block),
            site=site,
        ):
            return None
        return _ClusterCandidate(
            file_path=fpath,
            function=fn,
            analyzer=analyzer,
            nodes=cand_nodes,
            site=site,
            snapshot=snapshot,
            return_variables=frozenset(
                self._find_return_variables(
                    fn,
                    cand_range,
                    snapshot.initially_bound,
                    cand_nodes,
                    module=module,
                    resource_imports=ResourceImports(fpath, self.import_graph),
                )
            ),
        )

    def _template_key(self, template: "HelperTemplate") -> TemplateKey:
        """Everything the template carries that a clustered call depends on, hashable."""
        return TemplateKey(
            self._sid(template.pair.block1_nodes),
            frozenset(template.free_vars),
            frozenset(template.enclosing_names),
            template.is_value_producing,
            tuple(sorted(template.globals_to_declare)),
            tuple(sorted(template.nonlocals_to_declare)),
            template.func_def.name,
            template.func_def_dump,
            tuple(sorted(template.param_order.items())),
            template.preamble_length,
            template.available_names,
            template.return_variables,
            template.module_names,
            template.bound_in_block,
            template.declared,
        )

    def _are_structurally_similar(
        self,
        block1: Sequence[ast.AST],
        block2: Sequence[ast.AST],
        threshold: float = DEFAULT_SIMILARITY_THRESHOLD,
    ) -> bool:
        """
        Check if two blocks are structurally similar enough to attempt unification.

        This does a rough structural comparison to filter out obviously different blocks.

        Args:
            block1: First block
            block2: Second block
            threshold: Similarity threshold (0.0 to 1.0, default: 0.6)

        Returns:
            True if blocks are similar enough
        """
        if self._output_origin is None or not memoizing():
            return self._compare_shapes(block1, block2, threshold)
        try:
            key = self._sid(block1), self._sid(block2), threshold
        except RecursionError:
            return self._compare_shapes(block1, block2, threshold)
        known = self._similar_shapes.get(key)
        if known is not None:
            return known
        return self._similar_shapes.put(key, self._compare_shapes(block1, block2, threshold))

    @staticmethod
    def _compare_shapes(
        block1: Sequence[ast.AST], block2: Sequence[ast.AST], threshold: float
    ) -> bool:
        if len(block1) != len(block2):
            return False

        total_nodes = 0
        matching_nodes = 0

        # Each statement's node count and type histogram are memoized per
        # statement: a block is compared against every candidate it pairs with.
        for stmt1, stmt2 in zip(block1, block2):
            shape1 = statement_shape(stmt1)
            shape2 = statement_shape(stmt2)

            # Must have similar number of nodes
            total = max(shape1.node_count, shape2.node_count)
            if abs(shape1.node_count - shape2.node_count) / total > 0.3:
                return False

            # Count common types
            common = sum((shape1.type_counts & shape2.type_counts).values())

            total_nodes += total
            matching_nodes += common

        if total_nodes == 0:
            return False

        similarity = matching_nodes / total_nodes
        return similarity >= threshold
