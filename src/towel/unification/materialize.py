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

"""Turning an accepted proposal into the modified files.

Materialization owns its syntax trees: the proposal is copied, annotated,
rendered through the project's formatter, and each file is rebuilt with the
helper inserted and every call site replaced, then the generated Python is
compiled and every generated call is checked to bind the helper's
signature. When the run's original project passes its type checker, every
prospective project is checked. Precise ordinary signatures are tried first;
generic candidates are tried before losing type information to Any. Every
fallback, including a bare helper, must also pass. Existing project errors
refuse the run before any output is created.
Reused functions keep their existing signatures; a type error declines the
reuse rather than weakening those signatures. The immutable byte plan is
applied transactionally by changes.py.
"""

from __future__ import annotations

import ast
import copy
import hashlib
import os
import re

from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple
from .annotation_imports import (
    AnnotationImports,
    annotation_imports,
    bound_by,
    refuse_public_or_taken,
    respelled_declarations,
    respelled_helper,
    words_of,
)
from .async_helpers import awaits_in_own_frame, with_coroutine_helper
from .block_comments import excluded_lines, weave_comments
from .argument_ownership import (
    argument_handoff_fits,
    verify_argument_handoff,
)
from .profitability import helper_rejection
from ..formatting import checked, formatting_repeatability
from ..canonical_ast import canonical_dump
from .class_private import is_class_private, mangled, mangling_classes, mangling_prefix
from .engine_state import HelperNameClaims
from .exceptions import (
    ProjectScanLimitError,
    RefactoringError,
    RepeatedStatementGroup,
    TypeRejectedExtraction,
    UnprofitableHelper,
    UntypeableExtraction,
)
from .import_graph import (
    ImportTimeCode,
    TypeCheckingGuards,
    _import_statements,
    fails_run_by_path,
    future_imports_are_standard,
    inert_function_definition,
    runs_as_script,
)
from .insertion import early_helper_line
from .source_render import (
    indent_rendered,
    indentation_unit,
    preserve_call_source,
    preserve_helper_source,
)
from .splicing import splice_block, whole_lines
from .models import (
    AppliedChange,
    MethodKind,
    RefactoringProposal,
    RejectReason,
    Replacement,
    is_generated_helper_name,
)
from ..consumers import MAXIMUM_FILES, scanned_directories
from ..coverage_config import CoverageExclusion
from ..project_layout import find_project_root
from towel.changes import StaleSource, ChangePlan
from ..source_text import read_source
from ..formatting import format_at_indentation

from .extraction_policy import (
    overlaps_protected,
    protected_definitions,
    require_protected_definitions_unchanged,
)
from .reuse import ExistingFunctionReuse
from .annotation_ladder import Hearing, Rejection, Verified
from .annotation_wiring import HelperAnnotationWiring, UNTYPED_REMEDY
from .insertion import InsertionPoints
from .placement import HelperPlacement, _HelperNaming, method_helper_position
from .statement_facts import bindings_of, loaded_names
from .warning_frames import (
    UnadjustableStacklevel,
    WarningBindings,
    at_level_one,
    holds_warnings,
    site_refusal,
    stacklevel_refusal,
    warning_bindings,
    with_kept_warning_frames,
)


def _padded(
    lines: List[str], insert_at: int, block: List[str], *, blank_lines: int = 1
) -> List[str]:
    """Separate ``block`` from its neighbors, counting blank lines already present."""
    before = insert_at
    while before > 0 and not lines[before - 1].strip():
        before -= 1
    after = insert_at
    while after < len(lines) and not lines[after].strip():
        after += 1
    prefix = ["\n"] * max(0, blank_lines - (insert_at - before)) if insert_at > 0 else []
    suffix = ["\n"] * max(0, blank_lines - (after - insert_at)) if insert_at < len(lines) else []
    return prefix + block + suffix


