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

"""The fixed-point drivers: apply one proposal, re-analyze, repeat.

The single-file loop re-analyzes one module after each application. The
directory loop analyzes the whole project, applies the best proposal,
re-analyzes the files it rewrote for localized follow-ups, and when that
queue drains re-pairs changed files and previously declined proposals.
An unchanged project with only declined proposals is a fixed point.
The run stops there or when the iteration bound is reached. Progress follows the
progress mode: ``auto`` (terminal-only bars, with a built-in fallback),
``tqdm`` (the same with a warning if tqdm is unavailable), ``detail``
(a line per pass), or ``none``.
"""

from __future__ import annotations

from towel.execution_budget import (
    BudgetExpired,
    abandon_budget,
    check_budget,
    has_time_limit,
    recording_application,
)

from contextlib import contextmanager
import dataclasses
import os
from dataclasses import dataclass, field
import textwrap
import time
from towel.source_files import current_source_policy, source_copy, with_source_policy
from towel.program_files import skip_nonprogram_file

from pathlib import Path
import ast
from typing import (
    Callable,
    Iterator,
    Literal,
    Dict,
    FrozenSet,
    List,
    Mapping,
    NamedTuple,
    Optional,
    Sequence,
    Set,
    Tuple,
    TypeVar,
    Union,
)
from ..canonical_ast import canonical_dump
from .defaults import DEFAULT_MAX_ITERATIONS
from .exceptions import (
    CheckerUnavailableError,
    TypeRejectedExtraction,
    RefactoringError,
    RepeatedStatementGroup,
    UnprofitableHelper,
    UncheckedCodeError,
    Untypeable,
    UntypeableExtraction,
    UnverifiableChangeError,
)
from .models import (
    AnalysisCensus,
    BlockLocation,
    LeftAlone,
    PairTally,
    RefactoringProposal,
    RejectReason,
    NotExamined,
    SkippedFile,
    TerminationReason,
)
from .pair_locations import ModuleCondition, PairLocations, ReasonPlaces, SavedPairLocations
from .overlap import filter_overlapping_proposals
from .progress import (
    write_note,
    DEFAULT_PROGRESS,
    ProgressRenderer,
    ProgressBarFactory,
    ProgressMode,
    normalize_progress,
    progress_run,
    wants_bar,
)
from towel.changes import ChangePlan, StaleSource, apply_changes
from ..consumers import MAXIMUM_FILES
from ..diagnostics import LOG, OVERLAP, REJECTIONS, TYPES, VALIDATION, debugging, public_log_paths
from ..formatting import FormattingChangedCode, LintRejected
from ..filesystem import (
    StagedProject,
    copy_project,
    refuse_unusable_output,
    staged_changes,
    staged_project,
)
from ..program_files import refuse_unparsed_program
from ..project_layout import find_project_root
from ..source_text import UnencodableText, decode_source, encode_like, read_source
from ..type_inference import relocate_oracle

from .annotation_wiring import UNTYPED_REMEDY
from .materialize import Materialization
from .rehearing import exact_candidate_key, execution_context
from .helper_merging import merge_module_helpers
from .warning_frames import UnadjustableStacklevel
from .rebinding import rebinding_scope


def _is_checker_failure(error: BaseException) -> bool:
    return isinstance(error, CheckerUnavailableError)


DeclineReason = Union[
    Literal[
        "refused by the type checker",
        "not judged: the type checker could not run",
        "not verifiable: its file holds a name the type checker cannot type",
        "not verifiable: the type checker does not look at the code it changes",
        "not representable in its file's encoding",
        "not writable in place: its file is hard-linked",
        "the formatter changed its code or failed",
        "the configured Ruff check failed or introduced diagnostics",
        "could not be rendered",
        "unprofitable helper",
        "repeated_statement_group",
        "unadjustable_stacklevel",
        "changed nothing",
    ],
    Untypeable,
]
"""Why a proposal the analysis built was not applied: an ``Untypeable`` names what no signature can type."""


@dataclass(frozen=True)
class RunReport:
    """Why the last fixed-point run did not do more, as counts a reader can act on.

    ``declined_pairs`` counts the candidate pairs the run's last whole analysis
    declined, by ``RejectReason``; a pair that only repeated another pair's
    proposal is not counted there, since nothing was lost. ``declined_proposals``
    counts the proposals built but not applied, by ``DeclineReason``, each
    heard once however often the run reconsidered it.

    The same last whole analysis accounts for each of its ``candidate_pairs``
    exactly once: declined, a duplicate of an earlier pair's proposal
    (``duplicate_pairs``), dropped for overlapping a proposal kept in its place
    (``overlapping_proposals``), or emitted (``emitted_proposals``). At a fixed
    point nothing emitted could be applied. ``signatures_verified`` and
    ``signatures_refused`` count, over the whole run, the helper signatures the
    project's type checker accepted and refused, each rung of a proposal's
    annotation ladder one attempt.

    ``files_analysed`` and ``functions_analysed`` count what the run's first
    analysis read, and ``skipped_files`` what it could not read, and why.
    ``left_alone`` locates each declined pair of the last whole analysis and
    each proposal not applied, under the reason it is counted under; its
    paths name files as the run's results do.
    """

    declined_pairs: Mapping[str, int] = field(default_factory=dict)
    declined_proposals: Mapping[DeclineReason, int] = field(default_factory=dict)
    candidate_pairs: int = 0
    duplicate_pairs: int = 0
    overlapping_proposals: int = 0
    emitted_proposals: int = 0
    signatures_verified: int = 0
    signatures_refused: int = 0
    first_unverifiable_reason: Optional[str] = None
    """The first import/type diagnostic from a proposal still declined for unresolved names."""
    files_analysed: int = 0
    functions_analysed: int = 0
    skipped_files: Tuple[SkippedFile, ...] = ()
    left_alone: Tuple[LeftAlone, ...] = ()
    not_examined: Tuple[NotExamined, ...] = ()
    """Per file the first analysis read, the code no candidate is drawn from (``NotExamined``)."""
    resource_limit_reached: bool = False
    unlisted_pairs: int = 0
    """Declined pairs counted but outside the requested location detail."""
    module_conditions: Optional[Tuple[ModuleCondition, ...]] = None

    explained_pairs: Mapping[str, ReasonPlaces] = field(default_factory=dict)

    @property
    def left_alone_total(self) -> int:
        return self.unlisted_pairs + sum(site.occurrences for site in self.left_alone)


@dataclass(frozen=True, slots=True)
class _AnalysisReport:
    """Publish the tally and its locations together, even when a deadline interrupts the pass."""

    reasons: Mapping[str, int] = field(default_factory=dict)
    tally: PairTally = PairTally()
    emitted: int = 0
    locations: PairLocations | SavedPairLocations | None = None


@dataclass(frozen=True)
class Publication:
    """What a finished run is about to write, for a caller that may stop it first.

    ``applied`` refactorings change ``files`` (named as the run's results name
    them). ``destination`` is the output the run writes, or, when
    ``in_place``, the target it changes.
    """

    applied: int
    files: Tuple[str, ...]
    destination: Path
    in_place: bool


BeforePreview = Callable[[StagedProject], None]

BeforePublication = Callable[[Publication], None]
"""Called once a run has finished and been confirmed, just before it writes anything.

The time limit no longer runs when it is called. It may raise to stop the
run: nothing is then written, and the exception propagates to the caller of
the driver.
"""


