"""Effective-time planner consumer for one whole-work programme.

``produce_finland_actual_enacted_fixed_date_plan`` receives the programme
receipt. It keeps ``whole_work_programme`` and ``base_origin`` at
``NOT_COMPUTED``. With the checked history account, that planner result
carries one programme/history projection. That projection is not a
``LegalStateValue`` and not negative occupancy. A proved exclusion is an
excluded history input that produces zero versions. It does not establish
that a provision is legally absent. An unresolved required effect stays
unresolved. Committed-version text is not copied into the programme sections.

Point-in-time selection reads that history account. It does not interpret
source, execute an operation, infer lineage, or repair topology.

An optional source-owned closure is copied onto that consumption. A retained
calendar date is not commencement, an effective state, or a legal-state value.
A missing closure is not a proved vacancy and does not withhold history.
A closure that is not closed may carry an admitted date, represented
conditions, retained grouping classifications, named residuals, and
furniture classifications the account already keeps. A represented
condition carries no calendar date. A grouping fact is not a date. A
furniture fact is not a date, and signing is issuance rather than
commencement. A residual is not a calendar date, a commencement, an
effective state, or a proved vacancy. A sentence-3 supersession
observation already on the receipt is copied onto that closure
projection. It is not a date, commencement, or effective state, and a
missing observation is not a proved vacancy.
"""

from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from typing import TYPE_CHECKING, ClassVar

if TYPE_CHECKING:
    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        SpanSupersessionRecord,
    )

from lawvm.core.timeline_results import (
    ExactInfluenceScope,
    KnownEffectiveInstant,
    TimelineBenignNoWriteInput,
    TimelineCheckedTransitionHistoryInputAccount,
    TimelineCheckedTransitionSourceAccountRoots,
    TimelineCommittedVersionInput,
    TimelineHistoryInputTerminal,
    TimelineInvalidOrUnreadableInput,
    TimelineProvedExclusionInput,
    TimelineRequiredEffectUnresolvedInput,
    UnknownEffectiveInstant,
)
from lawvm.finland.actual_enacted_fixed_date_plan import (
    ContradictedFixedDateFact,
    ExcludedApplicability,
    ExcludedHistoryDomain,
    FinlandActualEnactedFixedDateInputCrosswalkRow,
    FinlandActualEnactedFixedDateOccurrenceRelation,
    FinlandActualEnactedFixedDatePlanMember,
    FinlandActualEnactedFixedDatePlanResult,
    FinlandPlanComputationStatus,
    FinlandPlanInputOwnerKind,
    IncludedFixedDateOccurrence,
    InvalidBoundaryInput,
    Produced,
    UnavailableFixedDateFact,
)
from lawvm.finland.enactment_genesis.body_fragment_composition import (
    FragmentTemporalClaimKind,
    SourceOwnedFurnitureFact,
    SourceOwnedGroupingFact,
    SourceOwnedNamedResidual,
    SourceOwnedProgrammeClosure,
    SourceOwnedTemporalFact,
)
from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
    OriginalSectionContribution,
    WholeWorkOriginalConsumption,
    WholeWorkOriginalConsumptionStatus,
)
from lawvm.substrate.roots import leaf_hash

_PROJECTION_DOMAIN = "fi.effective_time_programme.history_projection.v1"
_MEMBER_STAGE_OWNERS = frozenset(
    {
        FinlandPlanInputOwnerKind.POSITIVE_OCCURRENCE,
        FinlandPlanInputOwnerKind.NON_POSITIVE_MEMBER,
        FinlandPlanInputOwnerKind.UNREADABLE_NON_POSITIVE_MEMBER_SLOT,
    }
)
_EXCLUDED_TERMINALS = (ExcludedHistoryDomain, ExcludedApplicability)
_CLOSURE_NEGATIVE_TERMINALS = (
    UnavailableFixedDateFact,
    ContradictedFixedDateFact,
    InvalidBoundaryInput,
)


class EffectiveTimeProgrammeStatus(StrEnum):
    CONSUMED = "consumed"
    WITHHELD = "withheld"


class EffectiveTimeProgrammeWithholdReason(StrEnum):
    PROGRAMME_WITHHELD = "programme_withheld"
    PLAN_NOT_PRODUCED = "plan_not_produced"
    WORK_MISMATCH = "work_mismatch"
    HISTORY_WORK_MISMATCH = "history_work_mismatch"
    MISSING_HISTORY = "missing_history"
    UNORDERED_HISTORY_FACT = "unordered_history_fact"


class OwnedHistorySelectionStatus(StrEnum):
    EXCLUDED_HISTORY_INPUT = "excluded_history_input"
    TRANSITION_UNRESOLVED = "transition_unresolved"
    TRANSITION_SUCCESSOR = "transition_successor"
    NOT_YET = "not_yet"


@dataclass(frozen=True, slots=True)
class ProgrammeSectionProjection:
    """Original programme section. Not the text of a committed successor.

    ``contribution`` is the checked inline, list, or table. ``content_text``
    is the reading witness of that contribution, or the plain section text.
    """

    section_eid: str
    section_occurrence_id: str
    placement_parent_occurrence_id: str | None
    content_text: str
    contribution: OriginalSectionContribution | None
    content_root: str