class Materialization(
    InsertionPoints, HelperPlacement, ExistingFunctionReuse, HelperAnnotationWiring
):
    """Materialization methods of the engine; see the module docstring."""

    # Helper signatures the type checker accepted and refused since the run began.
    _signatures_verified: int = 0
    _signatures_refused: int = 0

    def apply_refactoring(self, file_path: str, proposal: RefactoringProposal) -> str:
        """
        Apply a refactoring proposal to a file.

        Args:
            file_path: Path to file
            proposal: Refactoring proposal

        Returns:
            Modified source code
        """
        return self.apply_refactoring_multi_file(proposal).get(file_path, "")

    def plan_refactoring(self, proposal: RefactoringProposal) -> ChangePlan:
        """Materialize a proposal into an immutable, stale-checked byte plan."""
        paths = {
            proposal.file_path,
            *(rep.file_path or proposal.file_path for rep in proposal.replacements),
        }
        before = {path: Path(path).read_bytes() for path in paths}
        after = self.apply_refactoring_multi_file(proposal)
        for path in paths:
            if Path(path).read_bytes() != before[path]:
                raise StaleSource(f"Source changed during planning: {path}")
        return ChangePlan.from_sources(before, after)

    def apply_refactoring_multi_file(self, proposal: RefactoringProposal) -> Dict[str, str]:
        """Render without writing or mutating caller-owned proposal ASTs.

        Consume a proposal accepted by this implementation's analysis. This
        API does not validate arbitrary proposal bodies or provide serialized
        interchange between implementations; reanalyze with the implementation
        that will apply the result. Source digests detect project-byte changes.

        The first application establishes the run's complete original type
        baseline before inference or materialization. Later applications keep
        that policy until ``begin_refactoring_run`` starts another run. A
        proposal that would change a file where that baseline names what the
        checker cannot type is declined before anything is inferred there.
        """
        for path, digest in proposal.source_digests:
            if hashlib.sha256(read_source(path).encode("utf-8")).hexdigest() != digest:
                raise StaleSource(f"Stale proposal; analyze again: {path}")
        touched = [
            proposal.file_path,
            *(rep.file_path or proposal.file_path for rep in proposal.replacements),
        ]
        self._ensure_type_checking([*self._analysis_paths, *touched])
        self._decline_what_the_checker_cannot_see(touched, proposal)
        self._decline_what_the_checker_does_not_look_at(proposal)
        counters = self._helper_name_counters.copy()
        try:
            return self._materialize_refactoring(proposal)
        finally:
            self._helper_name_counters = counters

    def _render(
        self, node: ast.AST, file_path: str, prefix: str = "", *, preserve_ast: bool = False
    ) -> str:
        """Render a generated node using its destination file's formatting policy."""
        source = ast.unparse(node)
        return self._format_snippet(source, file_path, prefix, preserve_ast=preserve_ast)

    def _format_snippet(
        self, source: str, file_path: str, prefix: str, *, preserve_ast: bool
    ) -> str:
        factory = self.snippet_formatter_for_file
        formatter = factory(self._origin_of(file_path)) if factory else self.snippet_formatter
        if formatter is None:
            return source
        if preserve_ast and formatting_repeatability(formatter) is None:
            formatter = checked(formatter)
        return format_at_indentation(formatter, source, prefix)

    def _helper_text(self, proposal: RefactoringProposal, node: ast.AST, prefix: str = "") -> str:
        """The helper's text: ``node`` rendered with the comments its sites' blocks carried.

        ``node`` is the helper, or a module ending with it. The comments are
        written in before the formatter runs (``block_comments``), and a
        formatting that moves a tool directive off the line of its code is
        not used: the helper is then inserted as rendered, where each
        directive stands beside the code it was written for.
        """
        if awaits_in_own_frame(proposal.extracted_function.body):
            node = with_coroutine_helper(node, proposal.extracted_function.name)
        helper = node.body[-1] if isinstance(node, ast.Module) else node
        woven = weave_comments(node, helper, proposal.helper_comments)
        text = woven.text
        if proposal.replacements:
            site = proposal.replacements[0]
            source = "".join(self._source_lines(site.file_path or proposal.file_path))
            restored = preserve_helper_source(node, text, source, site.line_range)
            if woven.keeps_directives(restored):
                text = restored
        formatted = self._format_snippet(text, proposal.file_path, prefix, preserve_ast=True)
        return formatted if woven.keeps_directives(formatted) else text

    def _materialize_refactoring(self, proposal: RefactoringProposal) -> Dict[str, str]:
        """
        Apply a cross-file refactoring proposal.

        Args:
            proposal: Refactoring proposal

        Returns:
            Dict mapping file paths to modified source code
        """
        # Materialization owns its ASTs; callers may reuse or inspect the proposal.
        proposal = copy.deepcopy(proposal)
        if proposal.reused_function is None:
            host = self._parsed_host(proposal.file_path)
            if self._oldest_python_for(proposal.file_path, host) < (3, 8):
                proposal.extracted_function = _legacy_parameters(proposal.extracted_function)
        self._infer_helper_annotations(proposal)
        check_types = self._active_type_oracle() is not None
        counters = dict(self._helper_name_counters)
        hearing = Hearing(self._judge_for(proposal))
        offered = False
        fully_judged = check_types
        for variant in self._annotation_ladder(proposal, check_types, hearing):
            outcome = self._attempt(variant, counters, check_types)
            if check_types:
                self._count_signature(outcome)
            if isinstance(outcome, Verified):
                return outcome.files
            offered = True
            fully_judged = fully_judged and bool(outcome.errors)
            hearing.refused(variant, outcome)
        settled = hearing.settled_by()
        if settled is not None:
            raise UntypeableExtraction(settled.reason, f"{settled.detail}\n{UNTYPED_REMEDY}")
        refusal = TypeRejectedExtraction if offered and fully_judged else RefactoringError
        if proposal.reused_function is not None:
            raise refusal(
                f"Reusing the existing function introduces project type errors. {UNTYPED_REMEDY}"
            )
        raise refusal(
            f"Every helper annotation variant introduces project type errors. {UNTYPED_REMEDY}"
        )

    def _count_signature(self, outcome: "Verified | Rejection") -> None:
        """Count one helper signature the type checker judged, for the run's report."""
        if isinstance(outcome, Verified):
            self._signatures_verified += 1
        else:
            self._signatures_refused += 1

    def _attempt(
        self, variant: RefactoringProposal, counters: Dict[str, int], check_types: bool
    ) -> "Verified | Rejection":
        """The files with ``variant`` applied, or why the project rejects them."""
        mark = len(self._change_log)
        # Each attempt allocates the helper's name; restore the counters so
        # every attempt gets the same name and none is consumed by a retry.
        self._helper_name_counters = dict(counters)
        # Naming mutates the rendered helper. Keep the lazy generator's
        # source proposal intact so later variants still retarget calls
        # from the original helper name.
        rendered = copy.deepcopy(variant)
        try:
            self._append_argument_holder(rendered)
            files = self._materialize_once(rendered)
            errors = (
                self._project_errors(files, self._change_shape(rendered)) if check_types else ()
            )
        except Exception:
            del self._change_log[mark:]
            raise
        if not errors:
            return Verified(files)
        del self._change_log[mark:]
        return Rejection(
            errors,
            rendered.file_path,
            rendered.extracted_function.name,
            files[rendered.file_path],
            files,
        )

    def _append_argument_holder(self, proposal: RefactoringProposal) -> None:
        """Extend only the owned rendering copy, after signature inference/ladder selection."""
        if not any(
            replacement.argument_handoff is not None for replacement in proposal.replacements
        ):
            return
        if proposal.reused_function is not None:
            raise RefactoringError("An existing function cannot receive an ownership holder")
        helper = proposal.extracted_function
        for replacement in proposal.replacements:
            if replacement.argument_handoff is not None:
                original = "".join(self._source_lines(replacement.file_path or proposal.file_path))
                if not verify_argument_handoff(
                    replacement.argument_handoff, original, replacement.node, helper
                ):
                    raise RefactoringError(
                        "Argument ownership certificate does not match the original source"
                    )
        if not argument_handoff_fits(helper, self.unifier.max_parameters):
            raise RefactoringError("The helper cannot add a final ownership parameter")
        self._append_holder_parameter(helper)

    def _materialize_once(self, proposal: RefactoringProposal) -> Dict[str, str]:
        """Render one proposal into modified sources (see ``_materialize_refactoring``)."""
        if proposal.reused_function is not None:
            reused = proposal.reused_function
            source = "".join(self._source_lines(reused.file_path))
            definitions = protected_definitions(source, self._parse_source(source))
            protected = tuple(definition.line_range for definition in definitions)
            if overlaps_protected(reused.line_range, protected) or any(
                definition.ancestry == (reused.name,) for definition in definitions
            ):
                raise RefactoringError("Cannot reuse a function marked # towel: no-extract")
        if _shared_module_helper(proposal):
            if proposal.insert_into_class or proposal.insert_into_function:
                raise RefactoringError("A shared helper must be available at module scope")
            tree = self._parse_source("".join(self._source_lines(proposal.file_path)))
            if not future_imports_are_standard(tree, Path(proposal.file_path), self.import_graph):
                raise RefactoringError(
                    "A future import can run before the shared helper is available"
                )
            if _runtime_star_imports(tree):
                raise RefactoringError("A star import can overwrite an early shared helper")
        if proposal.reused_function is not None and (
            _shared_module_helper(proposal)
            or not (
                is_generated_helper_name(proposal.reused_function.name)
                and self._helper_introduced_during_run(
                    proposal.reused_function.name, proposal.reused_function.file_path
                )
            )
        ):
            # Same-file reuse of a helper created earlier in this run retains
            # its checked placement. User definitions and cross-module calls
            # need the stronger proof of availability during import.
            self._require_early_reused_helper(proposal)
        if proposal.helper_type_declarations and (
            proposal.reused_function is not None or proposal.insert_into_function is not None
        ):
            raise RefactoringError("Type declarations require a fresh module or class helper")
        self._keep_warning_frames(proposal)
        helper = self._prepare_helper_interface(proposal)
        if self.skip_trivial_helpers and proposal.reused_function is None:
            refusal = helper_rejection(
                helper, proposal.replacements, self._rendered_call_sites(proposal)
            )
            if refusal is RejectReason.REPEATED_STATEMENT_GROUP:
                raise RepeatedStatementGroup("The helper bundles independent repetitions")
            if refusal is RejectReason.UNPROFITABLE_HELPER:
                raise UnprofitableHelper("The helper interface outweighs its shared logic")
        replacements_by_file: Dict[str, List[Replacement]] = {}
        for repl in proposal.replacements:
            file_path = repl.file_path or proposal.file_path
            replacements_by_file.setdefault(file_path, []).append(repl)
        # The canonical file is always processed, so the helper is emitted
        # even when every call site is elsewhere.
        replacements_by_file.setdefault(proposal.file_path, [])

        if proposal.insert_into_class is not None:
            self._refuse_calls_outside_the_host(proposal)
        naming = self._settle_helper_name(proposal, list(replacements_by_file))
        modified_files = {
            file_path: self._materialize_file(proposal, naming, file_path, replacements)
            for file_path, replacements in replacements_by_file.items()
        }

        for path, content in modified_files.items():
            compile(content, path, "exec")
        if proposal.reused_function is not None:
            self._verify_reused_function_calls(modified_files, proposal.reused_function, proposal)
        else:
            self._verify_helper_call_arity(modified_files, naming.final_name, proposal.method_kind)
        return modified_files

    def _keep_warning_frames(self, proposal: RefactoringProposal) -> None:
        """Give each moved ``warnings.warn`` one more stacklevel, or refuse the move.

        The helper's warnings then name the frames they named before
        (``warning_frames``). That needs a new helper in the module of every
        call site, and, for a warning at stacklevel 1, which then names the
        line of its helper call, call sites with their lines to themselves.
        ``proposal`` is the rendering's own copy (``_attempt``).
        """
        reused = proposal.reused_function
        helper_path = proposal.file_path if reused is None else reused.file_path
        bindings = self._warning_bindings(helper_path)
        site_paths = [r.file_path or proposal.file_path for r in proposal.replacements]
        # The moved code was written in the sites' modules, and the helper
        # lives in another's: whichever names it by, it must pass in each.
        modules = [bindings, *map(self._warning_bindings, site_paths)]
        body = proposal.extracted_function.body
        refusal = next(
            (found for module in modules if (found := stacklevel_refusal(body, module))),
            None,
        ) or next(
            (
                found
                for replacement, path in zip(proposal.replacements, site_paths)
                if (found := site_refusal(replacement.node, self._warning_bindings(path)))
            ),
            None,
        )
        if refusal is not None:
            raise UnadjustableStacklevel(refusal)
        if not any(holds_warnings(body, module) for module in modules):
            return
        if reused is not None:
            raise UnadjustableStacklevel("an existing function's stacklevel serves its own callers")
        if any(path != proposal.file_path for path in site_paths):
            raise UnadjustableStacklevel("the helper would be in another module than its warning")
        if at_level_one(body, bindings) and not all(
            self._has_its_lines(replacement, proposal.file_path)
            for replacement in proposal.replacements
        ):
            raise UnadjustableStacklevel("a stacklevel 1 warning would share its call's line")
        proposal.extracted_function = with_kept_warning_frames(
            proposal.extracted_function, bindings
        )

    def _warning_bindings(self, file_path: str) -> WarningBindings:
        return warning_bindings(self._parse_source("".join(self._source_lines(file_path))))

    def _has_its_lines(self, replacement: Replacement, default_path: str) -> bool:
        """Whether the call replacing a block will stand on lines holding no other statement."""
        if replacement.expression is not None:
            return False
        if replacement.columns is None:
            return True
        lines = self._source_lines(replacement.file_path or default_path)
        first, last = replacement.line_range
        before = lines[first - 1].encode("utf-8")[: replacement.columns.start]
        after = lines[last - 1].encode("utf-8")[replacement.columns.end :].strip()
        return not before.strip() and (not after or after.startswith(b"#"))

    def _require_early_reused_helper(self, proposal: RefactoringProposal) -> None:
        """An existing shared helper must precede operations that could request it early.

        Unlike a fresh helper, the user's existing definition is not moved or
        given new annotations. Only an already inert module prefix proves its
        availability while its module is partially initialized.
        """
        reused = proposal.reused_function
        if reused is None:
            raise RefactoringError("An existing helper needs its source definition")
        source = "".join(self._source_lines(proposal.file_path))
        tree = self._parse_source(source)
        position = early_helper_line(source.splitlines(keepends=True), tree)
        postponed = _postpones_annotations(source)
        for statement in tree.body:
            if (statement.end_lineno or statement.lineno) <= position:
                continue
            if isinstance(statement, ast.Pass) or (
                isinstance(statement, ast.Assign)
                and isinstance(statement.value, ast.Constant)
                and all(isinstance(target, ast.Name) for target in statement.targets)
            ):
                continue
            if not isinstance(statement, ast.FunctionDef) or not inert_function_definition(
                statement, postponed=postponed
            ):
                break
            if statement.name == reused.name and statement.lineno == reused.line_range[0]:
                return
        raise RefactoringError("An existing shared helper is unavailable before reentrant imports")

    def _settle_helper_name(
        self, proposal: RefactoringProposal, related_paths: List[str]
    ) -> _HelperNaming:
        """Fix the helper's final name once, before any file is rendered.

        A generated name is allocated against every file the proposal touches
        so it stays unique across them, and against the names the project's
        other sources already define where the helper would live
        (``HelperNameClaims``). A method helper is class-private
        (:meth:`_method_helper_name`). A module-level helper called from
        inside a class body cannot start with two underscores, which the body
        would mangle into another name. A user-provided name is kept, made
        class-private for a method helper; a reused function keeps the name the
        calls already use.
        """
        original_name = proposal.extracted_function.name
        declaration_names = self._type_declaration_names(proposal)
        called_in_a_class = any(
            replacement.class_name is not None for replacement in proposal.replacements
        )
        if proposal.reused_function is not None:
            pass  # the calls already name an existing function; it keeps its name
        elif proposal.insert_into_class is not None:
            proposal.extracted_function.name = self._method_helper_name(
                proposal, proposal.insert_into_class, related_paths, declaration_names
            )
        elif original_name == "__extracted_func" or (
            called_in_a_class and re.fullmatch(r"__extracted_func(?:_\d+)?", original_name)
        ):
            prefix = "_extracted_func" if called_in_a_class else "__extracted_func"
            taken = declaration_names | self._helper_names_in_project(proposal.file_path).namespace
            proposal.extracted_function.name = self._allocate_helper_name(
                proposal.file_path, prefix=prefix, related_paths=related_paths
            )
            while proposal.extracted_function.name in taken:
                proposal.extracted_function.name = self._allocate_helper_name(
                    proposal.file_path, prefix=prefix, related_paths=related_paths
                )
        if proposal.extracted_function.name in declaration_names:
            raise RefactoringError("The helper name conflicts with its type declarations")
        return self._helper_naming(proposal, original_name=original_name)

    def _method_helper_name(
        self,
        proposal: RefactoringProposal,
        host: str,
        related_paths: List[str],
        declaration_names: Set[str],
    ) -> str:
        """A class-private name for a method helper of ``host``: ``__extracted_func_N``.

        ``host`` stores it as ``_Host__extracted_func_N`` and its methods call
        it as ``self.__extracted_func_N()``, which the compiler rewrites the
        same way, so no subclass, in the project or outside it, can override
        it or collide with it: a subclass's own ``__extracted_func_N`` is
        stored under the subclass's name. The name must be free only in that
        stored form, among the members the project's sources already define
        (``HelperNameClaims.members``); a same-named class elsewhere that
        defines the unmangled name claims it too, because Python mangles by
        name and not by class. A class named only with underscores mangles
        nothing, so pair evaluation never gives it a method helper.
        """
        prefix = mangling_prefix(host)
        if prefix is None:
            raise RefactoringError(
                f"Class {host} is named only with underscores, so no name in it is private"
                " and it cannot take a method helper"
            )
        original = proposal.extracted_function.name
        if not is_generated_helper_name(original):
            # A caller's own name, made class-private as every method helper is.
            private = original if is_class_private(original) else "__" + original.lstrip("_")
            if not is_class_private(private):
                raise RefactoringError(f"The method helper name {original!r} cannot be private")
            return private
        claimed = self._helper_names_in_project(proposal.file_path).members
        while True:
            name = self._allocate_helper_name(
                proposal.file_path, prefix="__extracted_func", related_paths=related_paths
            )
            if name not in declaration_names and prefix + name not in claimed:
                return name

    def _refuse_calls_outside_the_host(self, proposal: RefactoringProposal) -> None:
        """Refuse a method helper any of whose calls lies outside its own class's body.

        ``self.__extracted_func_0()`` reaches ``_A__extracted_func_0`` only when
        it is written in ``A``'s body, not in a class nested there nor in
        another module; anywhere else the compiler rewrites it to another
        name, or none. Pair evaluation calls a method helper only from methods
        of its class, so a site elsewhere is a proposal built by other means,
        whose output would raise ``AttributeError`` where it ran.
        """
        host = next(
            (
                node
                for node in self._parse_source("".join(self._source_lines(proposal.file_path))).body
                if isinstance(node, ast.ClassDef) and node.name == proposal.insert_into_class
            ),
            None,
        )
        for replacement in proposal.replacements:
            start, end = replacement.line_range
            outside = (
                host is None
                or (replacement.file_path or proposal.file_path) != proposal.file_path
                or not (host.body[0].lineno <= start and end <= (host.end_lineno or host.lineno))
                or any(
                    node is not host
                    and isinstance(node, ast.ClassDef)
                    and node.lineno <= start
                    and end <= (node.end_lineno or node.lineno)
                    for node in ast.walk(host)
                )
            )
            if outside:
                raise RefactoringError(
                    f"A method helper of {proposal.insert_into_class} is class-private and can be"
                    f" called only from that class's own body, not from line {start}"
                )

    def _helper_names_in_project(self, file_path: str) -> HelperNameClaims:
        """What the project around ``file_path`` already defines under helper-shaped names.

        Names are allocated against the files under analysis, and a file
        outside them can still own one: an assignment ``lib._extracted_func_0
        = ...`` there would replace a module-level helper of that name, and a
        class member stored as ``_A__extracted_func_0`` would override a method
        helper of ``A``. So the whole project is read, once per engine, in the
        same directories the consumer scan reads. The project is found from
        the file's original location, since an output directory is only a copy
        of part of it.
        """
        root = find_project_root(Path(self._origin_of(file_path)))
        key = str(root)
        names = self._project_helper_names.get(key)
        if names is None:
            names = self._project_helper_names[key] = _claimed_helper_names(root)
        return names

    def _materialize_file(
        self,
        proposal: RefactoringProposal,
        naming: _HelperNaming,
        file_path: str,
        replacements: List[Replacement],
    ) -> str:
        """One file's new source: its call sites spliced in, then the helper or its import."""
        lines = list(self._source_lines(file_path))
        original = "".join(lines)
        protected = (
            tuple(
                definition.line_range
                for definition in protected_definitions(original, self._parse_source(original))
            )
            if "# towel: no-extract" in original
            else ()
        )
        if any(
            overlaps_protected(replacement.line_range, protected) for replacement in replacements
        ):
            raise RefactoringError("Cannot replace code in a function marked # towel: no-extract")
        # Host selection proved an import safe at the original module's
        # boundary. Replacing an early helper definition with an alias must
        # not move that boundary below the alias that needs the import.
        import_position = (
            self._find_import_position(lines) if file_path != proposal.file_path else None
        )
        if import_position is not None and any(
            (statement.end_lineno or statement.lineno) > import_position
            for statement in _runtime_star_imports(self._parse_source("".join(lines)))
        ):
            raise RefactoringError("A later star import can overwrite the borrowed helper")
        self._splice_call_sites(proposal, naming, file_path, lines, replacements)
        if proposal.reused_function is not None and file_path == proposal.file_path:
            pass  # the function the calls target is already defined here
        elif file_path == proposal.file_path:
            self._insert_helper(proposal, file_path, lines)
        elif not proposal.insert_into_class:
            before = "".join(lines)
            self._insert_helper_import(proposal, file_path, lines, position=import_position)
            self._refuse_relative_import_in_a_script(
                before, "".join(lines), file_path, proposal.extracted_function.name
            )
        assembled = "".join(lines)
        if self.file_finisher is not None:
            handoff = any(r.argument_handoff is not None for r in proposal.replacements)
            prove_ast = handoff and formatting_repeatability(self.file_finisher) is None
            before_ast = canonical_dump(ast.parse(assembled)) if prove_ast else None
            assembled = self.file_finisher(file_path, assembled)
            if prove_ast:
                try:
                    after = canonical_dump(ast.parse(assembled))
                except SyntaxError as error:
                    raise RefactoringError(
                        "File finisher changed the argument handoff AST"
                    ) from error
                if before_ast != after:
                    raise RefactoringError("File finisher changed the argument handoff AST")
        require_protected_definitions_unchanged(original, assembled)
        return assembled

    def _splice_call_sites(
        self,
        proposal: RefactoringProposal,
        naming: _HelperNaming,
        file_path: str,
        lines: List[str],
        replacements: List[Replacement],
    ) -> None:
        """Replace each duplicate block of ``lines`` with its generated call, last first.

        Exactly the block's text is replaced (``splicing``): its first and last
        lines keep any statement written on them outside it.
        """
        ascending = sorted(replacements, key=lambda replacement: replacement.line_range)
        if any(
            left.line_range[1] >= right.line_range[0]
            for left, right in zip(ascending, ascending[1:])
        ):
            raise ValueError(f"Overlapping replacements: {file_path}")
        # Splicing from the bottom up keeps every earlier range valid.
        for repl in reversed(ascending):
            start_line, end_line = repl.line_range
            if not 1 <= start_line <= end_line <= len(lines):
                raise ValueError(f"Invalid replacement range {start_line}-{end_line}: {file_path}")
            block_lines = lines[start_line - 1 : end_line]
            first = block_lines[0]
            indentation = first[: len(first) - len(first.lstrip())]
            replacement_code = self._format_snippet(
                preserve_call_source(
                    self._call_site(proposal, naming, repl),
                    "".join(self._source_lines(file_path)),
                ),
                file_path,
                indentation,
                preserve_ast=True,
            )
            spliced = splice_block(
                block_lines, repl.columns or whole_lines(block_lines), replacement_code
            )
            # A call to an existing function needs no naming, so it is not logged.
            if proposal.reused_function is None:
                self._change_log.append(
                    AppliedChange(
                        helper=naming.final_name,
                        path=file_path,
                        line=start_line,
                        before=spliced.replaced,
                        after=replacement_code,
                    )
                )
            lines[start_line - 1 : end_line] = spliced.lines

    def _insert_helper(
        self, proposal: RefactoringProposal, file_path: str, lines: List[str]
    ) -> None:
        """Insert the helper into the canonical file's ``lines`` where the proposal places it."""
        self._bind_annotation_names(proposal, file_path, lines)
        if proposal.insert_into_function:
            self._insert_helper_into_function(proposal, lines)
        elif proposal.insert_into_class:
            if proposal.helper_type_declarations:
                self._insert_method_type_declarations(proposal, lines)
            self._insert_helper_into_class(proposal, file_path, lines)
        else:
            self._insert_helper_at_module_level(proposal, lines)

    def _insert_helper_into_function(self, proposal: RefactoringProposal, lines: List[str]) -> None:
        if proposal.insert_into_function is None:
            raise RefactoringError("A function-hosted helper needs its host's name")
        fn_insert_info = self._find_function_insert_position_before_body_statements(
            "".join(lines), proposal.insert_into_function
        )
        unit = indentation_unit("".join(self._source_lines(proposal.file_path)))
        inner_indent = fn_insert_info[1] + unit if fn_insert_info is not None else ""
        fn_lines = [
            line + "\n"
            for line in self._helper_text(
                proposal, proposal.extracted_function, inner_indent
            ).split("\n")
        ]
        if fn_insert_info is None:
            insert_line = self._find_insert_position(lines)
            lines[insert_line:insert_line] = fn_lines + ["\n", "\n"]
            return
        insert_at, _ = fn_insert_info
        indented = indent_rendered("".join(fn_lines), inner_indent, unit).splitlines(keepends=True)
        lines[insert_at:insert_at] = _padded(lines, insert_at, indented)

    def _insert_helper_into_class(
        self, proposal: RefactoringProposal, file_path: str, lines: List[str]
    ) -> None:
        if proposal.insert_into_class is None:
            raise RefactoringError("A class-hosted helper needs its host's name")
        self._prepare_extracted_method_signature(
            proposal.extracted_function,
            proposal.method_kind or "instance",
            proposal.method_param_name,
        )
        insert_info = self._find_class_insert_position("".join(lines), proposal.insert_into_class)
        if insert_info is None:
            raise RefactoringError(
                f"Class {proposal.insert_into_class} is not a unique module-level "
                f"class in {file_path}; cannot insert a method"
            )
        insert_line_zero_based, method_indent = insert_info
        method_lines = [
            line + "\n"
            for line in self._helper_text(
                proposal, proposal.extracted_function, method_indent
            ).split("\n")
        ]
        unit = indentation_unit("".join(self._source_lines(file_path)))
        indented = indent_rendered("".join(method_lines), method_indent, unit).splitlines(
            keepends=True
        )
        insert_at = insert_line_zero_based + 1
        if (proposal.method_kind or "instance") == "instance":
            # Where the class's attributes keep the declarations they had.
            ordered = method_helper_position(
                "".join(lines),
                proposal.insert_into_class,
                proposal.extracted_function,
                proposal.method_param_name or "self",
            )
            insert_at = insert_at if ordered is None else ordered
        lines[insert_at:insert_at] = _padded(lines, insert_at, indented)

    def _insert_helper_at_module_level(
        self, proposal: RefactoringProposal, lines: List[str]
    ) -> None:
        if _shared_module_helper(proposal):
            helper = _early_module_helper(proposal.extracted_function)
            if proposal.helper_type_declarations:
                runtime_names = set().union(*(loaded_names(statement) for statement in helper.body))
                if runtime_names & self._type_declaration_names(proposal):
                    raise RefactoringError(
                        "A shared helper's body cannot require type declarations before reentrant imports"
                    )
                dependencies = self._type_declaration_dependencies(proposal)
                declared_at = self._type_declaration_position(
                    lines, dependencies, self._find_insert_position(lines, dependencies)
                )
                declarations = ast.Module(
                    body=list(proposal.helper_type_declarations), type_ignores=[]
                )
                declaration_lines = [
                    line + "\n"
                    for line in self._render(declarations, proposal.file_path).split("\n")
                ]
                lines[declared_at:declared_at] = _padded(lines, declared_at, declaration_lines)
            source = "".join(lines)
            insert_line = early_helper_line(lines, self._parse_source(source))
            unit = indentation_unit("".join(self._source_lines(proposal.file_path)))
            func_lines = [
                line + "\n"
                for line in indent_rendered(self._helper_text(proposal, helper), "", unit).split(
                    "\n"
                )
            ]
            lines[insert_line:insert_line] = _padded(lines, insert_line, func_lines, blank_lines=2)
            return
        node: ast.AST = proposal.extracted_function
        dependencies = self._placeable_dependencies(
            "".join(lines),
            self._annotation_names(proposal.extracted_function),
            Path(proposal.file_path),
        )
        if proposal.helper_type_declarations:
            node = ast.Module(
                body=[*proposal.helper_type_declarations, proposal.extracted_function],
                type_ignores=[],
            )
            dependencies |= self._type_declaration_dependencies(proposal)
        unit = indentation_unit("".join(self._source_lines(proposal.file_path)))
        func_lines = [
            line + "\n"
            for line in indent_rendered(self._helper_text(proposal, node), "", unit).split("\n")
        ]
        insert_line = self._find_insert_position(lines, dependencies)
        if proposal.helper_type_declarations:
            insert_line = self._type_declaration_position(lines, dependencies, insert_line)
        lines_to_insert: List[str] = []
        if insert_line > 0:
            blank_lines_before = 0
            check_line = insert_line - 1
            while check_line >= 0 and not lines[check_line].strip():
                blank_lines_before += 1
                check_line -= 1
            if blank_lines_before < 2:
                lines_to_insert.extend(["\n"] * (2 - blank_lines_before))
        lines_to_insert.extend(func_lines)
        lines_to_insert.extend(["\n", "\n"])
        lines[insert_line:insert_line] = lines_to_insert

    def _placeable_dependencies(self, source: str, names: Set[str], path: Path) -> Set[str]:
        """The annotation names the helper may be placed after; refuse when one it needs is not.

        A helper placed after a definition its annotations name can spell it
        bare, but only when nothing before that definition runs code that
        could call the helper (``placeable_after``): ``Y = f()`` above
        ``class Late`` calls the helper before a helper below ``Late`` exists.
        Where annotations are never evaluated (``from __future__ import
        annotations``) such a name needs no ordering at all; elsewhere a bare
        annotation read before its definition is a ``NameError`` at import,
        and the proposal is declined.
        """
        # The names ``_find_insert_position`` would move the helper past.
        module_names: Set[str] = set()
        for statement in self._parse_source(source).body:
            if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                module_names.add(statement.name)
            elif isinstance(statement, ast.Assign):
                module_names.update(t.id for t in statement.targets if isinstance(t, ast.Name))
            elif isinstance(statement, ast.AnnAssign) and isinstance(statement.target, ast.Name):
                module_names.add(statement.target.id)
        ordered = names & module_names
        blocked = ordered - self.placeable_after(source, path=path, cache=self.import_graph)
        if blocked and not _postpones_annotations(source):
            raise RefactoringError(
                f"The helper's annotations name {sorted(blocked)}, defined after code that"
                " could call the helper"
            )
        return ordered - blocked

    def _insert_method_type_declarations(
        self, proposal: RefactoringProposal, lines: List[str]
    ) -> None:
        """Keep fresh method binders at module scope, before the host class."""
        classes = [
            node
            for node in self._parse_source("".join(lines)).body
            if isinstance(node, ast.ClassDef) and node.name == proposal.insert_into_class
        ]
        if len(classes) != 1:
            raise RefactoringError("Type declarations need one module-level host class")
        owner = classes[0]
        class_start = min([owner.lineno, *(item.lineno for item in owner.decorator_list)]) - 1
        dependencies = self._type_declaration_dependencies(proposal)
        position = self._type_declaration_position(
            lines, dependencies, self._find_insert_position(lines, dependencies)
        )
        if position > class_start:
            raise RefactoringError("A method type declaration depends on a binding after its host")
        module = ast.Module(body=list(proposal.helper_type_declarations), type_ignores=[])
        rendered = [line + "\n" for line in self._render(module, proposal.file_path).split("\n")]
        lines[position:position] = _padded(lines, position, rendered)

    @staticmethod
    def _type_declaration_dependencies(proposal: RefactoringProposal) -> Set[str]:
        return {
            name
            for statement in proposal.helper_type_declarations
            for name in loaded_names(statement)
        } - Materialization._type_declaration_names(proposal)

    @staticmethod
    def _type_declaration_names(proposal: RefactoringProposal) -> Set[str]:
        return {
            name
            for statement in proposal.helper_type_declarations
            for name in bindings_of(statement, into_nested_scopes=False)
        }

    def _type_declaration_position(
        self, lines: List[str], dependencies: Set[str], insert_line: int
    ) -> int:
        """Keep eager declaration dependencies available before the helper can be called."""
        code = ImportTimeCode("".join(lines))
        movable = True
        for statement, runs_code in zip(code.tree.body, code.statements()):
            movable = movable and not runs_code
            if not dependencies.intersection(bindings_of(statement, into_nested_scopes=False)):
                continue
            if not movable or isinstance(statement, (ast.If, ast.Try)):
                raise RefactoringError(
                    "A helper type declaration depends on an unavailable binding"
                )
            insert_line = max(insert_line, statement.end_lineno or statement.lineno)
        return insert_line

    def _refuse_relative_import_in_a_script(
        self, before: str, after: str, file_path: str, helper_name: str
    ) -> None:
        """Refuse a relative helper import in a module that still runs as a script by path.

        Run by its path, a module has no package, so ``from .host import
        helper`` raises there; pair evaluation admitted the borrower only for an
        absolute import its leading imports already make resolvable
        (``import_graph._breaks_run_by_path``). One whose leading imports are
        already relative fails by path anyway, at that import.
        """
        tree = self._parse_source(before)
        if not runs_as_script(before, tree, Path(file_path)) or fails_run_by_path(tree):
            return
        if any(
            isinstance(node, ast.ImportFrom)
            and node.level
            and any(alias.name == helper_name for alias in node.names)
            for node in self._parse_source(after).body
        ):
            raise RefactoringError(
                f"{file_path} runs as a script by its path, where the relative import of"
                f" {helper_name} could not resolve"
            )

    def _insert_helper_import(
        self,
        proposal: RefactoringProposal,
        file_path: str,
        lines: List[str],
        *,
        position: Optional[int] = None,
    ) -> None:
        """Import the module-level helper into a file whose call sites need it.

        The import is spelled as the program's own imports show it works
        wherever the program runs (``ImportModel.spelling``; docs/design/DECISIONS.md,
        "Import names come from the program"): relatively between modules of
        one package, unless the importing file spells its own package
        absolutely, and absolutely across top-level packages only where the
        importing package already imports the other. It is never read from
        packaging metadata, nor from where a run happens to be writing: the
        model is read from the project the stage copies. Host selection
        admits a host only when every borrower has such a spelling, so one
        missing here is a proposal built by other means, refused rather than
        guessed at.
        """
        if not self.cross_module_helpers:
            # Pairing never forms such a proposal; one built by other means
            # would add a dependency between modules nobody asked for.
            raise RefactoringError(
                f"{file_path} would import {proposal.extracted_function.name} from"
                f" {proposal.file_path}: helpers are shared across modules only with"
                " cross_module_helpers (--cross-module)"
            )
        importer, provider = Path(file_path), Path(proposal.file_path)
        spelling = self.import_graph.program_for(provider).spelling(importer, provider)
        if spelling is None:
            raise RefactoringError(
                f"No import of {provider} from {importer} is known to work: the program's"
                " own imports show none"
            )
        self._ensure_import(
            lines, spelling.module, proposal.extracted_function.name, position=position
        )

    def _ensure_import(
        self, lines: List[str], module_name: str, name: str, *, position: Optional[int] = None
    ) -> None:
        """Add ``from module_name import name`` at the import position unless a line already says so.

        Only for a helper's own import into a module that calls it: the name is
        private and allocated past every helper-shaped word of the files the
        proposal touches, so it binds nothing the module had. What annotations
        need is bound by :meth:`_bind_annotation_names`.
        """
        import_line = f"from {module_name} import {name}\n"
        if not any(import_line.strip() == ln.strip() for ln in lines):
            lines.insert(
                self._find_import_position(lines) if position is None else position, import_line
            )

    def _bind_annotation_names(
        self, proposal: RefactoringProposal, file_path: str, lines: List[str]
    ) -> None:
        """Bind what the helper's annotations name and the module does not, and spell them so.

        The ``typing`` names the annotations use, and the classes they need a
        checker to import, are bound under private names no text of the module
        spells, or through a binding the module already has that certainly
        means the same (``annotation_imports``), and the helper's annotations
        and type declarations are rewritten to read them there. A public name
        written into the module would reach every module that star-imports
        it, and a taken one would rebind what the module's own code reads.
        The type declarations' own bindings are held to the same rule.
        """
        typing_names: List[str] = []
        for module_name, name in proposal.required_imports:
            if module_name != "typing":
                raise RefactoringError(
                    f"The helper's annotations need {module_name}.{name}, for which no private"
                    " spelling is known"
                )
            typing_names.append(name)
        declarations = proposal.helper_type_declarations
        if not typing_names and not proposal.type_checking_imports and not declarations:
            return
        host_words = words_of("".join(self._source_lines(file_path)), "".join(lines))
        refuse_public_or_taken(bound_by(declarations), host_words)
        taken = host_words | words_of(
            ast.unparse(proposal.extracted_function),
            *(ast.unparse(declaration) for declaration in declarations),
        )
        plan = annotation_imports(
            "".join(lines),
            taken,
            typing_names,
            proposal.type_checking_imports,
            self._find_import_position(lines, typing_only=True),
            joins_guard=_guard_body_start(lines) is not None,
        )
        proposal.extracted_function = respelled_helper(
            proposal.extracted_function, plan.respellings
        )
        proposal.helper_type_declarations = respelled_declarations(declarations, plan.respellings)
        self._write_annotation_imports(file_path, lines, plan)

    def _ensure_type_checking_import(
        self, lines: List[str], module_name: str, name: str, file_path: Optional[str] = None
    ) -> str:
        """State ``from module_name import name`` where only a checker reads it; the name bound.

        The one import :meth:`_bind_annotation_names` would write for an
        annotation that needs ``name``, with nothing else wanted: under a
        private alias, or the name an existing guard already binds it to.
        """
        plan = annotation_imports(
            "".join(lines),
            words_of("".join(lines)),
            (),
            ((module_name, name),),
            self._find_import_position(lines, typing_only=True),
            joins_guard=_guard_body_start(lines) is not None,
        )
        self._write_annotation_imports(file_path, lines, plan)
        return plan.respellings.get(name, name)

    def _write_annotation_imports(
        self, file_path: Optional[str], lines: List[str], plan: AnnotationImports
    ) -> None:
        """Write ``plan``'s imports into ``lines``: ``typing``'s alias, then the type-only imports.

        The literal integer comparison 0 > 1 is always false,
        so changing typing.TYPE_CHECKING cannot execute these imports or close
        a cycle. Only a guard with the same immutable runtime proof is extended.
        Existing imported-flag guards keep their original bodies and behavior.
        The import takes the guard's indentation, and a new guard is checked
        against the same AST proof used by import and effect analysis.
        """
        if plan.typing_import is not None:
            lines.insert(
                self._find_import_position(lines, typing_only=True), plan.typing_import + "\n"
            )
        if not plan.guarded:
            return
        existing = _guard_body_start(lines)
        if existing is not None:
            index, indent = existing
            lines[index:index] = [f"{indent}{guarded.statement}\n" for guarded in plan.guarded]
            return
        if plan.guard_test is None:
            raise RefactoringError("Type-only imports need a guard, and none was planned")
        at = self._find_import_position(lines, typing_only=True)
        lines[at:at] = [
            "\n",
            self._guard_header(file_path, plan.guard_test),
            *(f"    {guarded.statement}\n" for guarded in plan.guarded),
        ]
        source = "".join(lines)
        tree = self._parse_source(source)
        guards = TypeCheckingGuards(tree)
        if not any(
            isinstance(statement, ast.If)
            and statement.lineno == at + 2
            and guards.never_true(statement.test, order=order)
            for order, statement in enumerate(tree.body)
        ):
            raise RefactoringError(
                f"The guard written for type-only imports, if {plan.guard_test}, is not one"
                " the module resolves as never true"
            )

    def _guard_header(self, file_path: Optional[str], test: str) -> str:
        """``if <test>:``, marked for coverage.py when only the mark excludes it.

        The guarded body never runs, so the project's coverage counts it as
        missed unless it is excluded. coverage.py's own defaults exclude ``if
        TYPE_CHECKING:`` and ``if typing.TYPE_CHECKING:``, not a guard through
        the literal integer comparison, which the defaults' ``# pragma: no
        cover`` excludes instead; a project whose exclusions already match
        the guard gets no mark.
        """
        header = f"if {test}:"
        marked = f"{header}  # pragma: no cover"
        pattern = (
            self._coverage_exclusion(file_path).pattern
            if file_path is not None
            else CoverageExclusion().pattern
        )
        if not excluded_lines(header, pattern) and excluded_lines(marked, pattern):
            return marked + "\n"
        return header + "\n"

    def _verify_helper_call_arity(
        self,
        modified_files: Dict[str, str],
        helper_name: str,
        method_kind: Optional[MethodKind],
    ) -> None:
        """Fail loudly if any generated call cannot bind to the generated helper.

        Method conversion and receiver removal happen after the instantiation
        check, so this compares the rendered helper signature with every call
        that names it. Bound calls omit the receiver; static calls do not.
        """
        parameters: Optional[int] = None
        for source in modified_files.values():
            for node in ast.walk(self._parse_source(source)):
                if (
                    isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and node.name == helper_name
                ):
                    parameters = len(node.args.posonlyargs) + len(node.args.args)
        if parameters is None:
            raise RefactoringError(f"Helper {helper_name} was not emitted")
        for path, source in modified_files.items():
            for node in ast.walk(self._parse_source(source)):
                if not isinstance(node, ast.Call):
                    continue
                function = node.func
                if isinstance(function, ast.Name) and function.id == helper_name:
                    expected = parameters
                elif isinstance(function, ast.Attribute) and function.attr == helper_name:
                    expected = parameters if method_kind == "staticmethod" else parameters - 1
                else:
                    continue
                if node.keywords or any(isinstance(arg, ast.Starred) for arg in node.args):
                    continue
                if len(node.args) != expected:
                    raise RefactoringError(
                        f"Generated call to {helper_name} passes {len(node.args)} arguments "
                        f"but the helper binds {expected}: {path}"
                    )


