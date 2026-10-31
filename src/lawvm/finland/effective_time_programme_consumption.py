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
    TimelineProvedExclusionInput,
    TimelineRequiredEffectUnresolvedInput,
    UnknownEffectiveInstant,
)
from lawvm.finland.actual_enacted_fixed_date_plan import (
    FinlandActualEnactedFixedDatePlanResult,
    FinlandPlanComputationStatus,
    Produced,
)
from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
    OriginalSectionContribution,
    WholeWorkOriginalConsumption,
    WholeWorkOriginalConsumptionStatus,
)
from lawvm.substrate.roots import leaf_hash

_PROJECTION_DOMAIN = "fi.effective_time_programme.history_projection.v1"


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
class EffectiveTimeProgrammeConsumption:
    """Planner receipt. One history projection, or a withhold with none."""

    status: EffectiveTimeProgrammeStatus
    programme: WholeWorkOriginalConsumption
    plan_result: FinlandActualEnactedFixedDatePlanResult
    history_account: TimelineCheckedTransitionHistoryInputAccount | None
    history_projection: ProgrammeHistoryProjection | None
    withhold_reason: EffectiveTimeProgrammeWithholdReason | None

    authorizes_mutation: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False
    interprets_source: ClassVar[bool] = False
    claims_legal_state: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if self.status is EffectiveTimeProgrammeStatus.CONSUMED:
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
    status: OwnedHistorySelectionStatus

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


def _ordered_rows(
    rows: list[ExcludedHistoryInputProjection] | list[TransitionOwnedUnresolved],
) -> tuple[ExcludedHistoryInputProjection, ...] | tuple[TransitionOwnedUnresolved, ...] | (
    EffectiveTimeProgrammeWithholdReason
):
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
                    affected_work_id=affected,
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
                affected_work_id=affected,
                checked_transition_outcome_root=outcome,
                terminal_root=terminal.terminal_root,
                reason_codes=terminal.reason_codes,
            )
        )
    ordered_excluded = _ordered_rows(excluded_inputs)
    if type(ordered_excluded) is not tuple:
        return ordered_excluded
    ordered_unresolved = _ordered_rows(unresolved)
    if type(ordered_unresolved) is not tuple:
        return ordered_unresolved
    return ordered_excluded, ordered_unresolved


def assemble_effective_time_programme_consumption(
    *,
    programme: object,
    plan_result: FinlandActualEnactedFixedDatePlanResult,
    history_account: object | None,
) -> EffectiveTimeProgrammeConsumption | None:
    """Attach one programme to a plan the fixed-date planner already produced.

    Returns None when the programme is consumed and the checked history
    account is not available yet. That is not a missing-history withhold.
    """

    if type(programme) is not WholeWorkOriginalConsumption:
        raise TypeError("planner requires the whole-work programme receipt")
    if (
        history_account is not None
        and type(history_account) is not TimelineCheckedTransitionHistoryInputAccount
    ):
        raise TypeError("planner history account has the wrong species")
    if programme.status is not WholeWorkOriginalConsumptionStatus.CONSUMED:
        return EffectiveTimeProgrammeConsumption(
            status=EffectiveTimeProgrammeStatus.WITHHELD,
            programme=programme,
            plan_result=plan_result,
            history_account=history_account,
            history_projection=None,
            withhold_reason=EffectiveTimeProgrammeWithholdReason.PROGRAMME_WITHHELD,
        )
    if type(plan_result) is not Produced:
        return EffectiveTimeProgrammeConsumption(
            status=EffectiveTimeProgrammeStatus.WITHHELD,
            programme=programme,
            plan_result=plan_result,
            history_account=history_account,
            history_projection=None,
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
            history_projection=None,
            withhold_reason=EffectiveTimeProgrammeWithholdReason.WORK_MISMATCH,
        )
    if history_account is None:
        return None
    facts = _history_facts(history_account, work_id=programme.work_id)
    if type(facts) is not tuple:
        return EffectiveTimeProgrammeConsumption(
            status=EffectiveTimeProgrammeStatus.WITHHELD,
            programme=programme,
            plan_result=plan_result,
            history_account=history_account,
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
    return EffectiveTimeProgrammeConsumption(
        status=EffectiveTimeProgrammeStatus.CONSUMED,
        programme=programme,
        plan_result=plan_result,
        history_account=history_account,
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
        consumption.status is not EffectiveTimeProgrammeStatus.CONSUMED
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
        if type(terminal) not in (
            TimelineRequiredEffectUnresolvedInput,
            TimelineCommittedVersionInput,
            TimelineBenignNoWriteInput,
            TimelineProvedExclusionInput,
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
            status=OwnedHistorySelectionStatus.EXCLUDED_HISTORY_INPUT,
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
        status=status,
    )