@dataclass(frozen=True, slots=True)
class TransitionOwnedUnresolved:
    """Required effect the checked transition left unresolved."""

    occurrence_id: str
    source_member_order: int
    affected_work_id: str
    checked_transition_outcome_root: str
    terminal_root: str
    reason_codes: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ExcludedHistoryInputProjection:
    """Proved exclusion copied from history. Zero versions, not a legal vacancy."""

    occurrence_id: str
    source_member_order: int
    affected_work_id: str
    exclusion_relation_root: str
    terminal_root: str

    claims_negative_occupancy: ClassVar[bool] = False


@dataclass(frozen=True, slots=True)
class ProgrammeHistoryProjection:
    """Programme text joined to checked history facts.

    This is not a ``LegalStateValue``. It has no legal as-of instant and no
    occupancy closure. ``NOT_COMPUTED`` on the programme and base origin stays
    in force. Section text is the original programme text.
    """

    work_id: str
    plan_value_root: str
    whole_work_programme: FinlandPlanComputationStatus
    base_origin: FinlandPlanComputationStatus
    sections: tuple[ProgrammeSectionProjection, ...]
    excluded_inputs: tuple[ExcludedHistoryInputProjection, ...]
    unresolved: tuple[TransitionOwnedUnresolved, ...]
    projection_root: str

    authorizes_mutation: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False
    interprets_source: ClassVar[bool] = False
    claims_legal_state: ClassVar[bool] = False
    claims_negative_occupancy: ClassVar[bool] = False


@dataclass(frozen=True, slots=True)
class SourceOwnedClosureProjection:
    """Copied retained dates, conditions, grouping, residuals, and furniture.

    A retained calendar date is not commencement, an effective state, or a
    legal-state value. ``None`` on the consumption is a missing closure, not
    a proved vacancy. A closure that is not closed may still carry an
    admitted date, represented conditions, grouping facts, named residuals,
    and furniture facts. A represented condition has no calendar date. A
    grouping fact is not a date. A furniture fact is not a date, and signing
    is issuance rather than commencement. A residual is not a calendar date,
    a commencement, an effective state, or a proved vacancy. No date is not
    a proved vacancy. ``sentence3_supersession_observation`` is a copy of
    the receipt's record, or none. None is missing, not a proved vacancy.
    The observation is not a date, commencement, or effective state, and
    it does not remove a residual.
    """

    closed: bool
    fixed_dates: tuple[SourceOwnedTemporalFact, ...]
    represented_conditions: tuple[SourceOwnedTemporalFact, ...]
    grouping_facts: tuple[SourceOwnedGroupingFact, ...]
    named_residuals: tuple[SourceOwnedNamedResidual, ...]
    furniture_facts: tuple[SourceOwnedFurnitureFact, ...]
    sentence3_supersession_observation: object | None = None

    claims_effective_state: ClassVar[bool] = False
    claims_commencement: ClassVar[bool] = False
    claims_legal_state: ClassVar[bool] = False
    proved_vacancy: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if self.sentence3_supersession_observation is not None:
            copied = _copy_sentence3_supersession_observation(
                self.sentence3_supersession_observation
            )
            if copied != self.sentence3_supersession_observation:
                raise ValueError("sentence-3 supersession observation is incomplete")
        if self.closed:
            if not self.fixed_dates or any(
                type(fact) is not SourceOwnedTemporalFact
                or type(fact.calendar_date) is not str
                or not fact.calendar_date
                for fact in self.fixed_dates
            ):
                raise ValueError("closed source-owned closure dropped its retained date")
            if any(
                type(fact) is not SourceOwnedTemporalFact or fact.calendar_date is not None
                for fact in self.represented_conditions
            ):
                raise ValueError("represented condition contributes a date")
            if any(type(fact) is not SourceOwnedGroupingFact for fact in self.grouping_facts):
                raise ValueError("source-owned grouping fact has the wrong species")
            if any(type(row) is not SourceOwnedNamedResidual for row in self.named_residuals):
                raise ValueError("source-owned named residual has the wrong species")
            if any(type(row) is not SourceOwnedFurnitureFact for row in self.furniture_facts):
                raise ValueError("source-owned furniture fact has the wrong species")
            return
        if any(
            type(fact) is not SourceOwnedTemporalFact or fact.calendar_date is not None
            for fact in self.represented_conditions
        ):
            raise ValueError("represented condition contributes a date")
        if any(type(fact) is not SourceOwnedGroupingFact for fact in self.grouping_facts):
            raise ValueError("source-owned grouping fact has the wrong species")
        if any(type(row) is not SourceOwnedNamedResidual for row in self.named_residuals):
            raise ValueError("source-owned named residual has the wrong species")
        if any(type(row) is not SourceOwnedFurnitureFact for row in self.furniture_facts):
            raise ValueError("source-owned furniture fact has the wrong species")
        for fact in self.fixed_dates:
            if (
                type(fact) is not SourceOwnedTemporalFact
                or type(fact.calendar_date) is not str
                or not fact.calendar_date
            ):
                raise ValueError("source-owned closure dropped its retained date")


def _exact_retained_date(value: object) -> str:
    if type(value) is not str or len(value) != 10:
        raise ValueError("closed source-owned closure dropped its retained date")
    try:
        parsed = date.fromisoformat(value)
    except ValueError as error:
        raise ValueError("closed source-owned closure dropped its retained date") from error
    if parsed.isoformat() != value:
        raise ValueError("closed source-owned closure dropped its retained date")
    return value