def _legacy_parameters(helper: ast.FunctionDef) -> ast.FunctionDef:
    """Keep source order without a slash or an invalid legacy positional-only name."""
    rewritten = copy.deepcopy(helper)
    arguments = rewritten.args
    arguments.args = arguments.posonlyargs + arguments.args
    arguments.posonlyargs = []
    # Include identifiers in nested scopes: a new spelling must not capture a
    # nested binding, import, or attribute used by the generated body.
    taken = {
        value
        for node in ast.walk(rewritten)
        for _, value in ast.iter_fields(node)
        if isinstance(value, str) and value.isidentifier()
    }
    for node in ast.walk(rewritten):
        if isinstance(node, (ast.Global, ast.Nonlocal)):
            taken.update(node.names)
    renames: Dict[str, str] = {}
    ordinary_seen = False
    for parameter in arguments.args:
        if not parameter.arg.startswith("__param_"):
            ordinary_seen = True
        elif ordinary_seen:
            base = parameter.arg[1:]
            name = base
            suffix = 0
            while name in taken:
                suffix += 1
                name = f"{base}_{suffix}"
            taken.add(name)
            renames[parameter.arg] = name
            parameter.arg = name
    for node in ast.walk(rewritten):
        if isinstance(node, ast.Name):
            node.id = renames.get(node.id, node.id)
        elif isinstance(node, ast.Nonlocal):
            node.names = [renames.get(name, name) for name in node.names]
    return rewritten