_Reason = TypeVar("_Reason", bound=str)


def counted_reasons(counts: Mapping[_Reason, int]) -> str:
    """``reason count`` for each reason, most frequent first: ``import_cycle 1``."""
    return ", ".join(
        f"{reason} {count}"
        for reason, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    )


AppliedPairReport = Literal["all", "module_conditions", "none"]


class FixedPointDrivers(Materialization):
    """FixedPointDrivers methods of the engine; see the module docstring."""

    # Proposals the last run dropped because the checker could not run, by
    # identity, and the last reason it gave.
    _resource_limit_reached: bool = False
    applied_refactorings: int = 0
    """Accepted refactorings in the last run, counted once across all participating files."""
    preview_incomplete: bool = False
    _run_applied: Tuple["AppliedProposal", ...] = ()
    _unchecked: FrozenSet[str] = frozenset()
    _unchecked_reason: str = ""
    # Every proposal the last run built and did not apply, by identity, with
    # the latest reason; and what its last whole analysis declined.
    _declined: Dict[str, DeclineReason] = {}
    _unverifiable_details: Dict[str, str] = {}
    _last_analysis = _AnalysisReport()
    _run_census: Optional[AnalysisCensus] = None
    _collect_locations = True
    _report_if_covered: Optional[AppliedPairReport] = None
    _stage_report_path: Optional[Callable[[str], str]] = None
    _timed_preview = False
    _declined_where: Dict[str, Tuple[BlockLocation, ...]] = {}
    # The stage copies of the files an in-place run must not write, since
    # the project holds them under more than one link.
    _unwritable_in_place: FrozenSet[Path] = frozenset()

    @property
    def run_report(self) -> RunReport:
        """Why the last fixed-point run declined what it did; see ``RunReport``."""
        proposals: Dict[DeclineReason, int] = {}
        for reason in self._declined.values():
            proposals[reason] = proposals.get(reason, 0) + 1
        analysis = self._last_analysis
        tally = analysis.tally
        census = self._run_census or AnalysisCensus()
        not_applied = tuple(
            LeftAlone(self._declined_where.get(identity, ()), str(reason))
            for identity, reason in self._declined.items()
        )
        locations = analysis.locations
        if isinstance(locations, SavedPairLocations):
            locations = locations.read()
        pairs = tuple(locations.locations()) if locations else ()
        return RunReport(
            dict(analysis.reasons),
            proposals,
            candidate_pairs=tally.candidate_pairs,
            duplicate_pairs=tally.duplicate_pairs,
            overlapping_proposals=tally.distinct_proposals - analysis.emitted,
            emitted_proposals=analysis.emitted,
            signatures_verified=self._signatures_verified,
            signatures_refused=self._signatures_refused,
            first_unverifiable_reason=next(
                (
                    detail
                    for identity, detail in self._unverifiable_details.items()
                    if self._declined.get(identity)
                    == "not verifiable: its file holds a name the type checker cannot type"
                ),
                None,
            ),
            resource_limit_reached=self._resource_limit_reached
            or self.import_graph.resource_budget.exhausted,
            files_analysed=census.files,
            functions_analysed=census.functions,
            skipped_files=census.skipped,
            not_examined=census.not_examined,
            left_alone=pairs + not_applied,
            explained_pairs=locations.explained if locations else {},
            unlisted_pairs=sum(analysis.reasons.values()) - sum(site.occurrences for site in pairs),
            module_conditions=(
                tuple(locations.conditions) if locations and locations.cross_module else None
            ),
        )

    def _release_report_locations(self, *, preserve: bool) -> None:
        """Keep the previous result available off heap only if a caller can still request it."""
        locations = self._last_analysis.locations
        if isinstance(locations, PairLocations):
            self._last_analysis = dataclasses.replace(
                self._last_analysis,
                locations=SavedPairLocations(locations) if preserve and locations else None,
            )

    @contextmanager
    def _report_analysis(
        self, whole: bool = True, *, requested: Optional[AppliedPairReport] = "all"
    ) -> Iterator[None]:
        """Only a whole pass supersedes the report. A timed preview can still request its predecessor."""
        if not whole:
            # A changed-file restriction sometimes omits no comparable blocks.
            # Pairing can establish that before the first verdict is settled.
            self._report_if_covered = None if self._timed_preview else requested
            try:
                yield
            finally:
                self._report_if_covered = None
                self._collect_locations = False
            return
        self._release_report_locations(preserve=self._timed_preview)
        self._pair_left_alone = PairLocations("counts")
        self._collect_locations = True
        try:
            yield
        finally:
            if self._last_analysis.locations is not self._pair_left_alone:
                self._pair_left_alone = PairLocations("counts")
            self._collect_locations = False

    def _note_analysis(
        self, analyzed: Path, emitted: int, reporter: Optional["_ApplyProgress"] = None
    ) -> None:
        """Keep what a whole analysis of ``analyzed`` declined and emitted, for the run's report."""
        self._pair_left_alone.finish()
        self._last_analysis = _AnalysisReport(
            self._pair_rejections, self._pair_tally, emitted, self._pair_left_alone
        )
        if self._run_census is None:
            self._run_census = self._census
        if reporter is not None and self._pair_rejections:
            reporter.detail(
                f"Declined {sum(self._pair_rejections.values())} candidate pair(s): "
                f"{counted_reasons(self._pair_rejections)}"
            )

    def _decline(self, proposal: RefactoringProposal, reason: DeclineReason) -> None:
        identity = _RejectedProposals.identity(proposal)
        self._declined = {**self._declined, identity: reason}
        self._declined_where = {
            **self._declined_where,
            identity: tuple(
                BlockLocation(replacement.file_path or proposal.file_path, *replacement.line_range)
                for replacement in proposal.replacements
            ),
        }

    def _name_report_paths(self, public: Callable[[str], str]) -> None:
        """Name the files the run's report locates by the paths the user knows them by."""

        def located(blocks: Tuple[BlockLocation, ...]) -> Tuple[BlockLocation, ...]:
            return tuple(dataclasses.replace(block, path=public(block.path)) for block in blocks)

        self._declined_where = {
            identity: located(blocks) for identity, blocks in self._declined_where.items()
        }
        if self._run_census is not None:
            self._run_census = dataclasses.replace(
                self._run_census,
                skipped=tuple(
                    dataclasses.replace(skipped, path=public(skipped.path))
                    for skipped in self._run_census.skipped
                ),
                not_examined=tuple(
                    dataclasses.replace(entry, path=public(entry.path))
                    for entry in self._run_census.not_examined
                ),
            )

    def _applied(self, proposal: RefactoringProposal, written: FrozenSet[str]) -> None:
        """Note ``proposal`` applied, rewriting the files ``written``.

        A proposal declined earlier and applied since, at a rehearing, was not declined.
        """
        self._run_applied += (AppliedProposal(proposal, written),)
        identity = _RejectedProposals.identity(proposal)
        if identity in self._declined:
            self._declined = {key: why for key, why in self._declined.items() if key != identity}

    @property
    def checker_failures(self) -> int:
        """How many proposals the last fixed-point run dropped because the checker could not run.

        Such a proposal was not refused on its merits: nothing is known about
        it. A run in which that happened and nothing was applied raises
        instead of reporting a fixed point it never reached.
        """
        return len(self._unchecked)

    def _begin_counting_checker_failures(self) -> None:
        self._resource_limit_reached = False
        self.applied_refactorings = 0
        self.preview_incomplete = False
        self._run_applied = ()
        self._unchecked, self._unchecked_reason = frozenset(), ""
        self._declined = {}
        self._last_analysis = _AnalysisReport()
        self._unverifiable_details = {}
        self._run_census, self._declined_where = None, {}
        self._skips_reported = set()
        self._pair_tally = PairTally()
        self._signatures_verified = self._signatures_refused = 0

    def _refuse_a_run_the_checker_emptied(self, applied: int) -> None:
        """Raise when nothing was applied and the checker failed on some proposal.

        Reporting "no refactorings found" there would read as a verdict on the
        project, and exiting cleanly would hide a checker that timed out or
        crashed on every candidate it was given.
        """
        if applied or not self._unchecked:
            return
        raise RefactoringError(
            f"Nothing was applied, and the type checker could not run for "
            f"{len(self._unchecked)} proposal(s), which were therefore not judged: "
            f"{self._unchecked_reason}\n{UNTYPED_REMEDY}"
        )

    @staticmethod
    def _pop_next_proposal(queue: List[RefactoringProposal]) -> Optional[RefactoringProposal]:
        """Remove and return the oldest queued proposal."""

        if not queue:
            return None
        return queue.pop(0)

    @with_source_policy
    @progress_run(inherit=True)
    def refactor_to_fixed_point(
        self,
        file_path: str,
        max_iterations: int = DEFAULT_MAX_ITERATIONS,
        progress: ProgressMode = DEFAULT_PROGRESS,
        *,
        output_path: Optional[str] = None,
        before_publication: Optional[BeforePublication] = None,
        before_preview: Optional[BeforePreview] = None,
    ) -> Tuple[str, int, List[str]]:
        """Apply refactorings to one file, one at a time, until none remain.

        Each application re-analyzes the file, so every proposal is computed
        against the current text. A file that does not decode or parse is
        reported as a ``ValueError`` naming it.

        Args:
            file_path: The file to refactor. It is refactored inside a
                private copy of its whole project, and rewritten, as one
                journaled change, only once the run has succeeded; a run that
                fails or is interrupted leaves it as it was.
            max_iterations: Stop after this many applied refactorings; 0 or
                less runs to a fixed point.
            progress: How progress is shown: ``tqdm`` (tqdm bars, or inline
                bars on stderr and a warning when tqdm is not installed),
                ``auto`` (terminal-only bars without a warning), ``detail`` (a log
                of each pass), or ``none``.
            output_path: An optional new file to write the result to instead,
                when the run succeeds; the original is then only read.
            before_publication: Called with what the run is about to write,
                just before it writes it; see ``BeforePublication``.

        Returns:
            The final source, the number of refactorings applied, and their
            descriptions in application order.
        """
        self._change_log = []
        self._begin_counting_checker_failures()
        self._refuse_an_unreadable_program(Path(file_path))
        analysis_progress: ProgressMode = progress if wants_bar(progress) else "none"
        reporter = _ApplyProgress.detail_only(progress)
        if skip_nonprogram_file(Path(file_path), explicit=True):
            policy = current_source_policy()
            if policy is not None:
                self._run_census = AnalysisCensus(
                    skipped=tuple(
                        SkippedFile(str(path), reason) for path, reason in policy.skipped.items()
                    )
                )
            if (
                output_path is not None
                and Path(output_path).resolve() != Path(file_path).resolve()
                and before_preview is None
            ):
                from towel.execution_budget import finish_before_publication

                finish_before_publication()
                try:
                    with Path(file_path).open("rb"):
                        pass
                except OSError as error:
                    from towel.source_files import skip_unreadable

                    skip_unreadable(error)
                else:
                    copy_project(Path(file_path), Path(output_path))
            return "", 0, []
        current_bytes = Path(file_path).read_bytes()
        try:
            current_code = decode_source(current_bytes)
            ast.parse(current_code, filename=file_path)
        except UnicodeDecodeError as error:
            raise ValueError(f"{file_path}: it cannot be decoded: {error}") from error
        except SyntaxError as error:
            raise ValueError(f"{file_path}: line {error.lineno}: {error.msg}") from error
        in_place = output_path is None or Path(output_path).resolve() == Path(file_path).resolve()
        if not in_place:
            refuse_unusable_output(Path(file_path), Path(str(output_path)))
        elif (links := os.lstat(file_path).st_nlink) > 1:
            # Refused now: publishing would refuse it only after the whole run.
            raise ValueError(
                f"{file_path} has {links} hard links, and an in-place run replaces a file by"
                " renaming a new one over it, which would leave the other links holding the old"
                " text; write the result to a new file instead (towel dry"
                f" {file_path} OUTPUT.py), or give it a single link first"
            )
        self.begin_refactoring_run([file_path])
        destination = Path(file_path) if in_place else Path(str(output_path))
        with self._staged_output(
            Path(file_path), destination, preview=before_preview is not None
        ) as stage:
            try:
                refactored = self._refactor_file_in_place(
                    str(stage.target),
                    current_bytes,
                    current_code,
                    max_iterations,
                    analysis_progress,
                    reporter,
                )
                applied = refactored[1]
                files = (stage.public(str(stage.target)),) if applied else ()
                self._publish(
                    stage,
                    before=before_publication,
                    preview=before_preview,
                    publication=Publication(applied, files, destination, in_place),
                )
            except BudgetExpired:
                self._capture_incomplete_preview(stage, before_preview)
                refactored = (
                    read_source(stage.target),
                    len(self._run_applied),
                    [applied.proposal.description for applied in self._run_applied],
                )
            finally:
                reporter.close()
            self.applied_refactorings = refactored[1]
            return refactored

    def _refuse_an_unreadable_program(self, target: Path) -> None:
        """Refuse the run, before its first check, when the program around ``target`` cannot be read whole.

        Some checks read the whole program for what could make a change
        unsafe, and a file of it that does not parse on this interpreter may
        run on a newer one, unseen (``towel.program_files``). What the run
        excludes is still read, and a file it excludes that does not parse is
        taken for no part of the program.
        """
        refuse_unparsed_program(target, self.import_graph.excluded_names)

    def _publish(
        self,
        stage: StagedProject,
        *,
        allow_empty: bool = False,
        before: Optional[BeforePublication] = None,
        publication: Optional[Publication] = None,
        preview: Optional[BeforePreview] = None,
    ) -> None:
        """Hand a finished, confirmed run to the user: the output, or the project itself.

        Nothing the user owns has been touched before this. An in-place run's
        combined change is one journaled plan, so an interruption part way
        through it is rolled back or recoverable with ``towel recover``.
        ``before`` hears ``publication`` once the time limit has stopped, and
        may raise to write nothing.
        """
        from towel.execution_budget import finish_before_publication

        finish_before_publication()
        if preview is not None:
            preview(stage)
            return
        if before is not None and publication is not None:
            before(publication)
        if stage.in_place:
            apply_changes(staged_changes(stage))
        else:
            copy_project(stage.target, stage.output, allow_empty=allow_empty)

    def _refactor_file_in_place(
        self,
        file_path: str,
        current_bytes: bytes,
        current_code: str,
        max_iterations: int,
        analysis_progress: ProgressMode,
        reporter: "_ApplyProgress",
    ) -> Tuple[str, int, List[str]]:
        """The single-file loop over ``file_path``, which holds ``current_bytes``.

        Each pass re-analyzes the file; ``reporter`` logs what it discovered
        and declined, as the directory loop's passes do.
        """
        num_applied = 0
        descriptions = []
        rejected = _RejectedProposals()
        changed_since_hearing = False

        iteration = 0
        while True:
            check_budget()
            # Analyze for refactoring opportunities
            # Important: invalidate cached analysis for this path so we see latest edits
            with self._report_analysis():
                proposals = self.analyze_files(
                    [file_path], invalidate_paths=[file_path], progress=analysis_progress
                )
                self._note_analysis(Path(file_path), len(proposals), reporter)

            if not proposals:
                # Fixed point reached - no more refactorings found
                break

            reporter.discovered(proposals, num_applied, max_iterations)
            applied_one = False
            for proposal in proposals:
                if proposal in rejected:
                    continue
                recorded = len(self._change_log)
                rendered = self._rendered_or_none(file_path, proposal, current_bytes)
                if rendered is None:
                    rejected.add(proposal)
                    continue
                if rendered == current_code:
                    self._forget_records_since(recorded)
                    self._decline(proposal, "changed nothing")
                    reporter.detail(f"Proposal changed nothing: {proposal.description}")
                    continue
                new_code = rendered
                try:
                    with recording_application():
                        apply_changes(
                            ChangePlan.from_sources(
                                {file_path: current_bytes}, {file_path: new_code}
                            )
                        )
                        self._applied(proposal, frozenset({file_path}))
                except BaseException:
                    self._forget_records_since(recorded)
                    raise
                self._follow_the_written_change()
                applied_one = True
                break
            if not applied_one:
                if rejected and changed_since_hearing:
                    # The file has changed since these were rejected; hear them once more.
                    reporter.detail("Rehearing proposals declined earlier")
                    rejected.clear()
                    changed_since_hearing = False
                    continue
                # Every proposal failed to render or changed nothing: a fixed point.
                break
            changed_since_hearing = True
            current_code = new_code
            current_bytes = encode_like(current_bytes, new_code)
            num_applied += 1
            descriptions.append(proposal.description)

            iteration += 1
            if max_iterations > 0 and iteration >= max_iterations:
                break

        merged = self._merge_equal_module_helpers(
            [file_path], max_iterations - num_applied if max_iterations > 0 else None
        )
        if file_path in merged:
            added = merged[file_path]
            descriptions.extend(added)
            num_applied += len(added)
            current_code = decode_source(Path(file_path).read_bytes())
        if num_applied:
            self.confirm_run_with_a_cold_checker([file_path])
        self._refuse_a_run_the_checker_emptied(num_applied)
        return current_code, num_applied, descriptions

    def _merge_equal_module_helpers(
        self, paths: Sequence[str], remaining: Optional[int] = None
    ) -> Dict[str, List[str]]:
        """Finish the run with one body per equal generated module helper group."""
        _, program = rebinding_scope(
            paths,
            declared_complete=self._declared_complete_scope,
            program_root=self._output_origin[1] if self._output_origin is not None else None,
            project_roots={path: self._project_root_in_run(path) for path in paths},
            excluded=self.excluded_directories,
        )
        merged: Dict[str, List[str]] = {}
        skipped = self._unwritable_in_place | {
            Path(item.path).resolve() for item in self._census.skipped
        }
        for path in paths:
            if remaining is not None and remaining <= 0:
                break
            if Path(path).resolve() in skipped:
                continue
            original = Path(path).read_bytes()
            source = decode_source(original)
            result = merge_module_helpers(path, source, program, max_merges=remaining)
            if not result.aliases:
                continue
            output = result.source
            if self.file_finisher is not None:
                output = self.file_finisher(path, output)
                if canonical_dump(ast.parse(output)) != canonical_dump(ast.parse(result.source)):
                    raise RefactoringError("File finisher changed the merged helper AST")
            if self._active_type_oracle() is not None and self._project_errors({path: output}):
                LOG.info(
                    "Equal helpers in %s kept separate: the type checker refused the aliases", path
                )
                continue
            apply_changes(ChangePlan.from_sources({path: original}, {path: output}))
            self._follow_the_written_change()
            self.invalidate_paths([path])
            program[str(Path(path).resolve())] = output
            merged[path] = [
                f"Merge equal helper {alias} into {target}" for alias, target in result.aliases
            ]
            if remaining is not None:
                remaining -= len(result.aliases)
        return merged

    def _rendered_or_none(
        self, file_path: str, proposal: RefactoringProposal, original: bytes
    ) -> Optional[str]:
        """The file with ``proposal`` applied, or None when it is declined.

        The final interface can be declined by the usefulness policy. Actual
        rendering or compiler failures are dropped with a warning and the run
        goes on, rather than aborting after whatever was applied before them.
        So is text the file's encoding (``original``'s) cannot hold.
        """
        recorded = len(self._change_log)
        self._checker_refusals = 0
        try:
            new_code = self.apply_refactoring(file_path, proposal)
            compile(new_code, file_path, "exec")
            encode_like(original, new_code)
        except (RefactoringError, SyntaxError, ValueError) as error:
            self._forget_records_since(recorded)
            self._report_dropped(proposal, error)
            return None
        return new_code

    def _forget_records_since(self, recorded: int) -> None:
        """Drop the call-site records of a proposal that was rendered but not applied.

        Rendering records each call site it rewrites, because a name is only
        final once rendered; whether the result is written is decided after
        that. A record left behind describes a helper that is not in the output,
        and the sidecar offered it to the naming step as though it were.
        """
        del self._change_log[recorded:]

    def _report_dropped(self, proposal: RefactoringProposal, error: BaseException) -> None:
        """Say why ``proposal`` was not applied, and count it under that reason.

        A final usefulness refusal is counted without a rendering warning.
        Told apart by type, never by wording: a checker that could not run
        judged nothing; one that could run but cannot see what the proposal's
        file imports was not asked; a refusal no signature of the helper could
        answer (``UntypeableExtraction``) says the extraction itself cannot be
        typed; one that refused a rendered variant judged the proposal
        (``_checker_refusals`` counts those since the driver started it); a
        formatter that would change the code it was given, or that failed on
        it, is never written through, so its file keeps the proposal out; text
        its file's encoding cannot hold is a limit of that file; anything else
        is a rendering Towel could not produce.
        """
        if isinstance(error, RepeatedStatementGroup):
            self._decline(proposal, "repeated_statement_group")
            return
        if isinstance(error, UnadjustableStacklevel):
            self._decline(proposal, "unadjustable_stacklevel")
            if debugging(REJECTIONS):
                REJECTIONS.debug("UNADJUSTABLE STACKLEVEL: %s :: %s", proposal.description, error)
            return
        if isinstance(error, UnprofitableHelper):
            self._decline(proposal, "unprofitable helper")
            if debugging(REJECTIONS):
                REJECTIONS.debug("UNPROFITABLE HELPER: %s :: %s", proposal.description, error)
            return
        reason: DeclineReason
        if _is_checker_failure(error):
            self._unchecked = self._unchecked | {_RejectedProposals.identity(proposal)}
            self._unchecked_reason = str(error)
            reason, said = (
                "not judged: the type checker could not run",
                "the type checker could not check",
            )
        elif isinstance(error, UncheckedCodeError):
            reason, said = (
                "not verifiable: the type checker does not look at the code it changes",
                "the type checker could not verify",
            )
        elif isinstance(error, UnverifiableChangeError):
            self._unverifiable_details = {
                **self._unverifiable_details,
                _RejectedProposals.identity(proposal): str(error).splitlines()[0],
            }
            reason, said = (
                "not verifiable: its file holds a name the type checker cannot type",
                "the type checker could not verify",
            )
        elif isinstance(error, UntypeableExtraction):
            reason = error.reason
            said = (
                "no annotated helper signature types"
                if reason is Untypeable.UNANNOTATED_IN_ANNOTATED_MODULE
                else "no helper signature can type"
            )
        elif isinstance(error, LintRejected):
            reason, said = (
                "the configured Ruff check failed or introduced diagnostics",
                "the configured Ruff check refused",
            )
        elif isinstance(error, FormattingChangedCode):
            reason, said = (
                "the formatter changed its code or failed",
                "the formatter could not format faithfully",
            )
        elif isinstance(error, RefactoringError) and self._checker_refusals:
            reason, said = "refused by the type checker", "the type checker refused"
        elif isinstance(error, UnencodableText):
            reason, said = (
                "not representable in its file's encoding",
                "its file's encoding cannot hold",
            )
        else:
            reason, said = "could not be rendered", "could not be rendered"
        self._decline(proposal, reason)
        LOG.warning("Dropped a proposal %s (%s): %s", said, proposal.description, error)
        if debugging(REJECTIONS):
            REJECTIONS.debug("RENDER FAILED: %s :: %r", proposal.description, error)

    @with_source_policy
    @progress_run(inherit=True)
    def refactor_directory_to_fixed_point(
        self,
        input_dir: str,
        output_dir: str,
        max_iterations: int = DEFAULT_MAX_ITERATIONS,
        progress: ProgressMode = DEFAULT_PROGRESS,
        *,
        before_publication: Optional[BeforePublication] = None,
        before_preview: Optional[BeforePreview] = None,
        applied_pair_report: AppliedPairReport = "all",
    ) -> Tuple[Dict[str, Tuple[int, List[str]]], TerminationReason]:
        """
        Apply refactorings across a directory (recursively) until a fixed point.

        The first pass analyzes the whole project, so same-file and cross-file
        proposals both apply. After each applied proposal the files it rewrote
        are re-analyzed for localized follow-ups; when that queue drains the
        project is re-paired, considering rewritten files and proposals
        declined in the previous project context. The run stops when no
        proposal applies or the iteration bound is reached.

        By default the run report accounts for every final pair. A caller
        displaying only module conditions or no pair diagnostics after a
        change may request just that portion of the final pair report.

        Args:
            input_dir: The directory to analyze.
            output_dir: The directory to write into, or ``input_dir`` itself
                to refactor in place. Either way ``input_dir`` is refactored
                inside a private copy of its whole project, and nothing is
                written until the run has succeeded: then its refactored
                counterpart is written here all at once, or, in place, every
                file it rewrote is changed as one journaled plan. The returned
                paths name files here.
            max_iterations: Stop after this many applied refactorings; 0 or
                less runs to a fixed point.
            progress: How progress is shown: ``tqdm`` (tqdm bars, or inline
                bars on stderr and a warning when tqdm is not installed),
                ``auto`` (terminal-only bars without a warning), ``detail`` (a log
                of each pass), or ``none``.
            before_publication: Called with what the run is about to write,
                just before it writes it; see ``BeforePublication``.

        Returns:
            (results_dict, termination_reason)
            termination_reason ∈ {"fixed_point", "iteration_cap"}
        """
        self._change_log = []
        self._begin_counting_checker_failures()
        reporter = _ApplyProgress(normalize_progress(progress))

        input_path = Path(input_dir)
        output_path = Path(output_dir)
        resolved_input = input_path.resolve()
        resolved_output = output_path.resolve()
        if resolved_input != resolved_output:
            if (
                resolved_input in resolved_output.parents
                or resolved_output in resolved_input.parents
            ):
                raise ValueError("Input and output must not contain one another")
            if output_path.exists() and any(output_path.iterdir()):
                raise ValueError("Output directory must be empty")

        if not input_path.is_dir():
            raise ValueError("Input directory does not exist")
        self._refuse_an_unreadable_program(input_path)
        if resolved_input != resolved_output:
            refuse_unusable_output(input_path, output_path, allow_empty=True)
        self.begin_refactoring_run(self._find_python_files(input_dir))
        destination = input_path if resolved_input == resolved_output else output_path
        with self._staged_output(
            input_path, destination, preview=before_preview is not None
        ) as stage:
            try:
                self._analysis_paths = tuple(self._find_python_files(str(stage.target)))
                results, termination_reason = self._refactor_directory_in_place(
                    stage.target, reporter, max_iterations, applied_pair_report
                )
                public = {stage.public(path): result for path, result in results.items()}
                self._publish(
                    stage,
                    allow_empty=True,
                    before=before_publication,
                    preview=before_preview,
                    publication=Publication(
                        self.applied_refactorings,
                        tuple(sorted(public)),
                        destination,
                        stage.in_place,
                    ),
                )
            except BudgetExpired:
                self._capture_incomplete_preview(stage, before_preview)
                self.applied_refactorings = len(self._run_applied)
                public = {}
                for applied in self._run_applied:
                    for path in sorted(applied.written):
                        name = stage.public(path)
                        count, descriptions = public.get(name, (0, []))
                        public[name] = (count + 1, descriptions + [applied.proposal.description])
                termination_reason = "time_limit"
            return public, termination_reason

    def _capture_incomplete_preview(
        self, stage: StagedProject, preview: Optional[BeforePreview]
    ) -> None:
        if preview is None:
            raise BudgetExpired()
        abandon_budget()
        self.preview_incomplete = True
        preview(stage)

    def _refactor_directory_in_place(
        self,
        directory: Path,
        reporter: "_ApplyProgress",
        max_iterations: int,
        applied_pair_report: AppliedPairReport = "all",
    ) -> Tuple[Dict[str, Tuple[int, List[str]]], TerminationReason]:
        """The directory loop over ``directory``, then the cold confirmation of what it did."""

        run = _DirectoryRun(applied_pair_report=applied_pair_report)
        termination_reason: TerminationReason = "fixed_point"

        try:
            outcome = self._apply_until_fixed_point(
                directory, run, reporter, max_iterations, termination_reason
            )
        finally:
            # A display thread must not outlive the run, however it ended.
            reporter.close()
        # Only a run that finished is confirmed: one that failed is published
        # nowhere, and nothing it applied reached the user.
        paths = self._find_python_files(str(directory))
        remaining = max_iterations - run.applied if max_iterations > 0 else None
        for path, descriptions in self._merge_equal_module_helpers(paths, remaining).items():
            for description in descriptions:
                run.record(path, description)
                run.applied += 1
        if run.report_revision != run.revision:
            # Incremental passes omit pairs in untouched files. Keep their
            # speed while applying, then account for the whole final project
            # once, including any helper merges that moved source locations.
            with self._report_analysis():
                proposals = self.analyze_directory(
                    str(directory),
                    recursive=True,
                    progress=reporter.analysis_mode,
                    changed_files=None,
                )
                self._note_analysis(directory, len(proposals))
        if run.applied:
            self.confirm_run_with_a_cold_checker(paths)
        self._refuse_a_run_the_checker_emptied(run.applied)
        self.applied_refactorings = run.applied
        if max_iterations > 0 and run.applied >= max_iterations:
            return run.results, "iteration_cap"
        return outcome

    @contextmanager
    def _staged_output(
        self, origin: Path, output: Path, *, preview: bool = False
    ) -> Iterator[StagedProject]:
        """Refactor ``origin``'s counterpart in a private copy of its whole project.

        A run reads the rest of the project as it refactors: the import graph
        that the cycle and import-time-effect guards walk, the packaging that
        names modules, the configuration. A copy of the target alone has none
        of it, so a cycle through a module outside the target went unseen and
        the adopted output could not be imported. Staging the whole project
        gives every run the same view: the target's counterpart is refactored
        in the stage, with the checker reading the stage under the original's
        names, and the caller publishes it -- to ``output``, or, when
        ``output`` is ``origin``, back over the project -- only once the run
        and its cold confirmation have succeeded, so a failed run leaves
        nothing behind. An in-place run used to write each refactoring as it
        went, and a confirmation that then refused the result left it written.
        Every path the run reports names the output (or, outside the target,
        the original), not the stage, which is removed however the block ends.
        """
        inner_oracle = self._type_run_oracle
        root = find_project_root(origin)
        self._forget_run_lookups()
        with (
            staged_project(
                root, origin, output, limit=MAXIMUM_FILES, preview=preview, notice=write_note
            ) as stage,
            source_copy(stage.origin_root, stage.root),
            public_log_paths(stage.public_text),
        ):
            try:
                # Names are the program's, read from the project itself rather
                # than from its copy (``ProgramImports``). A run that may share a
                # helper across modules reads them now, before any pair is judged
                # or a worker forked; one that may not, only when a question needs
                # them: what an existing import binds, or how to spell the
                # type-only import a helper's annotation needs.
                self.import_graph.begin_run(stage.origin_root, stage.root)
                if self.cross_module_helpers:
                    self.import_graph.program_for(stage.target)
                if inner_oracle is not None:
                    # Only the target: the rest of the stage is the original, byte
                    # for byte, and restating it to the checker would make it
                    # check modules the project's configuration leaves out, whose
                    # errors the original check never saw.
                    self._type_run_oracle = relocate_oracle(
                        inner_oracle, stage.origin_target, stage.target
                    )
                self._output_origin = (stage.origin_root, stage.root)
                self._analysis_paths = (str(stage.target),)
                # Only the sources the run may rewrite matter: a hard-linked data
                # file, or a module under an excluded directory, it never writes.
                analyzed = (
                    {Path(path).resolve() for path in self._find_python_files(str(stage.target))}
                    if stage.hard_linked and stage.target.is_dir()
                    else set()
                )
                unwritable = {
                    original: links
                    for original, links in stage.hard_linked.items()
                    if stage.staged_copy(original).resolve() in analyzed
                }
                self._unwritable_in_place = frozenset(
                    stage.staged_copy(original).resolve() for original in unwritable
                )
                for original, links in sorted(unwritable.items()):
                    LOG.warning(
                        "%s has %d hard links, and an in-place run replaces a file by renaming a new"
                        " one over it, which would leave the other links holding the old text; no"
                        " refactoring will change it. Run out of place to refactor it, or give it a"
                        " single link first.",
                        original,
                        links,
                    )
                self._collect_locations = False
                self._stage_report_path = stage.public
                self._timed_preview = preview and has_time_limit()
                yield stage
                self._change_log = [
                    dataclasses.replace(change, path=stage.public(change.path))
                    for change in self._change_log
                ]
                self._name_report_paths(stage.public)
            except (OSError, ValueError, RefactoringError) as error:
                _name_public_paths(error, stage.public_text)
                raise
            finally:
                # The stage is about to go; nothing may keep checking against it.
                self._collect_locations = True
                self._stage_report_path = None
                self._timed_preview = False
                self._type_run_oracle = inner_oracle
                self._output_origin = None
                self._unwritable_in_place = frozenset()
                self._forget_run_lookups()
                self._resource_limit_reached = self.import_graph.resource_budget.exhausted
                self.import_graph.begin_run()

    def _apply_until_fixed_point(
        self,
        output_path: Path,
        run: "_DirectoryRun",
        reporter: "_ApplyProgress",
        max_iterations: int,
        termination_reason: TerminationReason,
    ) -> Tuple[Dict[str, Tuple[int, List[str]]], TerminationReason]:
        """Apply queued proposals, re-pairing the project, until none applies."""
        proposal_queue: List[RefactoringProposal] = []
        global_passes = 0
        iterations = 0
        # Main loop -------------------------------------------------------
        while True:
            check_budget()
            if not proposal_queue:
                found = self._global_pass(output_path, run, global_passes, reporter)
                global_passes += 1
                if found is None and run.owes_a_rehearing():
                    # Nothing more applies, but proposals were declined along
                    # the way and the project has changed since. They are heard
                    # once more, against it as it now stands, before the run
                    # calls itself finished. A rehearing needs an application
                    # since the last one, so the run cannot circle on proposals
                    # the project keeps refusing.
                    run.begin_rehearing(execution_context(self))
                    reporter.detail("Rehearing proposals declined earlier")
                    found = self._global_pass(
                        output_path, run, global_passes, reporter, rehearing=True
                    )
                    global_passes += 1
                if found is None:
                    reporter.finish_at_fixed_point()
                    break
                proposal_queue = found
                reporter.discovered(proposal_queue, run.applied, max_iterations)

            if not proposal_queue:
                break

            proposal = self._pop_next_proposal(proposal_queue)
            if proposal is None:
                break
            if proposal in run.rejected:
                if debugging(REJECTIONS):
                    REJECTIONS.debug("ALREADY REJECTED THIS PASS: %s", proposal.description)
                continue
            last_desc = proposal.description
            reporter.applying(run.applied, len(proposal_queue), iterations + 1, last_desc)

            # Apply proposal. A proposal computed before an earlier application
            # changed one of its files is stale: drop it and re-analyze those
            # files so a fresh proposal can take its place.
            try:
                refreshed = self._apply_and_refresh(proposal, proposal_queue, run, reporter)
                if refreshed is None:
                    # Nothing was written, so nothing was applied: counting it
                    # would earn a rehearing the project has not changed for.
                    continue
                proposal_queue = refreshed
            except (RefactoringError, SyntaxError, UnencodableText, FormattingChangedCode) as error:
                # A formatter that would change the code it was given is
                # never written through; that declines this proposal, not the
                # run, as the single-file loop has always treated it.
                run.deferred_paths.update(
                    os.path.abspath(path)
                    for path in {
                        proposal.file_path,
                        *(rep.file_path or proposal.file_path for rep in proposal.replacements),
                    }
                )
                run.rejected.add(
                    proposal,
                    revision=(run.revision if isinstance(error, TypeRejectedExtraction) else None),
                    context=(
                        execution_context(self)
                        if isinstance(error, TypeRejectedExtraction)
                        else None
                    ),
                )
                self._report_dropped(proposal, error)
                continue
            except StaleSource as conflict:
                stale_paths = sorted({path for path, _ in proposal.source_digests})
                reporter.detail(
                    f"Dropped stale proposal ({conflict}); re-analyzing {len(stale_paths)} file(s)"
                )
                if debugging(REJECTIONS):
                    REJECTIONS.debug(
                        "STALE: %s :: paths=%s :: replacements=%s",
                        proposal.description,
                        stale_paths,
                        [rep.file_path or proposal.file_path for rep in proposal.replacements],
                    )
                self.invalidate_paths(stale_paths)
                run.changed(stale_paths)
                proposal_queue = [
                    p
                    for p in proposal_queue
                    if not ({path for path, _ in p.source_digests} & set(stale_paths))
                ]
                refreshed = self.analyze_files(
                    stale_paths, invalidate_paths=stale_paths, progress=reporter.analysis_mode
                )
                if refreshed:
                    proposal_queue = filter_overlapping_proposals(refreshed) + proposal_queue
                continue

            iterations += 1
            run.applied += 1
            reporter.applied(run.applied, len(proposal_queue), iterations, last_desc)

            if max_iterations > 0 and iterations >= max_iterations:
                termination_reason = "iteration_cap"
                reporter.finish_at_cap()
                break

        return run.results, termination_reason

    def _global_pass(
        self,
        output_path: Path,
        run: "_DirectoryRun",
        passes_so_far: int,
        reporter: "_ApplyProgress",
        rehearing: bool = False,
    ) -> Optional[List[RefactoringProposal]]:
        """Analyze the whole directory and queue its non-overlapping proposals; None at the fixed point.

        After the first pass, re-pair rewritten files and proposals deferred
        by rendering or checking. A changed project can make a deferred
        proposal valid, but an unchanged project cannot justify another pass.
        A proposal the project declined is heard again only at a rehearing,
        which is what the run does instead of stopping; until then every
        analysis finds it and is not allowed to retry it.
        """
        if run.global_revision == run.revision and not rehearing:
            return None
        reporter.announce_analysis(output_path, self._find_python_files)
        restrict = (
            frozenset(run.changed_since_global | run.deferred_paths)
            if self.incremental_global_passes and passes_so_far > 0 and not rehearing
            else None
        )
        budget = self.import_graph.resource_budget
        remaining = (budget.remaining, budget.layout_remaining)
        # A reason shared by a pair and a declined proposal affects even the
        # CLI's default count of places left alone after an application.
        requested: Optional[AppliedPairReport] = "all"
        if run.applied and set(self._declined.values()).isdisjoint(RejectReason):
            requested = run.applied_pair_report
        if any(debugging(logger) for logger in (REJECTIONS, VALIDATION, OVERLAP, TYPES)):
            requested = None
        with self._report_analysis(restrict is None, requested=requested):
            proposals = self.analyze_directory(
                str(output_path),
                recursive=True,
                progress=reporter.analysis_mode,
                changed_files=restrict,
            )
            if restrict is None or self._collect_locations:
                self._note_analysis(
                    output_path, len(proposals), reporter if restrict is None else None
                )
                # A second pass could exhaust the relaxed guard's remaining
                # allowance. Keep it when the discovery pass spent that budget.
                if restrict is None or (
                    not proposals and remaining == (budget.remaining, budget.layout_remaining)
                ):
                    run.report_revision = run.revision
        run.global_revision = run.revision
        run.changed_since_global.clear()
        if not proposals:
            return None
        return filter_overlapping_proposals(proposals)

    def _apply_and_refresh(
        self,
        proposal: RefactoringProposal,
        queue: List[RefactoringProposal],
        run: "_DirectoryRun",
        reporter: "_ApplyProgress",
    ) -> Optional[List[RefactoringProposal]]:
        """Apply ``proposal``, invalidate what it touched, and refresh ``queue``.

        None when the proposal rendered the bytes the files already held, so
        nothing was written and nothing was applied.

        Queued proposals that were computed against a rewritten file are
        dropped; the rewritten files are re-analyzed at once and any follow-up
        that touches them goes to the front of the queue.
        """
        before = {
            path: Path(path).read_bytes()
            for path in {
                proposal.file_path,
                *(rep.file_path or proposal.file_path for rep in proposal.replacements),
            }
        }
        if any(Path(path).resolve() in self._unwritable_in_place for path in before):
            # Declined before it is rendered: the run could not publish it,
            # and one such file used to fail the whole in-place run there.
            self._decline(proposal, "not writable in place: its file is hard-linked")
            run.rejected.add(proposal)
            reporter.detail(f"Proposal writes a hard-linked file: {proposal.description}")
            return None
        recorded = len(self._change_log)
        self._checker_refusals = 0
        try:
            modified_files = self.apply_refactoring_multi_file(proposal)
            plan = ChangePlan.from_sources(before, modified_files)
            # A plan is empty when every file renders the bytes it already
            # holds. Counting that as applied would advance the run's revision
            # without changing the project, so the next analysis would find the
            # proposal again, render the same bytes, and the run would never
            # end. It is remembered as declined instead: the same input renders
            # the same output, so hearing it again before the project changes
            # is pointless.
            if not plan.changes:
                self._forget_records_since(recorded)
                self._decline(proposal, "changed nothing")
                run.rejected.add(proposal)
                reporter.detail(f"Proposal changed nothing: {proposal.description}")
                return None
            written = frozenset(
                path for path in modified_files if Path(path).resolve() in plan.written
            )
            with recording_application():
                apply_changes(plan)
                self._applied(proposal, written)
        except BaseException:
            self._forget_records_since(recorded)
            raise
        self._follow_the_written_change()
        # Every file the proposal rendered is re-analysed, not only those
        # whose bytes moved: a file rendered identically is still one the
        # proposal reached, and the localized pass that follows must look at
        # all of them. Only a file it rewrote counts as changed in the report
        # (a reused function's own file is rendered and left as it was).
        changed_paths = list(modified_files.keys())
        for fpath in modified_files:
            if fpath in written:
                run.credit(fpath, proposal.description)
        run.changed(changed_paths)
        self.invalidate_paths(changed_paths)
        changed_set = set(map(str, changed_paths))
        queue = [p for p in queue if not ({path for path, _ in p.source_digests} & changed_set)]
        localized = self.analyze_files(
            list(changed_paths),
            invalidate_paths=list(changed_paths),
            progress=reporter.analysis_mode,
        )
        if localized:
            localized = [
                p
                for p in filter_overlapping_proposals(localized)
                if any((rep.file_path or p.file_path) in changed_set for rep in p.replacements)
            ]
        if localized:
            queue = localized + queue
            reporter.detail(f"Localized +{len(localized)} follow-up(s)")
            reporter.inline(run.applied, len(queue), "localized", f"+{len(localized)} follow-ups")
        return queue