def _copy_fixed_date(fact: object) -> SourceOwnedTemporalFact:
    if type(fact) is not SourceOwnedTemporalFact:
        raise TypeError("source-owned temporal fact has the wrong species")
    if fact.claim_kind not in (
        FragmentTemporalClaimKind.SOURCE_FIXED_DATE_RETAINED,
        FragmentTemporalClaimKind.SOURCE_FIXED_DATE_EXPIRY,
    ):
        raise ValueError("retained date fact has the wrong kind")
    if fact.retained_classification is not None or type(fact.evidence_root) is not str:
        raise ValueError("closed source-owned closure dropped its retained date")
    return SourceOwnedTemporalFact(
        claim_kind=fact.claim_kind,
        evidence_root=fact.evidence_root,
        section_eid=fact.section_eid,
        retained_classification=None,
        calendar_date=_exact_retained_date(fact.calendar_date),
    )


def _copy_grouping_fact(fact: object) -> SourceOwnedGroupingFact:
    if type(fact) is not SourceOwnedGroupingFact:
        raise TypeError("source-owned grouping fact has the wrong species")
    if (
        type(fact.retained_classification) is not str
        or not fact.retained_classification
        or type(fact.evidence_root) is not str
        or not fact.evidence_root
    ):
        raise ValueError("source-owned grouping fact is incomplete")
    if fact.claims_effective_state is not False or fact.claims_commencement is not False:
        raise ValueError("source-owned grouping fact is not a date")
    return SourceOwnedGroupingFact(
        evidence_root=fact.evidence_root,
        section_eid=fact.section_eid,
        retained_classification=fact.retained_classification,
    )


def _copy_named_residual(row: object) -> SourceOwnedNamedResidual:
    if type(row) is not SourceOwnedNamedResidual:
        raise TypeError("source-owned named residual has the wrong species")
    if (
        type(row.residual_id) is not str
        or not row.residual_id
        or type(row.residual_root) is not str
        or not row.residual_root
    ):
        raise ValueError("source-owned named residual is incomplete")
    if row.locus_section_eid is not None and type(row.locus_section_eid) is not str:
        raise ValueError("source-owned named residual is incomplete")
    if (
        row.claims_effective_state is not False
        or row.claims_commencement is not False
        or row.proved_vacancy is not False
    ):
        raise ValueError("source-owned named residual is not a date")
    return SourceOwnedNamedResidual(
        residual_id=row.residual_id,
        locus_section_eid=row.locus_section_eid,
        residual_root=row.residual_root,
    )


def _copy_furniture_fact(row: object) -> SourceOwnedFurnitureFact:
    if type(row) is not SourceOwnedFurnitureFact:
        raise TypeError("source-owned furniture fact has the wrong species")
    if (
        type(row.retained_classification) is not str
        or not row.retained_classification
        or type(row.evidence_root) is not str
        or not row.evidence_root
    ):
        raise ValueError("source-owned furniture fact is incomplete")
    if row.section_eid is not None and type(row.section_eid) is not str:
        raise ValueError("source-owned furniture fact is incomplete")
    if row.claims_effective_state is not False or row.claims_commencement is not False:
        raise ValueError("source-owned furniture fact is not a date")
    return SourceOwnedFurnitureFact(
        evidence_root=row.evidence_root,
        section_eid=row.section_eid,
        retained_classification=row.retained_classification,
    )


def _copy_represented_condition(fact: object) -> SourceOwnedTemporalFact:
    if type(fact) is not SourceOwnedTemporalFact:
        raise TypeError("source-owned temporal fact has the wrong species")
    if fact.claim_kind is not FragmentTemporalClaimKind.REPRESENTED_UNRESOLVED:
        raise ValueError("represented condition has the wrong kind")
    if fact.calendar_date is not None:
        raise ValueError("represented condition contributes a date")
    if (
        type(fact.retained_classification) is not str
        or not fact.retained_classification
        or type(fact.evidence_root) is not str
        or not fact.evidence_root
    ):
        raise ValueError("represented condition fact is incomplete")
    return SourceOwnedTemporalFact(
        claim_kind=fact.claim_kind,
        evidence_root=fact.evidence_root,
        section_eid=fact.section_eid,
        retained_classification=fact.retained_classification,
        calendar_date=None,
    )


def _copy_sentence3_supersession_observation(record: object) -> object:
    """Copy one sentence-3 supersession observation. Not a date."""

    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        SpanSupersessionRecord,
    )

    if type(record) is not SpanSupersessionRecord:
        raise TypeError("sentence-3 supersession observation has the wrong species")
    if (
        type(record.superseded_residual_id) is not str
        or not record.superseded_residual_id
        or type(record.relation_id) is not str
        or not record.relation_id
        or type(record.atom_id) is not str
        or not record.atom_id
        or type(record.start) is not int
        or type(record.end) is not int
        or record.start < 0
        or record.end <= record.start
        or type(record.grammar_id) is not str
        or not record.grammar_id
        or type(record.terminal_id) is not str
        or not record.terminal_id
        or type(record.retained_classification) is not str
        or not record.retained_classification
    ):
        raise ValueError("sentence-3 supersession observation is incomplete")
    return SpanSupersessionRecord(
        superseded_residual_id=record.superseded_residual_id,
        relation_id=record.relation_id,
        atom_id=record.atom_id,
        start=record.start,
        end=record.end,
        grammar_id=record.grammar_id,
        terminal_id=record.terminal_id,
        retained_classification=record.retained_classification,
    )