def _runtime_star_imports(tree: ast.Module) -> Tuple[ast.ImportFrom, ...]:
    """Star imports that may bind module names when the module is imported."""
    return tuple(
        statement
        for statement in _import_statements(tree, "at_import", TypeCheckingGuards(tree))
        if isinstance(statement, ast.ImportFrom)
        and any(alias.name == "*" for alias in statement.names)
    )


def _shared_module_helper(proposal: RefactoringProposal) -> bool:
    """Whether any call site belongs to a file other than the helper's host."""
    host = Path(proposal.file_path).resolve()
    return any(
        Path(replacement.file_path or proposal.file_path).resolve() != host
        for replacement in proposal.replacements
    )


def _early_module_helper(helper: ast.FunctionDef) -> ast.FunctionDef:
    """An inert copy whose definition needs no module binding to have run yet.

    Module imports can return a partial module, so a helper shared with
    another module precedes ordinary imports and effects. Quoted annotations
    retain checker meaning without looking up bindings early. Eager defaults,
    decorators and native generic parameter scopes need separate proofs and
    are refused. Generated helpers normally have none of them.
    """
    rewritten = copy.deepcopy(helper)

    def deferred(annotation: Optional[ast.expr]) -> Optional[ast.expr]:
        if annotation is None or isinstance(annotation, ast.Constant):
            return annotation
        return ast.copy_location(ast.Constant(value=ast.unparse(annotation)), annotation)

    arguments = rewritten.args
    for parameter in (*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs):
        parameter.annotation = deferred(parameter.annotation)
    for variadic in (arguments.vararg, arguments.kwarg):
        if variadic is not None:
            variadic.annotation = deferred(variadic.annotation)
    rewritten.returns = deferred(rewritten.returns)
    if not inert_function_definition(rewritten):
        raise RefactoringError("A shared helper's definition must be inert before module imports")
    return rewritten


