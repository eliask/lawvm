"""Effective-time planner consumer for one whole-work programme.

The consumer calls the existing fixed-date planner. It keeps
``whole_work_programme`` and ``base_origin`` at ``NOT_COMPUTED``. It copies
the programme's section content into one checked legal state and records
migrated-family absence from the checked-transition history account.

Point-in-time selection reads that history account. It does not interpret
source, execute an operation, infer lineage, or repair topology.
"""

from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from typing import ClassVar

from lawvm.core.timeline_results import (
    KnownEffectiveInstant,
    TimelineBenignNoWriteInput,
    TimelineCheckedTransitionHistoryInputAccount,
    TimelineCommittedVersionInput,
    TimelineRequiredEffectUnresolvedInput,
    UnknownEffectiveInstant,
)
from lawvm.finland.actual_enacted_fixed_date_plan import (
    FinlandActualEnactedFixedDateClosedInput,
    FinlandActualEnactedFixedDatePlanResult,
    FinlandPlanComputationStatus,
    Produced,
    produce_finland_actual_enacted_fixed_date_plan,
)
from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
    WholeWorkOriginalConsumption,
    WholeWorkOriginalConsumptionStatus,
)
from lawvm.substrate.roots import leaf_hash

_STATE_DOMAIN = "fi.effective_time_programme.legal_state.v1"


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
    TRANSITION_ABSENCE = "transition_absence"
    TRANSITION_SUCCESSOR = "transition_successor"
    NOT_YET = "not_yet"


@dataclass(frozen=True, slots=True)
class CheckedLegalSection:
    """Programme section text kept on the one legal state."""

    section_eid: str
    section_occurrence_id: str
    placement_parent_occurrence_id: str | None
    content_text: str
    content_root: str


@dataclass(frozen=True, slots=True)
class TransitionOwnedAbsence:
    """Successor absence whose owner is the checked transition terminal."""

    occurrence_id: str
    source_member_order: int
    affected_work_id: str
    checked_transition_outcome_root: str
    terminal_root: str
    reason_codes: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class CheckedLegalState:
    """The one legal state for this programme and plan."""

    work_id: str
    plan_value_root: str
    whole_work_programme: FinlandPlanComputationStatus
    base_origin: FinlandPlanComputationStatus
    sections: tuple[CheckedLegalSection, ...]
    absences: tuple[TransitionOwnedAbsence, ...]
    state_root: str

    authorizes_mutation: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False
    interprets_source: ClassVar[bool] = False


@dataclass(frozen=True, slots=True)
class EffectiveTimeProgrammeConsumption:
    """Planner receipt. One legal state, or a withhold with no state."""

    status: EffectiveTimeProgrammeStatus
    programme: WholeWorkOriginalConsumption
    plan_result: FinlandActualEnactedFixedDatePlanResult
    history_account: TimelineCheckedTransitionHistoryInputAccount | None
    legal_state: CheckedLegalState | None
    withhold_reason: EffectiveTimeProgrammeWithholdReason | None

    authorizes_mutation: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False
    interprets_source: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if self.status is EffectiveTimeProgrammeStatus.CONSUMED:
            if self.legal_state is None or self.withhold_reason is not None:
                raise ValueError("a consumed programme plan has one legal state")
            if self.legal_state.whole_work_programme is not (
                FinlandPlanComputationStatus.NOT_COMPUTED
            ):
                raise ValueError("whole_work_programme stays NOT_COMPUTED")
        elif self.legal_state is not None or self.withhold_reason is None:
            raise ValueError("a withheld programme plan has no legal state")


@dataclass(frozen=True, slots=True)
class OwnedHistoryPointInTime:
    """One history fact the selector already found on the consumed account."""

    as_of: str
    occurrence_id: str
    state_root: str
    checked_transition_outcome_root: str
    terminal_root: str
    reason_codes: tuple[str, ...]
    status: OwnedHistorySelectionStatus

    authorizes_mutation: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False
    interprets_source: ClassVar[bool] = False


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