def _project_source_owned_closure(
    closure: object | None,
    sentence3_supersession_observation: object | None = None,
) -> SourceOwnedClosureProjection | None:
    """Copy one source-owned closure. None stays missing, not vacant.

    A closure marked as an effective state, or a closure whose admitted date
    was dropped, fails closed. A closure that is not closed copies an admitted
    date, any represented condition that carries no calendar date, any
    retained grouping fact, any named residual, and any furniture fact the
    closure already carries. It does not become a vacancy or an effective
    state. No admitted date copies no date. A represented condition that
    carries a date fails. A grouping fact is not copied as a date. A
    furniture fact is not copied as a date or as commencement. A residual
    is not copied as a date, a commencement, an effective state, or a
    proved vacancy. A sentence-3 observation is copied with that projection.
    None stays missing, not a proved vacancy, and does not remove a residual.
    """

    if closure is None:
        return None
    observation = (
        None
        if sentence3_supersession_observation is None
        else _copy_sentence3_supersession_observation(sentence3_supersession_observation)
    )
    if type(closure) is not SourceOwnedProgrammeClosure:
        raise TypeError("planner source-owned closure has the wrong species")
    if closure.claims_effective_state is not False:
        raise ValueError("source-owned closure does not claim an effective state")
    if closure.checked_finland_base_origin is not None:
        raise ValueError("source-owned closure does not mint a checked origin")
    if closure.value_query_withheld is not True:
        raise ValueError("source-owned value query stays withheld")
    if closure.closed is not True:
        if closure.closed is not False:
            raise ValueError("source-owned closure is not an exact closed flag")
        if type(closure.fixed_dates) is not tuple:
            raise TypeError("source-owned fixed dates have the wrong species")
        if type(closure.represented_conditions) is not tuple:
            raise TypeError("source-owned represented conditions have the wrong species")
        if type(closure.grouping_facts) is not tuple:
            raise TypeError("source-owned grouping facts have the wrong species")
        if type(closure.named_residuals) is not tuple:
            raise TypeError("source-owned named residuals have the wrong species")
        if type(closure.furniture_facts) is not tuple:
            raise TypeError("source-owned furniture facts have the wrong species")
        return SourceOwnedClosureProjection(
            closed=False,
            fixed_dates=tuple(_copy_fixed_date(fact) for fact in closure.fixed_dates),
            represented_conditions=tuple(
                _copy_represented_condition(fact) for fact in closure.represented_conditions
            ),
            grouping_facts=tuple(_copy_grouping_fact(fact) for fact in closure.grouping_facts),
            named_residuals=tuple(_copy_named_residual(row) for row in closure.named_residuals),
            furniture_facts=tuple(_copy_furniture_fact(row) for row in closure.furniture_facts),
            sentence3_supersession_observation=observation,
        )
    if type(closure.fixed_dates) is not tuple or not closure.fixed_dates:
        raise ValueError("closed source-owned closure dropped its retained date")
    if type(closure.represented_conditions) is not tuple:
        raise TypeError("source-owned represented conditions have the wrong species")
    if type(closure.grouping_facts) is not tuple:
        raise TypeError("source-owned grouping facts have the wrong species")
    if type(closure.named_residuals) is not tuple:
        raise TypeError("source-owned named residuals have the wrong species")
    if type(closure.furniture_facts) is not tuple:
        raise TypeError("source-owned furniture facts have the wrong species")
    return SourceOwnedClosureProjection(
        closed=True,
        fixed_dates=tuple(_copy_fixed_date(fact) for fact in closure.fixed_dates),
        represented_conditions=tuple(
            _copy_represented_condition(fact) for fact in closure.represented_conditions
        ),
        grouping_facts=tuple(_copy_grouping_fact(fact) for fact in closure.grouping_facts),
        named_residuals=tuple(_copy_named_residual(row) for row in closure.named_residuals),
        furniture_facts=tuple(_copy_furniture_fact(row) for row in closure.furniture_facts),
        sentence3_supersession_observation=observation,
    )


@dataclass(frozen=True, slots=True)
class EffectiveTimeProgrammeConsumption:
    """Planner receipt. One history projection, or a withhold with none."""

    programme_status: EffectiveTimeProgrammeStatus
    programme: WholeWorkOriginalConsumption
    plan_result: FinlandActualEnactedFixedDatePlanResult
    history_account: TimelineCheckedTransitionHistoryInputAccount | None
    history_projection: ProgrammeHistoryProjection | None
    withhold_reason: EffectiveTimeProgrammeWithholdReason | None
    source_owned_closure_projection: SourceOwnedClosureProjection | None = None

    authorizes_mutation: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False
    interprets_source: ClassVar[bool] = False
    claims_legal_state: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if (
            self.source_owned_closure_projection is not None
            and type(self.source_owned_closure_projection) is not SourceOwnedClosureProjection
        ):
            raise TypeError("source-owned closure projection has the wrong species")
        if self.programme_status is EffectiveTimeProgrammeStatus.CONSUMED:
            if self.history_projection is None or self.withhold_reason is not None:
                raise ValueError("a consumed programme plan has one history projection")
            if self.history_projection.whole_work_programme is not (
                FinlandPlanComputationStatus.NOT_COMPUTED
            ):
                raise ValueError("whole_work_programme stays NOT_COMPUTED")
        elif self.history_projection is not None or self.withhold_reason is None:
            raise ValueError("a withheld programme plan has no history projection")