def _postpones_annotations(source: str) -> bool:
    """Whether the module is written under ``from __future__ import annotations``."""
    try:
        body = ast.parse(source).body
    except SyntaxError:
        return False
    return any(
        isinstance(statement, ast.ImportFrom)
        and statement.level == 0
        and statement.module == "__future__"
        and any(alias.name == "annotations" for alias in statement.names)
        for statement in body
    )


_HELPER_SHAPED = re.compile(r"(?<!\w)\w*extracted_func(?:_\d+)?(?!\w)")
"""A word a helper name could be: a generated name, or one a class body mangled."""


def _claimed_helper_names(root: Path) -> HelperNameClaims:
    """The helper-shaped names that sources under ``root`` define where a helper could be.

    A module-level helper is reached as an attribute of its module, so an
    attribute store or deletion claims its name. A method helper is
    class-private and reached as ``_A__name``, so a class-body binding or
    attribute store under that name claims it; a subclass's
    ``_extracted_func_0`` cannot reach it. Reflective namespace and class
    mutation is outside the contract. A mere call or mention takes nothing.
    A file that does not parse
    cannot be told apart, so every helper-shaped word in it counts, spelled
    as it stands and under every class's name. Past the consumer scan's limit
    the project cannot be read whole, and the run stops, as a typed run's
    consumer scan does, rather than choose a name some unread file may own.
    """
    namespace: Set[str] = set()
    members: Set[str] = set()
    count = 0
    for parent, directories, files in os.walk(root, onerror=lambda _: None):
        directories[:] = scanned_directories(parent, directories)
        for name in files:
            if not name.endswith((".py", ".pyi")):
                continue
            count += 1
            if count > MAXIMUM_FILES:
                raise ProjectScanLimitError(
                    f"{root} holds more than {MAXIMUM_FILES} Python files, so which helper"
                    " names its sources already use cannot be established. Towel reads"
                    " the project from the nearest directory with a pyproject.toml,"
                    " setup.cfg or setup.py; give the code one, or move it out of the"
                    " larger tree"
                )
            try:
                text = Path(parent, name).read_bytes().decode("utf-8", errors="replace")
            except OSError:
                continue
            if "extracted_func" not in text:
                continue
            claims = _claims_in(text)
            namespace |= claims.namespace
            members |= claims.members
    return HelperNameClaims(frozenset(namespace), frozenset(members))