def _name_public_paths(error: BaseException, rewrite: Callable[[str], str]) -> None:
    """Point a failure's message at the paths the user knows; the stage it names is gone.

    An ``OSError`` names paths in its ``filename`` attributes, or, raised
    with a message alone as ``RecoveryRequired`` is, in that message.
    """
    if isinstance(error, OSError):
        for attribute in ("filename", "filename2"):
            value = getattr(error, attribute)
            if isinstance(value, str):
                setattr(error, attribute, rewrite(value))
    if len(error.args) == 1 and isinstance(error.args[0], str):
        error.args = (rewrite(error.args[0]),)


class _RejectedProposals:
    """Proposals rejected since the project was last analyzed as a whole.

    Re-analyzing a rewritten file finds again every proposal in it that was
    rejected before, and a rejection costs a project check per annotation
    variant: on a capped Sphinx run 204 of 287 checks retried four proposals,
    and no proposal was ever accepted after being rejected. A changed project
    gets another whole analysis and hears old refusals again. A completed
    checker refusal of the current revision survives only for its exact
    candidate and unchanged built-in checker/configuration context; unknown,
    tool, formatter and source-proof failures are heard again.

    A proposal is known by what it extracts and where it puts it, not by line
    numbers, which every earlier application shifts.
    """

    def __init__(self) -> None:
        self._identities: Set[str] = set()
        self._definitive: Dict[str, Tuple[int, str, str]] = {}
        self._retained_exact: Dict[str, str] = {}

    @staticmethod
    def identity(proposal: RefactoringProposal) -> str:
        return repr(
            (
                proposal.file_path,
                proposal.insert_into_class,
                proposal.insert_into_function,
                (None if proposal.reused_function is None else proposal.reused_function.name),
                canonical_dump(proposal.extracted_function),
                sorted(
                    repr(
                        (
                            rep.file_path or proposal.file_path,
                            rep.class_name,
                            canonical_dump(rep.node),
                        )
                    )
                    for rep in proposal.replacements
                ),
            )
        )

    def add(
        self,
        proposal: RefactoringProposal,
        *,
        revision: Optional[int] = None,
        context: Optional[str] = None,
    ) -> None:
        identity = self.identity(proposal)
        self._identities.add(identity)
        self._retained_exact.pop(identity, None)
        self._definitive.pop(identity, None)
        if revision is not None and context is not None:
            key = exact_candidate_key(proposal)
            if key is not None:
                self._definitive[identity] = (revision, context, key)

    def retain_current(self, revision: int, context: Optional[str]) -> None:
        """Keep only completed exact refusals of this unchanged context."""
        self._definitive = {
            identity: refusal
            for identity, refusal in self._definitive.items()
            if refusal[:2] == (revision, context)
        }
        self._identities = set(self._definitive)
        self._retained_exact = {
            identity: refusal[2] for identity, refusal in self._definitive.items()
        }

    def __contains__(self, proposal: RefactoringProposal) -> bool:
        identity = self.identity(proposal)
        if identity not in self._identities:
            return False
        retained = self._retained_exact.get(identity)
        return retained is None or exact_candidate_key(proposal) == retained

    def __bool__(self) -> bool:
        return bool(self._identities)

    def clear(self) -> None:
        self._identities.clear()
        self._definitive.clear()
        self._retained_exact.clear()