@dataclass(frozen=True, slots=True)
class OwnedHistoryPointInTime:
    """One history fact the selector already found on the consumed account."""

    as_of: str
    occurrence_id: str
    projection_root: str
    checked_transition_outcome_root: str | None
    exclusion_relation_root: str | None
    terminal_root: str
    reason_codes: tuple[str, ...]
    selection_status: OwnedHistorySelectionStatus

    authorizes_mutation: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False
    interprets_source: ClassVar[bool] = False
    claims_legal_state: ClassVar[bool] = False
    claims_negative_occupancy: ClassVar[bool] = False


def _require_date(value: str) -> str:
    if type(value) is not str or len(value) != 10:
        raise ValueError("as_of must be an exact ISO date")
    parsed = date.fromisoformat(value)
    if parsed.isoformat() != value:
        raise ValueError("as_of must be an exact ISO date")
    return value


def _occurrence_id(terminal: object) -> str:
    compiled = getattr(terminal, "compiled_occurrence_root", None)
    if type(compiled) is str and compiled:
        return compiled
    unit = getattr(terminal, "input_unit_ref", None)
    if type(unit) is str and unit:
        return unit
    raise ValueError("history terminal has no occurrence identity")


def _ordered_rows[RowT: (ExcludedHistoryInputProjection, TransitionOwnedUnresolved)](
    rows: list[RowT],
) -> tuple[RowT, ...] | EffectiveTimeProgrammeWithholdReason:
    orders = [row.source_member_order for row in rows]
    if len(orders) != len(set(orders)):
        return EffectiveTimeProgrammeWithholdReason.UNORDERED_HISTORY_FACT
    rows.sort(key=lambda row: row.source_member_order)
    return tuple(rows)


def _history_facts(
    history_account: TimelineCheckedTransitionHistoryInputAccount,
    *,
    work_id: str,
) -> tuple[
    tuple[ExcludedHistoryInputProjection, ...],
    tuple[TransitionOwnedUnresolved, ...],
] | EffectiveTimeProgrammeWithholdReason:
    """Copy proved exclusions as excluded inputs. An unresolved effect stays unresolved."""

    excluded_inputs: list[ExcludedHistoryInputProjection] = []
    unresolved: list[TransitionOwnedUnresolved] = []
    for terminal in history_account.member_terminals:
        affected = getattr(terminal, "affected_work_id", None)
        if affected != work_id:
            return EffectiveTimeProgrammeWithholdReason.HISTORY_WORK_MISMATCH
        if type(terminal) is TimelineProvedExclusionInput:
            excluded_inputs.append(
                ExcludedHistoryInputProjection(
                    occurrence_id=_occurrence_id(terminal),
                    source_member_order=terminal.source_member_order,
                    affected_work_id=terminal.affected_work_id,
                    exclusion_relation_root=terminal.exclusion_relation_root,
                    terminal_root=terminal.terminal_root,
                )
            )
            continue
        if type(terminal) is not TimelineRequiredEffectUnresolvedInput:
            continue
        if terminal.source_member_order is None:
            return EffectiveTimeProgrammeWithholdReason.UNORDERED_HISTORY_FACT
        outcome = terminal.checked_transition_outcome_root
        if type(outcome) is not str or not outcome:
            return EffectiveTimeProgrammeWithholdReason.UNORDERED_HISTORY_FACT
        unresolved.append(
            TransitionOwnedUnresolved(
                occurrence_id=_occurrence_id(terminal),
                source_member_order=terminal.source_member_order,
                affected_work_id=terminal.affected_work_id,
                checked_transition_outcome_root=outcome,
                terminal_root=terminal.terminal_root,
                reason_codes=terminal.reason_codes,
            )
        )
    ordered_excluded = _ordered_rows(excluded_inputs)
    if isinstance(ordered_excluded, EffectiveTimeProgrammeWithholdReason):
        return ordered_excluded
    ordered_unresolved = _ordered_rows(unresolved)
    if isinstance(ordered_unresolved, EffectiveTimeProgrammeWithholdReason):
        return ordered_unresolved
    return ordered_excluded, ordered_unresolved


def _same_identity(
    terminal: TimelineCommittedVersionInput
    | TimelineBenignNoWriteInput
    | TimelineProvedExclusionInput
    | TimelineRequiredEffectUnresolvedInput,
    row: FinlandActualEnactedFixedDateInputCrosswalkRow,
    *,
    work_id: str,
) -> bool:
    return (
        terminal.input_unit_ref == row.input_ref
        and terminal.affected_work_id == work_id
        and terminal.source_member_order == row.source_member_order
    )


def _known_legal_instant(terminal: TimelineHistoryInputTerminal) -> str | None:
    """Instant already stored on this terminal. No instant is not a date."""

    if type(terminal) is TimelineCommittedVersionInput or type(terminal) is (
        TimelineBenignNoWriteInput
    ):
        return terminal.transition_instant
    if type(terminal) is TimelineRequiredEffectUnresolvedInput and type(
        terminal.activation
    ) is KnownEffectiveInstant:
        return terminal.activation.value
    return None


def _plan_effective_date(plan_result: Produced) -> str | None:
    waves = plan_result.plan.waves
    if not waves:
        return None
    return waves[0].effective_dates[0]


def _member_date_and_subject_join(
    terminal: TimelineHistoryInputTerminal,
    member: FinlandActualEnactedFixedDatePlanMember,
) -> bool:
    if type(terminal) is TimelineCommittedVersionInput or type(terminal) is (
        TimelineBenignNoWriteInput
    ):
        affecting = terminal.affecting_work_id
    elif type(terminal) is TimelineRequiredEffectUnresolvedInput:
        affecting = terminal.affecting_work_id
    else:
        return False
    return (
        affecting == member.affecting_work_id
        and _known_legal_instant(terminal) == member.effective_date
    )