def _claims_in(text: str) -> HelperNameClaims:
    """Of the helper-shaped names ``text`` defines, those it defines where a helper could be.

    Each is the name as stored: a class member or an attribute stored inside
    a class body is mangled with the innermost class whose body holds it.
    """
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return _claims_of_unreadable_source(text)
    owners = mangling_classes(tree)
    namespace: Set[str] = set()
    members: Set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            members.update(_member_names(node))
        elif isinstance(node, ast.Attribute) and isinstance(node.ctx, (ast.Store, ast.Del)):
            owner = owners.get(node)
            namespace.add(mangled(node.attr, owner.name if owner is not None else None))
    shaped = {name for name in namespace | members if _HELPER_SHAPED.fullmatch(name)}
    return HelperNameClaims(
        frozenset(shaped & namespace), frozenset(shaped & (members | namespace))
    )


def _claims_of_unreadable_source(text: str) -> HelperNameClaims:
    """Every helper-shaped word of a file that does not parse, as it stands and in every class."""
    words = set(_HELPER_SHAPED.findall(text))
    classes = {match.lstrip("_") for match in re.findall(r"\bclass\s+(\w+)", text)}
    private = {mangled(word, owner) for word in words for owner in classes if owner}
    return HelperNameClaims(frozenset(words), frozenset(words | private))