def _absences_from_history(
    history_account: TimelineCheckedTransitionHistoryInputAccount,
    *,
    work_id: str,
) -> tuple[TransitionOwnedAbsence, ...] | EffectiveTimeProgrammeWithholdReason:
    rows: list[TransitionOwnedAbsence] = []
    for terminal in history_account.member_terminals:
        affected = getattr(terminal, "affected_work_id", None)
        if affected != work_id:
            return EffectiveTimeProgrammeWithholdReason.HISTORY_WORK_MISMATCH
        if type(terminal) is not TimelineRequiredEffectUnresolvedInput:
            continue
        if terminal.source_member_order is None:
            return EffectiveTimeProgrammeWithholdReason.UNORDERED_HISTORY_FACT
        outcome = terminal.checked_transition_outcome_root
        if type(outcome) is not str or not outcome:
            return EffectiveTimeProgrammeWithholdReason.UNORDERED_HISTORY_FACT
        rows.append(
            TransitionOwnedAbsence(
                occurrence_id=_occurrence_id(terminal),
                source_member_order=terminal.source_member_order,
                affected_work_id=affected,
                checked_transition_outcome_root=outcome,
                terminal_root=terminal.terminal_root,
                reason_codes=terminal.reason_codes,
            )
        )
    orders = [row.source_member_order for row in rows]
    if len(orders) != len(set(orders)):
        return EffectiveTimeProgrammeWithholdReason.UNORDERED_HISTORY_FACT
    rows.sort(key=lambda row: row.source_member_order)
    return tuple(rows)


def consume_programme_in_effective_time_plan(
    *,
    programme: WholeWorkOriginalConsumption,
    closed_input: FinlandActualEnactedFixedDateClosedInput,
    history_account: TimelineCheckedTransitionHistoryInputAccount | None = None,
) -> EffectiveTimeProgrammeConsumption:
    """Run the fixed-date planner and receive one programme into its result.

    ``NOT_COMPUTED`` on the closed input is conserved. An incomplete programme
    stays withheld and does not become an empty legal state.
    """

    if type(programme) is not WholeWorkOriginalConsumption:
        raise TypeError("planner requires the whole-work programme receipt")
    if type(closed_input) is not FinlandActualEnactedFixedDateClosedInput:
        raise TypeError("planner requires the exact closed fixed-date input")
    if closed_input.whole_work_programme is not FinlandPlanComputationStatus.NOT_COMPUTED:
        raise ValueError("closed input whole_work_programme must stay NOT_COMPUTED")
    if closed_input.base_origin is not FinlandPlanComputationStatus.NOT_COMPUTED:
        raise ValueError("closed input base_origin must stay NOT_COMPUTED")
    plan_result = produce_finland_actual_enacted_fixed_date_plan(closed_input)
    if programme.status is not WholeWorkOriginalConsumptionStatus.CONSUMED:
        return EffectiveTimeProgrammeConsumption(
            status=EffectiveTimeProgrammeStatus.WITHHELD,
            programme=programme,
            plan_result=plan_result,
            history_account=history_account,
            legal_state=None,
            withhold_reason=EffectiveTimeProgrammeWithholdReason.PROGRAMME_WITHHELD,
        )
    if type(plan_result) is not Produced:
        return EffectiveTimeProgrammeConsumption(
            status=EffectiveTimeProgrammeStatus.WITHHELD,
            programme=programme,
            plan_result=plan_result,
            history_account=history_account,
            legal_state=None,
            withhold_reason=EffectiveTimeProgrammeWithholdReason.PLAN_NOT_PRODUCED,
        )
    if plan_result.account.whole_work_programme is not (
        FinlandPlanComputationStatus.NOT_COMPUTED
    ):
        raise ValueError("planner account changed whole_work_programme")
    affected_ids = {member.affected_work_id for member in plan_result.plan.members}
    if affected_ids != {programme.work_id}:
        return EffectiveTimeProgrammeConsumption(
            status=EffectiveTimeProgrammeStatus.WITHHELD,
            programme=programme,
            plan_result=plan_result,
            history_account=history_account,
            legal_state=None,
            withhold_reason=EffectiveTimeProgrammeWithholdReason.WORK_MISMATCH,
        )
    if type(history_account) is not TimelineCheckedTransitionHistoryInputAccount:
        return EffectiveTimeProgrammeConsumption(
            status=EffectiveTimeProgrammeStatus.WITHHELD,
            programme=programme,
            plan_result=plan_result,
            history_account=None,
            legal_state=None,
            withhold_reason=EffectiveTimeProgrammeWithholdReason.MISSING_HISTORY,
        )
    absences = _absences_from_history(history_account, work_id=programme.work_id)
    if type(absences) is not tuple:
        return EffectiveTimeProgrammeConsumption(
            status=EffectiveTimeProgrammeStatus.WITHHELD,
            programme=programme,
            plan_result=plan_result,
            history_account=history_account,
            legal_state=None,
            withhold_reason=absences,
        )
    sections = tuple(
        CheckedLegalSection(
            section_eid=section.section_eid,
            section_occurrence_id=section.section_occurrence_id,
            placement_parent_occurrence_id=section.placement_parent_occurrence_id,
            content_text=section.content_text,
            content_root=section.content_root,
        )
        for section in programme.sections
    )
    state_root = leaf_hash(
        _STATE_DOMAIN,
        {
            "work_id": programme.work_id,
            "plan_value_root": plan_result.plan.plan_value_root,
            "sections": [
                [section.section_occurrence_id, section.content_root]
                for section in sections
            ],
            "absences": [
                [
                    absence.source_member_order,
                    absence.occurrence_id,
                    absence.checked_transition_outcome_root,
                ]
                for absence in absences
            ],
        },
    )
    legal_state = CheckedLegalState(
        work_id=programme.work_id,
        plan_value_root=plan_result.plan.plan_value_root,
        whole_work_programme=plan_result.account.whole_work_programme,
        base_origin=plan_result.account.base_origin,
        sections=sections,
        absences=absences,
        state_root=state_root,
    )
    return EffectiveTimeProgrammeConsumption(
        status=EffectiveTimeProgrammeStatus.CONSUMED,
        programme=programme,
        plan_result=plan_result,
        history_account=history_account,
        legal_state=legal_state,
        withhold_reason=None,
    )