def _exact_scope_joins_member(
    terminal: TimelineRequiredEffectUnresolvedInput,
    member: FinlandActualEnactedFixedDatePlanMember,
) -> bool:
    scope = terminal.scope
    if type(scope) is not ExactInfluenceScope:
        return False
    return scope.write_region == tuple(member.write_region.address.path)


def _exact_target_joins_member(
    terminal: TimelineCommittedVersionInput | TimelineBenignNoWriteInput,
    member: FinlandActualEnactedFixedDatePlanMember,
) -> bool:
    """The terminal target is this member's write region, not a substituted path."""

    return terminal.resolved_target_path == tuple(member.write_region.address.path)


def _terminal_joins_row(
    row: FinlandActualEnactedFixedDateInputCrosswalkRow,
    terminal: TimelineHistoryInputTerminal,
    *,
    relation: FinlandActualEnactedFixedDateOccurrenceRelation | None,
    member: FinlandActualEnactedFixedDatePlanMember | None,
    plan_value_root: str,
    work_id: str,
) -> bool:
    """One required crosswalk row owns exactly one history terminal."""

    if row.owner_kind is FinlandPlanInputOwnerKind.POSITIVE_OCCURRENCE:
        if relation is None or (
            member is None and type(relation.terminal) is IncludedFixedDateOccurrence
        ):
            return False
        # The invalid-or-unreadable arm's constructor admits no instance.
        if isinstance(terminal, TimelineInvalidOrUnreadableInput):
            raise AssertionError("invariant violated: not isinstance(terminal, TimelineInvalidOrUnreadableInput)")
        if not _same_identity(terminal, row, work_id=work_id):
            return False
        if terminal.input_owner_ref != row.owner_ref:
            return False
        terminal_kind = type(relation.terminal)
        if terminal_kind is IncludedFixedDateOccurrence:
            if member is None or getattr(terminal, "compiled_occurrence_root", None) != (
                member.occurrence_id
            ):
                return False
            if terminal.source_member_order != member.source_member_order:
                return False
            if not _member_date_and_subject_join(terminal, member):
                return False
            if type(terminal) is TimelineCommittedVersionInput or type(terminal) is (
                TimelineBenignNoWriteInput
            ):
                return (
                    terminal.plan_value_root == plan_value_root
                    and terminal.plan_member_ref == member.member_ref
                    and _exact_target_joins_member(terminal, member)
                )
            return (
                type(terminal) is TimelineRequiredEffectUnresolvedInput
                and terminal.plan_member_ref == member.member_ref
                and _exact_scope_joins_member(terminal, member)
            )
        if terminal_kind in _EXCLUDED_TERMINALS:
            return (
                type(terminal) is TimelineProvedExclusionInput
                and terminal.compiled_occurrence_root == row.input_ref
                and terminal.exclusion_relation_root == relation.relation_root
            )
        if terminal_kind in _CLOSURE_NEGATIVE_TERMINALS:
            return (
                type(terminal) is TimelineRequiredEffectUnresolvedInput
                and terminal.compiled_occurrence_root == row.input_ref
                and terminal.upstream_unresolved_root == relation.relation_root
                and terminal.plan_member_ref is None
            )
        return False
    if row.owner_kind is FinlandPlanInputOwnerKind.NON_POSITIVE_MEMBER:
        return (
            type(terminal) is TimelineRequiredEffectUnresolvedInput
            and _same_identity(terminal, row, work_id=work_id)
            and terminal.input_owner_ref == row.owner_ref
            and terminal.compiled_occurrence_root is None
            and terminal.plan_member_ref is None
        )
    if row.owner_kind is FinlandPlanInputOwnerKind.UNREADABLE_NON_POSITIVE_MEMBER_SLOT:
        return (
            type(terminal) is TimelineRequiredEffectUnresolvedInput
            and _same_identity(terminal, row, work_id=work_id)
            and terminal.input_owner_ref is None
            and terminal.compiled_occurrence_root is None
            and terminal.plan_member_ref is None
        )
    return False