class AppliedProposal(NamedTuple):
    """A proposal the run applied, and the files whose bytes it changed."""

    proposal: RefactoringProposal
    written: FrozenSet[str]


@dataclass
class _DirectoryRun:
    """What one directory run has done so far."""

    applied_pair_report: AppliedPairReport = "all"
    # Per file: how many proposals rewrote it, and their descriptions.
    results: Dict[str, Tuple[int, List[str]]] = field(default_factory=dict)
    # Files changed since the last global pass, by Towel or an external edit.
    changed_since_global: Set[str] = field(default_factory=set)
    # Rendering/checking can depend on other files, so retry these after any
    # project change even when their own source has not changed.
    deferred_paths: Set[str] = field(default_factory=set)
    rejected: "_RejectedProposals" = field(default_factory=lambda: _RejectedProposals())
    # How many refactorings had been applied when the declined proposals were
    # last heard again. Starting at zero is what makes a rehearing worth having:
    # nothing applied means nothing has changed for a declined proposal to be
    # reconsidered against.
    reheard_after: int = 0
    revision: int = 0
    global_revision: Optional[int] = None
    # Only unrestricted analyses cover all the report's candidate pairs.
    report_revision: Optional[int] = None
    applied: int = 0

    def owes_a_rehearing(self) -> bool:
        """Whether anything was declined that the project has changed under since."""
        return bool(self.rejected) and self.applied != self.reheard_after

    def begin_rehearing(self, context: Optional[str] = None) -> None:
        self.reheard_after = self.applied
        self.rejected.retain_current(self.revision, context)

    def credit(self, path: str, description: str) -> None:
        """Count one applied proposal toward a file it rewrote, for the run's report."""
        count, descriptions = self.results.get(path, (0, []))
        self.results[path] = (count + 1, descriptions + [description])

    def record(self, path: str, description: str) -> None:
        self.credit(path, description)
        self.changed([path])

    def changed(self, paths: Sequence[str]) -> None:
        """Record source changes from an application or stale-source recovery."""
        if paths:
            self.changed_since_global.update(map(os.path.abspath, paths))
            self.revision += 1