def _member_names(node: ast.ClassDef) -> Set[str]:
    """Every name ``node``'s body binds, as the class stores it (``__x`` in ``A`` is ``_A__x``)."""
    defined: Set[str] = set()
    pending: List[ast.AST] = list(node.body)
    while pending:
        member = pending.pop()
        if isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            defined.add(mangled(member.name, node.name))
            continue
        if isinstance(member, ast.Name) and isinstance(member.ctx, ast.Store):
            defined.add(mangled(member.id, node.name))
        pending.extend(ast.iter_child_nodes(member))
    return defined


def _guard_body_start(lines: List[str]) -> Optional[Tuple[int, str]]:
    """Where a line joins a locally proved false comparison guard, and its indent.

    Only a guard at module level: one inside a function or class would take
    the import out of the scope the annotation reads it in. A guard is one
    ``TypeCheckingGuards`` resolves as never true where it runs; a test that
    reads through an imported flag is not one. Literal False is not joined:
    pyright hides its imports from annotations. A guard
    whose body shares its header's line has no line to join, nor has a module
    that does not parse or whose lines do not match its statements; each of
    those gets a guard of its own.
    """
    source = "".join(lines)
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return None
    guards = TypeCheckingGuards(tree)
    for order, statement in enumerate(tree.body):
        if (
            not isinstance(statement, ast.If)
            or not isinstance(statement.test, ast.Compare)
            or not guards.never_true(statement.test, order=order)
        ):
            continue
        first = statement.body[0]
        index = first.lineno - 1
        if first.lineno == statement.lineno or index >= len(lines):
            continue
        line = lines[index]
        indent = line[: len(line) - len(line.lstrip(" \t"))]
        # The indent is ASCII, so its length is also the byte offset the
        # parser reports; a mismatch means these lines are not the parser's.
        if indent and len(indent) == first.col_offset:
            return index, indent
    return None