def _history_attachment(
    plan_result: Produced,
    history_account: TimelineCheckedTransitionHistoryInputAccount,
    *,
    work_id: str,
) -> EffectiveTimeProgrammeWithholdReason | None:
    """Refuse history that is not this plan, this account, and every required row.

    Executable members are not the work anchor. An all-excluded plan has none.
    The checked history account still carries the affected work, and its source
    roots name the produced plan and account. Exclusion is not legal vacancy.
    """

    if history_account.affected_work_id != work_id:
        return EffectiveTimeProgrammeWithholdReason.HISTORY_WORK_MISMATCH
    roots = history_account.source_account_roots
    if (
        type(roots) is not TimelineCheckedTransitionSourceAccountRoots
        or roots.checked_plan_account_root != plan_result.account.account_root
        or roots.plan_value_root != plan_result.plan.plan_value_root
        or roots.checked_closure_root != plan_result.account.closed_input_root
    ):
        return EffectiveTimeProgrammeWithholdReason.MISSING_HISTORY
    plan_members = plan_result.plan.members
    if plan_members and {
        member.affecting_work_id for member in plan_members
    } != {history_account.affecting_work_id}:
        return EffectiveTimeProgrammeWithholdReason.MISSING_HISTORY
    plan_date = _plan_effective_date(plan_result)
    if plan_date is not None:
        for terminal in history_account.member_terminals:
            instant = _known_legal_instant(terminal)
            if instant is not None and instant != plan_date:
                return EffectiveTimeProgrammeWithholdReason.MISSING_HISTORY
    relations = {
        (relation.terminal.occurrence_id, relation.terminal.replace_action_root): relation
        for relation in plan_result.account.relations
    }
    members = {
        (member.occurrence_id, member.replace_action_root): member
        for member in plan_result.plan.members
    }
    rows = tuple(
        row
        for row in plan_result.account.input_crosswalk
        if row.owner_kind in _MEMBER_STAGE_OWNERS
    )
    unused = set(range(len(history_account.member_terminals)))
    if len(unused) != len(rows):
        return EffectiveTimeProgrammeWithholdReason.MISSING_HISTORY
    for row in rows:
        relation = None
        member = None
        if row.owner_kind is FinlandPlanInputOwnerKind.POSITIVE_OCCURRENCE:
            if row.owner_ref is None:
                return EffectiveTimeProgrammeWithholdReason.MISSING_HISTORY
            relation = relations.get((row.input_ref, row.owner_ref))
            member = members.get((row.input_ref, row.owner_ref))
            if relation is None:
                return EffectiveTimeProgrammeWithholdReason.MISSING_HISTORY
        matched = None
        for index in unused:
            if _terminal_joins_row(
                row,
                history_account.member_terminals[index],
                relation=relation,
                member=member,
                plan_value_root=plan_result.plan.plan_value_root,
                work_id=work_id,
            ):
                matched = index
                break
        if matched is None:
            return EffectiveTimeProgrammeWithholdReason.MISSING_HISTORY
        unused.remove(matched)
    return None


def assemble_effective_time_programme_consumption(
    *,
    programme: WholeWorkOriginalConsumption,
    plan_result: FinlandActualEnactedFixedDatePlanResult,
    history_account: TimelineCheckedTransitionHistoryInputAccount | None,
    source_owned_closure: SourceOwnedProgrammeClosure | None = None,
    sentence3_supersession_observation: "SpanSupersessionRecord | None" = None,
) -> EffectiveTimeProgrammeConsumption | None:
    """Attach one programme to a plan the fixed-date planner already produced.

    An all-excluded plan has no executable member. Its work anchor is the
    checked history account, not that empty member set. The account must name
    this plan, this account, and every required member-stage row. Exclusion
    stays an excluded history input, not legal vacancy. Returns None when the
    programme is consumed and the checked history account is not available
    yet. That is not a missing-history withhold. A missing source-owned
    closure is not a proved vacancy and does not change that history result.
    """

    if type(programme) is not WholeWorkOriginalConsumption:
        raise TypeError("planner requires the whole-work programme receipt")
    if (
        history_account is not None
        and type(history_account) is not TimelineCheckedTransitionHistoryInputAccount
    ):
        raise TypeError("planner history account has the wrong species")
    closure_projection = _project_source_owned_closure(
        source_owned_closure,
        sentence3_supersession_observation,
    )

    def consumption(
        *,
        programme_status: EffectiveTimeProgrammeStatus,
        history_projection: ProgrammeHistoryProjection | None,
        withhold_reason: EffectiveTimeProgrammeWithholdReason | None,
    ) -> EffectiveTimeProgrammeConsumption:
        return EffectiveTimeProgrammeConsumption(
            programme_status=programme_status,
            programme=programme,
            plan_result=plan_result,
            history_account=history_account,
            history_projection=history_projection,
            withhold_reason=withhold_reason,
            source_owned_closure_projection=closure_projection,
        )

    if programme.consumption_status is not WholeWorkOriginalConsumptionStatus.CONSUMED:
        return consumption(
            programme_status=EffectiveTimeProgrammeStatus.WITHHELD,
            history_projection=None,
            withhold_reason=EffectiveTimeProgrammeWithholdReason.PROGRAMME_WITHHELD,
        )
    if type(plan_result) is not Produced:
        return consumption(
            programme_status=EffectiveTimeProgrammeStatus.WITHHELD,
            history_projection=None,
            withhold_reason=EffectiveTimeProgrammeWithholdReason.PLAN_NOT_PRODUCED,
        )
    if plan_result.account.whole_work_programme is not (
        FinlandPlanComputationStatus.NOT_COMPUTED
    ):
        raise ValueError("planner account changed whole_work_programme")
    # Work identity is not the executable-member set. An all-excluded plan has
    # no members; the checked history account keeps the affected-work anchor.
    member_works = {member.affected_work_id for member in plan_result.plan.members}
    if member_works and member_works != {programme.work_id}:
        return consumption(
            programme_status=EffectiveTimeProgrammeStatus.WITHHELD,
            history_projection=None,
            withhold_reason=EffectiveTimeProgrammeWithholdReason.WORK_MISMATCH,
        )
    if history_account is None:
        return None
    attachment = _history_attachment(
        plan_result,
        history_account,
        work_id=programme.work_id,
    )
    if attachment is not None:
        return consumption(
            programme_status=EffectiveTimeProgrammeStatus.WITHHELD,
            history_projection=None,
            withhold_reason=attachment,
        )
    facts = _history_facts(history_account, work_id=programme.work_id)
    if isinstance(facts, EffectiveTimeProgrammeWithholdReason):
        return consumption(
            programme_status=EffectiveTimeProgrammeStatus.WITHHELD,
            history_projection=None,
            withhold_reason=facts,
        )
    excluded_inputs, unresolved = facts
    sections = tuple(
        ProgrammeSectionProjection(
            section_eid=section.section_eid,
            section_occurrence_id=section.section_occurrence_id,
            placement_parent_occurrence_id=section.placement_parent_occurrence_id,
            content_text=section.content_text,
            contribution=section.contribution,
            content_root=section.content_root,
        )
        for section in programme.sections
    )
    projection_root = leaf_hash(
        _PROJECTION_DOMAIN,
        {
            "work_id": programme.work_id,
            "plan_value_root": plan_result.plan.plan_value_root,
            "sections": [
                [section.section_occurrence_id, section.content_root]
                for section in sections
            ],
            "excluded_inputs": [
                [
                    excluded.source_member_order,
                    excluded.occurrence_id,
                    excluded.exclusion_relation_root,
                ]
                for excluded in excluded_inputs
            ],
            "unresolved": [
                [
                    row.source_member_order,
                    row.occurrence_id,
                    row.checked_transition_outcome_root,
                ]
                for row in unresolved
            ],
        },
    )
    history_projection = ProgrammeHistoryProjection(
        work_id=programme.work_id,
        plan_value_root=plan_result.plan.plan_value_root,
        whole_work_programme=plan_result.account.whole_work_programme,
        base_origin=plan_result.account.base_origin,
        sections=sections,
        excluded_inputs=excluded_inputs,
        unresolved=unresolved,
        projection_root=projection_root,
    )
    return consumption(
        programme_status=EffectiveTimeProgrammeStatus.CONSUMED,
        history_projection=history_projection,
        withhold_reason=None,
    )