ProgressPhase = Literal["discovered", "localized", "apply", "applied"]


class _ApplyProgress:
    """Translate driver events into detail logs and the shared progress renderer."""

    _LISTING_CAP = 25

    def __init__(self, mode: ProgressMode, factory: Optional[ProgressBarFactory] = None) -> None:
        self._mode = mode
        self._started = time.monotonic()
        self._limit: Optional[int] = None
        self._renderer = ProgressRenderer(
            mode, total=None, desc="apply", unit="it", factory=factory
        )

    @classmethod
    def detail_only(cls, mode: ProgressMode) -> "_ApplyProgress":
        """The single-file driver writes detail; its analysis phases own their bars."""
        return cls("detail" if normalize_progress(mode) == "detail" else "none")

    @property
    def analysis_mode(self) -> ProgressMode:
        return self._mode if wants_bar(self._mode) else "none"

    def detail(self, message: str) -> None:
        if self._mode == "detail":
            LOG.info("[towel] %s", message)

    def inline(self, applied: int, queued: int, phase: ProgressPhase, desc: str) -> None:
        elapsed = max(time.monotonic() - self._started, 0.001)
        self._renderer.heartbeat(
            applied,
            self._limit,
            details={
                "applied": applied,
                "queued": queued,
                "rate": f"{applied / elapsed:.2f}/s",
                "on": f"{phase}: {desc}",
            },
        )

    def announce_analysis(
        self, output_path: Path, discover: Callable[[str], Sequence[str]]
    ) -> None:
        """Say how many files the coming global pass will analyze."""
        if self._mode != "detail":
            return
        try:
            file_count = len(discover(str(output_path)))
        except OSError:
            # Only the directory walk for a progress message; a real I/O
            # problem will resurface in the analysis that follows.
            return
        self.detail(f"Analyzing {file_count} file(s)...")

    def discovered(
        self, queue: Sequence[RefactoringProposal], applied: int, max_iterations: int
    ) -> None:
        """A global pass queued ``queue``; list them in detail mode and open the bar."""
        self._limit = max_iterations if max_iterations > 0 else None
        self.detail(f"Discovered {len(queue)} proposal(s)")
        if self._mode == "detail":
            for position, proposal in enumerate(queue[: self._LISTING_CAP], 1):
                short = textwrap.shorten(proposal.description, width=100, placeholder="...")
                LOG.info("    %2d. %s", position, short)
            if len(queue) > self._LISTING_CAP:
                LOG.info("    ... %d more", len(queue) - self._LISTING_CAP)
        if queue:
            self.inline(applied, len(queue), "discovered", "proposals queued")

    def applying(self, applied: int, queued: int, iteration: int, desc: str) -> None:
        self.inline(applied, queued, "apply", f"#{iteration}: {desc}")

    def applied(self, applied: int, queued: int, iteration: int, desc: str) -> None:
        self._renderer.update()
        self.inline(applied, queued, "applied", f"#{iteration}: {desc}")

    def close(self) -> None:
        self._renderer.close()

    def finish_at_fixed_point(self) -> None:
        self.close()

    def finish_at_cap(self) -> None:
        self.close()