def select_owned_history_point_in_time(
    consumption: EffectiveTimeProgrammeConsumption,
    *,
    as_of: str,
    occurrence_id: str,
) -> OwnedHistoryPointInTime:
    """Return the history fact this occurrence already owns.

    The selector reads the consumed history account and the one legal state.
    """

    if type(consumption) is not EffectiveTimeProgrammeConsumption:
        raise TypeError("selector requires the planner consumption")
    _require_date(as_of)
    state = consumption.legal_state
    history = consumption.history_account
    if (
        consumption.status is not EffectiveTimeProgrammeStatus.CONSUMED
        or state is None
        or history is None
    ):
        raise ValueError("selector requires the consumed legal state")
    matches: list[
        TimelineRequiredEffectUnresolvedInput
        | TimelineCommittedVersionInput
        | TimelineBenignNoWriteInput
    ] = []
    for terminal in history.member_terminals:
        if type(terminal) not in (
            TimelineRequiredEffectUnresolvedInput,
            TimelineCommittedVersionInput,
            TimelineBenignNoWriteInput,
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
    outcome = chosen.checked_transition_outcome_root
    if type(outcome) is not str or not outcome:
        raise ValueError("owned history fact lacks a checked transition outcome")
    if type(chosen.activation) is KnownEffectiveInstant and as_of < chosen.activation.value:
        status = OwnedHistorySelectionStatus.NOT_YET
    elif type(chosen) is TimelineRequiredEffectUnresolvedInput:
        status = OwnedHistorySelectionStatus.TRANSITION_ABSENCE
    else:
        status = OwnedHistorySelectionStatus.TRANSITION_SUCCESSOR
    if type(chosen.activation) is not KnownEffectiveInstant and type(chosen.activation) is not (
        UnknownEffectiveInstant
    ):
        raise TypeError("history activation is outside the closed instant union")
    return OwnedHistoryPointInTime(
        as_of=as_of,
        occurrence_id=occurrence_id,
        state_root=state.state_root,
        checked_transition_outcome_root=outcome,
        terminal_root=chosen.terminal_root,
        reason_codes=chosen.reason_codes,
        status=status,
    )