def select_owned_history_point_in_time(
    consumption: EffectiveTimeProgrammeConsumption,
    *,
    as_of: str,
    occurrence_id: str,
) -> OwnedHistoryPointInTime:
    """Return the history fact this occurrence already owns.

    The selector reads the consumed history account and the programme projection.
    An excluded history input is not a legal vacancy.
    """

    if type(consumption) is not EffectiveTimeProgrammeConsumption:
        raise TypeError("selector requires the planner consumption")
    _require_date(as_of)
    projection = consumption.history_projection
    history = consumption.history_account
    if (
        consumption.programme_status is not EffectiveTimeProgrammeStatus.CONSUMED
        or projection is None
        or history is None
    ):
        raise ValueError("selector requires the consumed history projection")
    matches: list[
        TimelineRequiredEffectUnresolvedInput
        | TimelineCommittedVersionInput
        | TimelineBenignNoWriteInput
        | TimelineProvedExclusionInput
    ] = []
    for terminal in history.member_terminals:
        if not (
            type(terminal) is TimelineRequiredEffectUnresolvedInput
            or type(terminal) is TimelineCommittedVersionInput
            or type(terminal) is TimelineBenignNoWriteInput
            or type(terminal) is TimelineProvedExclusionInput
        ):
            continue
        if _occurrence_id(terminal) != occurrence_id:
            continue
        if terminal.source_member_order is None:
            raise ValueError("owned history fact lacks source_member_order")
        matches.append(terminal)
    if not matches:
        raise ValueError("occurrence is not an owned history fact")
    orders = [terminal.source_member_order for terminal in matches]
    if len(orders) != len(set(orders)):
        raise ValueError("same-order history facts are ambiguous")
    chosen = max(matches, key=lambda terminal: terminal.source_member_order or 0)
    if type(chosen) is TimelineProvedExclusionInput:
        return OwnedHistoryPointInTime(
            as_of=as_of,
            occurrence_id=occurrence_id,
            projection_root=projection.projection_root,
            checked_transition_outcome_root=None,
            exclusion_relation_root=chosen.exclusion_relation_root,
            terminal_root=chosen.terminal_root,
            reason_codes=(),
            selection_status=OwnedHistorySelectionStatus.EXCLUDED_HISTORY_INPUT,
        )
    outcome = chosen.checked_transition_outcome_root
    if type(outcome) is not str or not outcome:
        raise ValueError("owned history fact lacks a checked transition outcome")
    if type(chosen) is TimelineCommittedVersionInput or type(chosen) is TimelineBenignNoWriteInput:
        # These terminals carry a transition instant, not an unresolved activation.
        instant = chosen.transition_instant
        if type(instant) is not str:
            raise TypeError("history transition instant must be text")
        status = (
            OwnedHistorySelectionStatus.NOT_YET
            if as_of < instant
            else OwnedHistorySelectionStatus.TRANSITION_SUCCESSOR
        )
        reason_codes: tuple[str, ...] = ()
    elif type(chosen) is TimelineRequiredEffectUnresolvedInput:
        if type(chosen.activation) is KnownEffectiveInstant and as_of < chosen.activation.value:
            status = OwnedHistorySelectionStatus.NOT_YET
        else:
            status = OwnedHistorySelectionStatus.TRANSITION_UNRESOLVED
        if type(chosen.activation) is not KnownEffectiveInstant and type(
            chosen.activation
        ) is not UnknownEffectiveInstant:
            raise TypeError("history activation is outside the closed instant union")
        reason_codes = chosen.reason_codes
    else:
        raise TypeError("owned history fact is outside the closed terminal union")
    return OwnedHistoryPointInTime(
        as_of=as_of,
        occurrence_id=occurrence_id,
        projection_root=projection.projection_root,
        checked_transition_outcome_root=outcome,
        exclusion_relation_root=None,
        terminal_root=chosen.terminal_root,
        reason_codes=reason_codes,
        selection_status=status,
    )
