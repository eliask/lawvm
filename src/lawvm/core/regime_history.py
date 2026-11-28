"""Projection-only regime history carriers and dated applicability queries.

The transition-graph replay engine owns one legal work at a time.  This module
owns the *projection* that places independently verified works and witnessed
legislative effects on one chronological regime axis.  Nothing here rewrites a
work id, folds a successor into a predecessor, or authorizes replay.

The carriers deliberately support branches and merges.  The older
``StatuteFamily`` chain remains available for the compact family artifact; a
``RegimeTransitionGraph`` is the general, many-endpoint model used when the
source describes partial replacement, parallel successors, saved effects, or
other non-linear relationships.
"""

import datetime as dt
from dataclasses import dataclass
from enum import StrEnum
from collections.abc import Iterable

from lawvm.contracts import WireValue
from lawvm.core.statute_family import FamilyTransitionEffect

class RegimeValidationError(ValueError):
    """A graph or effect cannot be admitted as a safe projection."""


class TransitionDisposition(StrEnum):
    """Evidence disposition; no value grants replay authority."""

    SOURCE_EXPLICIT = "source_explicit"
    REVIEWED = "reviewed"
    CANDIDATE = "candidate"
    AMBIGUOUS = "ambiguous"
    BLOCKED = "blocked"

    @property
    def authoritative(self) -> bool:
        return self in {self.SOURCE_EXPLICIT, self.REVIEWED}


class RelationAxis(StrEnum):
    """Independent axes on which a cross-work observation can be made."""

    COORDINATE = "coordinate"
    TEXTUAL = "textual"
    STRUCTURAL = "structural"
    NORMATIVE = "normative"
    REFERENCE = "reference"
    LEGACY_EFFECT = "legacy_effect"
    IDENTITY = "identity"


class CorrespondenceDisposition(StrEnum):
    """Disposition of a cross-work correspondence assertion.

    ``OBSERVATION`` is deliberately distinct from an accepted legal
    correspondence: an exact text/hash observation can be useful without
    claiming that the two components are the same legal subject.
    """

    OBSERVATION = "observation"
    SOURCE_EXPLICIT = "source_explicit"
    REVIEWED = "reviewed"
    CANDIDATE = "candidate"
    AMBIGUOUS = "ambiguous"
    BLOCKED = "blocked"
    UNMAPPED = "unmapped"

    @property
    def authoritative(self) -> bool:
        return self in {self.SOURCE_EXPLICIT, self.REVIEWED}


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ClaimBoundary:
    """Machine-readable maximum and excluded claims for one observation."""

    maximum_axis: RelationAxis
    excluded_axes: tuple[RelationAxis, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.maximum_axis, RelationAxis):
            raise RegimeValidationError("claim maximum_axis must use RelationAxis")
        if not isinstance(self.excluded_axes, tuple):
            raise RegimeValidationError("claim excluded_axes must be a tuple")
        if any(not isinstance(axis, RelationAxis) for axis in self.excluded_axes):
            raise RegimeValidationError("claim excluded_axes must use RelationAxis")
        if self.maximum_axis in self.excluded_axes:
            raise RegimeValidationError("claim maximum axis cannot also be excluded")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TransitionSubject:
    """A typed work or provision endpoint cited by a transition effect."""

    work_id: str
    role: str
    address: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.work_id, str) or not self.work_id.strip():
            raise RegimeValidationError("transition subject work_id must be non-empty")
        if not isinstance(self.role, str) or not self.role.strip():
            raise RegimeValidationError("transition subject role must be non-empty")
        if self.address is not None and (
            not isinstance(self.address, str) or not self.address.strip()
        ):
            raise RegimeValidationError("transition subject address must be text or None")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ComponentSnapshotRef:
    """One addressable component in a dated work snapshot."""

    work_id: str
    address: str
    snapshot_date: dt.date | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.work_id, str) or not self.work_id.strip():
            raise RegimeValidationError("component work_id must be non-empty")
        if not isinstance(self.address, str) or not self.address.strip():
            raise RegimeValidationError("component address must be non-empty")
        if self.snapshot_date is not None and not isinstance(self.snapshot_date, dt.date):
            raise RegimeValidationError("component snapshot_date must be a date or None")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CorrespondenceBasis:
    """One typed, non-authorizing reason attached to an assertion."""

    kind: str
    value: str
    score: float | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.kind, str) or not self.kind.strip():
            raise RegimeValidationError("correspondence basis kind must be non-empty")
        if not isinstance(self.value, str):
            raise RegimeValidationError("correspondence basis value must be text")
        if self.score is not None and (
            not isinstance(self.score, float) or not 0.0 <= self.score <= 1.0
        ):
            raise RegimeValidationError("correspondence basis score must be in [0, 1]")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CrossWorkCorrespondenceAssertion:
    """Claim-scoped, many-to-many correspondence projection.

    Endpoint sets are intentionally first-class.  A split or merge therefore
    remains one assertion with all of its endpoints instead of becoming a
    collection of misleading one-to-one matches.
    """

    assertion_id: str
    predecessor_components: tuple[ComponentSnapshotRef, ...]
    successor_components: tuple[ComponentSnapshotRef, ...]
    claim_axis: RelationAxis
    relation_kind: str
    disposition: CorrespondenceDisposition
    basis_records: tuple[CorrespondenceBasis, ...] = ()
    evidence_refs: tuple[str, ...] = ()
    ranking_score: float | None = None
    claim: ClaimBoundary | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.assertion_id, str) or not self.assertion_id.strip():
            raise RegimeValidationError("correspondence assertion_id must be non-empty")
        if not self.predecessor_components and not self.successor_components:
            raise RegimeValidationError("correspondence assertion needs an endpoint")
        if not isinstance(self.predecessor_components, tuple) or not isinstance(self.successor_components, tuple):
            raise RegimeValidationError("correspondence endpoints must be tuples")
        if any(not isinstance(component, ComponentSnapshotRef) for component in (
            *self.predecessor_components,
            *self.successor_components,
        )):
            raise RegimeValidationError("correspondence endpoints are invalid")
        if len({(component.work_id, component.address) for component in self.predecessor_components}) != len(self.predecessor_components):
            raise RegimeValidationError("correspondence predecessor endpoints must be unique")
        if len({(component.work_id, component.address) for component in self.successor_components}) != len(self.successor_components):
            raise RegimeValidationError("correspondence successor endpoints must be unique")
        if not isinstance(self.claim_axis, RelationAxis):
            raise RegimeValidationError("correspondence claim_axis is invalid")
        if not isinstance(self.relation_kind, str) or not self.relation_kind.strip():
            raise RegimeValidationError("correspondence relation_kind must be non-empty")
        if not isinstance(self.disposition, CorrespondenceDisposition):
            raise RegimeValidationError("correspondence disposition is invalid")
        if not isinstance(self.basis_records, tuple) or any(
            not isinstance(basis, CorrespondenceBasis) for basis in self.basis_records
        ):
            raise RegimeValidationError("correspondence basis records are invalid")
        if not isinstance(self.evidence_refs, tuple) or any(
            not isinstance(ref, str) or not ref.strip() for ref in self.evidence_refs
        ):
            raise RegimeValidationError("correspondence evidence refs must be non-empty text")
        if self.ranking_score is not None and (
            not isinstance(self.ranking_score, float) or not 0.0 <= self.ranking_score <= 1.0
        ):
            raise RegimeValidationError("correspondence ranking_score must be in [0, 1]")
        if self.claim is not None and not isinstance(self.claim, ClaimBoundary):
            raise RegimeValidationError("correspondence claim boundary is invalid")
        if self.disposition.authoritative and not self.evidence_refs:
            raise RegimeValidationError("accepted correspondence requires evidence refs")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ComparisonAccount:
    """Two-sided terminal accounting for a comparison projection."""

    total: int
    observed: int = 0
    accepted: int = 0
    candidate: int = 0
    ambiguous: int = 0
    unmapped: int = 0
    blocked: int = 0
    out_of_scope: int = 0

    def __post_init__(self) -> None:
        values = (
            ("total", self.total),
            ("observed", self.observed),
            ("accepted", self.accepted),
            ("candidate", self.candidate),
            ("ambiguous", self.ambiguous),
            ("unmapped", self.unmapped),
            ("blocked", self.blocked),
            ("out_of_scope", self.out_of_scope),
        )
        for field_name, value in values:
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                raise RegimeValidationError(
                    f"comparison account {field_name} must be a non-negative integer"
                )
        accounted = (
            self.observed + self.accepted + self.candidate + self.ambiguous
            + self.unmapped + self.blocked + self.out_of_scope
        )
        if accounted != self.total:
            raise RegimeValidationError(
                f"comparison account is not conservative: {accounted} terminal units for total {self.total}"
            )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CrossWorkComparison:
    """A claim-scoped cross-work comparison with complete accounting."""

    transition_id: str
    comparison_profile: str
    predecessor_snapshot_date: dt.date | None
    successor_snapshot_date: dt.date | None
    predecessor_account: ComparisonAccount
    successor_account: ComparisonAccount
    assertions: tuple[CrossWorkCorrespondenceAssertion, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.transition_id, str) or not self.transition_id.strip():
            raise RegimeValidationError("comparison transition_id must be non-empty")
        if not isinstance(self.comparison_profile, str) or not self.comparison_profile.strip():
            raise RegimeValidationError("comparison_profile must be non-empty")
        if self.predecessor_snapshot_date is not None and not isinstance(
            self.predecessor_snapshot_date, dt.date
        ):
            raise RegimeValidationError("comparison predecessor_snapshot_date must be a date or None")
        if self.successor_snapshot_date is not None and not isinstance(
            self.successor_snapshot_date, dt.date
        ):
            raise RegimeValidationError("comparison successor_snapshot_date must be a date or None")
        if not isinstance(self.predecessor_account, ComparisonAccount) or not isinstance(self.successor_account, ComparisonAccount):
            raise RegimeValidationError("comparison accounts are invalid")
        if not isinstance(self.assertions, tuple) or any(
            not isinstance(assertion, CrossWorkCorrespondenceAssertion) for assertion in self.assertions
        ):
            raise RegimeValidationError("comparison assertions are invalid")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class RegimeWork:
    """One independently identified work on a regime-history axis."""

    work_id: str
    title: str
    jurisdiction: str
    language: str
    artifact: str
    effective_from: dt.date | None = None
    effective_until: dt.date | None = None
    aliases: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for field_name, value in (
            ("work_id", self.work_id),
            ("title", self.title),
            ("jurisdiction", self.jurisdiction),
            ("language", self.language),
            ("artifact", self.artifact),
        ):
            if not isinstance(value, str) or not value.strip():
                raise RegimeValidationError(f"regime work {field_name} must be non-empty")
        if not isinstance(self.aliases, tuple) or any(
            not isinstance(alias, str) or not alias.strip() for alias in self.aliases
        ):
            raise RegimeValidationError("regime work aliases must be non-empty text")
        if len(set(self.aliases)) != len(self.aliases):
            raise RegimeValidationError("regime work aliases must be unique")
        if self.work_id in self.aliases:
            raise RegimeValidationError("regime work cannot alias itself")
        _validate_interval(self.effective_from, self.effective_until, "regime work")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class RegimeTransitionEffect:
    """One separately witnessed, scoped effect on a transition."""

    effect_id: str
    transition_id: str
    effect: FamilyTransitionEffect
    source_subjects: tuple[TransitionSubject, ...]
    target_subjects: tuple[TransitionSubject, ...]
    valid_from: dt.date
    effective_until: dt.date | None
    disposition: TransitionDisposition
    rule_id: str
    witness_ids: tuple[str, ...]
    claim: ClaimBoundary
    scope: str = ""

    def __post_init__(self) -> None:
        value = self.effect_id
        if not isinstance(value, str) or not value.strip():
            raise RegimeValidationError("transition effect effect_id must be non-empty")
        value = self.transition_id
        if not isinstance(value, str) or not value.strip():
            raise RegimeValidationError("transition effect transition_id must be non-empty")
        value = self.rule_id
        if not isinstance(value, str) or not value.strip():
            raise RegimeValidationError("transition effect rule_id must be non-empty")
        if not isinstance(self.effect, FamilyTransitionEffect):
            raise RegimeValidationError("transition effect kind is invalid")
        if not isinstance(self.valid_from, dt.date):
            raise RegimeValidationError("transition effect valid_from must be a date")
        _validate_interval(self.valid_from, self.effective_until, "transition effect")
        if not isinstance(self.disposition, TransitionDisposition):
            raise RegimeValidationError("transition effect disposition is invalid")
        if not isinstance(self.source_subjects, tuple) or not isinstance(self.target_subjects, tuple):
            raise RegimeValidationError("transition effect subjects must be tuples")
        if any(not isinstance(subject, TransitionSubject) for subject in (*self.source_subjects, *self.target_subjects)):
            raise RegimeValidationError("transition effect subjects are invalid")
        if not isinstance(self.witness_ids, tuple) or any(
            not isinstance(witness, str) or not witness.strip() for witness in self.witness_ids
        ):
            raise RegimeValidationError("transition effect witness_ids must be non-empty text")
        if self.disposition.authoritative and not self.witness_ids:
            raise RegimeValidationError(
                "authoritative transition effects require at least one witness"
            )
        if not isinstance(self.scope, str):
            raise RegimeValidationError("transition effect scope must be text")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class RegimeTransition:
    """A witnessed legislative event with one or more endpoints per side."""

    transition_id: str
    predecessor_work_ids: tuple[str, ...]
    successor_work_ids: tuple[str, ...]
    effective_from: dt.date
    disposition: TransitionDisposition
    witness_ids: tuple[str, ...]
    witness_text: str
    rule_id: str
    effects: tuple[RegimeTransitionEffect, ...] = ()
    comparison: CrossWorkComparison | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.transition_id, str) or not self.transition_id.strip():
            raise RegimeValidationError("regime transition transition_id must be non-empty")
        if not isinstance(self.witness_text, str) or not self.witness_text.strip():
            raise RegimeValidationError("regime transition witness_text must be non-empty")
        if not isinstance(self.rule_id, str) or not self.rule_id.strip():
            raise RegimeValidationError("regime transition rule_id must be non-empty")
        if not self.predecessor_work_ids or not self.successor_work_ids:
            raise RegimeValidationError("regime transition needs predecessor and successor endpoints")
        if not isinstance(self.predecessor_work_ids, tuple) or not isinstance(self.successor_work_ids, tuple):
            raise RegimeValidationError("regime transition endpoints must be tuples")
        if any(not isinstance(work_id, str) or not work_id.strip() for work_id in (
            *self.predecessor_work_ids,
            *self.successor_work_ids,
        )):
            raise RegimeValidationError("regime transition endpoint ids must be non-empty text")
        if len(set(self.predecessor_work_ids)) != len(self.predecessor_work_ids):
            raise RegimeValidationError("regime transition predecessor ids must be unique")
        if len(set(self.successor_work_ids)) != len(self.successor_work_ids):
            raise RegimeValidationError("regime transition successor ids must be unique")
        if set(self.predecessor_work_ids) & set(self.successor_work_ids):
            raise RegimeValidationError("a transition cannot use one work on both sides")
        if not isinstance(self.effective_from, dt.date):
            raise RegimeValidationError("regime transition effective_from must be a date")
        if not isinstance(self.disposition, TransitionDisposition):
            raise RegimeValidationError("regime transition disposition is invalid")
        if not isinstance(self.witness_ids, tuple) or any(
            not isinstance(witness, str) or not witness.strip() for witness in self.witness_ids
        ):
            raise RegimeValidationError("regime transition witness_ids must be non-empty text")
        if self.disposition.authoritative and not self.witness_ids:
            raise RegimeValidationError("authoritative regime transitions require a witness")
        if not isinstance(self.effects, tuple) or any(
            not isinstance(effect, RegimeTransitionEffect) for effect in self.effects
        ):
            raise RegimeValidationError("regime transition effects are invalid")
        effect_ids: set[str] = set()
        for effect in self.effects:
            if effect.transition_id != self.transition_id:
                raise RegimeValidationError("transition effect points to a different transition")
            if effect.effect_id in effect_ids:
                raise RegimeValidationError(f"duplicate transition effect {effect.effect_id!r}")
            effect_ids.add(effect.effect_id)
        if self.comparison is not None:
            if not isinstance(self.comparison, CrossWorkComparison):
                raise RegimeValidationError("regime transition comparison is invalid")
            if self.comparison.transition_id != self.transition_id:
                raise RegimeValidationError("transition comparison points to a different transition")
            predecessor_ids = set(self.predecessor_work_ids)
            successor_ids = set(self.successor_work_ids)
            for assertion in self.comparison.assertions:
                if any(component.work_id not in predecessor_ids for component in assertion.predecessor_components):
                    raise RegimeValidationError("comparison predecessor endpoint is outside transition")
                if any(component.work_id not in successor_ids for component in assertion.successor_components):
                    raise RegimeValidationError("comparison successor endpoint is outside transition")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class RegimeResidual:
    """A non-authoritative graph/query residual retained for total accounting."""

    code: str
    detail: str

    def __post_init__(self) -> None:
        if not isinstance(self.code, str) or not self.code.strip():
            raise RegimeValidationError("regime residual code must be non-empty")
        if not isinstance(self.detail, str) or not self.detail.strip():
            raise RegimeValidationError("regime residual detail must be non-empty")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class RegimeTransitionGraph:
    """A branch/merge-capable, projection-only regime graph."""

    regime_id: str
    title: str
    works: tuple[RegimeWork, ...]
    transitions: tuple[RegimeTransition, ...]
    residuals: tuple[RegimeResidual, ...] = ()

    def __post_init__(self) -> None:
        value = self.regime_id
        if not isinstance(value, str) or not value.strip():
            raise RegimeValidationError("regime graph regime_id must be non-empty")
        value = self.title
        if not isinstance(value, str) or not value.strip():
            raise RegimeValidationError("regime graph title must be non-empty")
        if not isinstance(self.works, tuple) or not self.works:
            raise RegimeValidationError("regime graph needs at least one work")
        if any(not isinstance(work, RegimeWork) for work in self.works):
            raise RegimeValidationError("regime graph works are invalid")
        by_work = {work.work_id: work for work in self.works}
        if len(by_work) != len(self.works):
            raise RegimeValidationError("regime graph work ids must be unique")
        aliases: dict[str, str] = {}
        for work in self.works:
            for alias in work.aliases:
                prior = aliases.get(alias)
                if prior is not None and prior != work.work_id:
                    raise RegimeValidationError(f"regime alias {alias!r} has multiple owners")
                if alias in by_work and alias != work.work_id:
                    raise RegimeValidationError(f"regime alias {alias!r} collides with a work id")
                aliases[alias] = work.work_id
        if not isinstance(self.transitions, tuple):
            raise RegimeValidationError("regime graph transitions must be a tuple")
        transition_ids: set[str] = set()
        for transition in self.transitions:
            if not isinstance(transition, RegimeTransition):
                raise RegimeValidationError("regime graph transitions are invalid")
            if transition.transition_id in transition_ids:
                raise RegimeValidationError(f"duplicate regime transition {transition.transition_id!r}")
            transition_ids.add(transition.transition_id)
            endpoints = (*transition.predecessor_work_ids, *transition.successor_work_ids)
            if any(work_id not in by_work for work_id in endpoints):
                raise RegimeValidationError("regime transition references an unknown work")
        if not isinstance(self.residuals, tuple) or any(
            not isinstance(residual, RegimeResidual) for residual in self.residuals
        ):
            raise RegimeValidationError("regime graph residuals are invalid")
        _reject_cycles(self.transitions)

    def incoming(self, work_id: str) -> tuple[RegimeTransition, ...]:
        return tuple(
            transition
            for transition in self.transitions
            if work_id in transition.successor_work_ids
        )

    def outgoing(self, work_id: str) -> tuple[RegimeTransition, ...]:
        return tuple(
            transition
            for transition in self.transitions
            if work_id in transition.predecessor_work_ids
        )

    def transition(self, transition_id: str) -> RegimeTransition:
        for transition in self.transitions:
            if transition.transition_id == transition_id:
                return transition
        raise RegimeValidationError(f"unknown regime transition {transition_id!r}")


_LEGACY_EFFECTS = frozenset(
    {
        FamilyTransitionEffect.SAVINGS_RULE,
        FamilyTransitionEffect.LEGACY_EFFECT_CONVERSION,
        FamilyTransitionEffect.DELEGATED_INSTRUMENT_CONTINUATION,
        FamilyTransitionEffect.PERMIT_CONTINUATION,
        FamilyTransitionEffect.DECISION_CONTINUATION,
        FamilyTransitionEffect.PENDING_PROCEEDING_CONTINUATION,
        FamilyTransitionEffect.APPLICATION_TO_OLD_FACTS,
    }
)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class RegimeAtDate:
    """Projection result for one date on a regime graph."""

    regime_id: str
    as_of: dt.date
    primary_work_ids: tuple[str, ...]
    legacy_relevant_work_ids: tuple[str, ...]
    active_effect_ids: tuple[str, ...]
    residuals: tuple[RegimeResidual, ...]


def regime_at_date(graph: RegimeTransitionGraph, as_of: dt.date) -> RegimeAtDate:
    """Return primary/legacy works and active witnessed effects at ``as_of``.

    Intervals are half-open: an effect or work ending on ``D`` is not active on
    ``D``.  Only source-explicit/reviewed transitions and effects contribute to
    governing or legacy sets.  Candidate/ambiguous claims remain residuals and
    cannot silently close a work or make a successor primary.
    """

    if not isinstance(as_of, dt.date):
        raise RegimeValidationError("regime_at_date requires a date")
    primary: list[str] = []
    legacy: set[str] = set()
    active_effect_ids: list[str] = []
    residuals = list(graph.residuals)
    for work in graph.works:
        all_incoming = graph.incoming(work.work_id)
        authoritative_incoming = [
            transition
            for transition in all_incoming
            if transition.disposition.authoritative
        ]
        start = work.effective_from
        if start is None and authoritative_incoming:
            # A successor is not in force before its first witnessed incoming
            # transition, even when the query date precedes that boundary.
            start = min(transition.effective_from for transition in authoritative_incoming)
        elif start is None and all_incoming:
            # Candidate/ambiguous/blocked incoming claims do not establish an
            # applicability interval.  Keep the work out of the primary set
            # while retaining the transition as a residual below.
            start = dt.date.max
        outgoing = [
            transition
            for transition in graph.outgoing(work.work_id)
            if transition.disposition.authoritative and transition.effective_from > (start or dt.date.min)
        ]
        end = work.effective_until
        repeal_dates = [
            transition.effective_from
            for transition in outgoing
            if any(
                _is_whole_work_repeal(effect, work.work_id)
                for effect in transition.effects
            )
        ]
        if repeal_dates:
            candidate_end = min(repeal_dates)
            end = candidate_end if end is None else min(end, candidate_end)
        if _contains(start, end, as_of):
            primary.append(work.work_id)
    for transition in graph.transitions:
        if not transition.disposition.authoritative:
            residuals.append(
                RegimeResidual(
                    code="transition_non_authoritative",
                    detail=f"transition {transition.transition_id} has disposition {transition.disposition.value}",
                )
            )
            continue
        if transition.effective_from > as_of:
            continue
        for effect in transition.effects:
            if not effect.disposition.authoritative:
                residuals.append(
                    RegimeResidual(
                        code="effect_non_authoritative",
                        detail=f"effect {effect.effect_id} has disposition {effect.disposition.value}",
                    )
                )
                continue
            if not _contains(effect.valid_from, effect.effective_until, as_of):
                continue
            active_effect_ids.append(effect.effect_id)
            if effect.effect in _LEGACY_EFFECTS:
                legacy.update(subject.work_id for subject in effect.source_subjects)
                legacy.update(subject.work_id for subject in effect.target_subjects)
        if transition.disposition is not TransitionDisposition.SOURCE_EXPLICIT:
            residuals.append(
                RegimeResidual(
                    code="transition_reviewed_projection",
                    detail=f"transition {transition.transition_id} admitted as reviewed, not source-explicit",
                )
            )
    primary_set = set(primary)
    legacy.difference_update(primary_set)
    return RegimeAtDate(
        regime_id=graph.regime_id,
        as_of=as_of,
        primary_work_ids=tuple(primary),
        legacy_relevant_work_ids=tuple(sorted(legacy)),
        active_effect_ids=tuple(sorted(active_effect_ids)),
        residuals=tuple(residuals),
    )


def _contains(start: dt.date | None, end: dt.date | None, value: dt.date) -> bool:
    return (start is None or start <= value) and (end is None or value < end)


def _is_whole_work_repeal(effect: RegimeTransitionEffect, work_id: str) -> bool:
    """Return true only for a witnessed unqualified predecessor-work repeal.

    A ``WORK_REPEAL`` row scoped to a named section or other subject is a
    transition effect, not proof that the entire Act ended.  The compact
    scope vocabulary is intentionally narrow; unknown scopes remain visible
    but cannot close an applicability interval by accident.
    """

    if (
        effect.effect is not FamilyTransitionEffect.WORK_REPEAL
        or not effect.disposition.authoritative
    ):
        return False
    if effect.scope.strip() not in {"", "predecessor_work", "whole_work", "whole_statute"}:
        return False
    subjects = tuple(subject for subject in effect.source_subjects if subject.work_id == work_id)
    return bool(subjects) and all(subject.address is None for subject in subjects)


def _validate_interval(start: dt.date | None, end: dt.date | None, label: str) -> None:
    if start is not None and not isinstance(start, dt.date):
        raise RegimeValidationError(f"{label} effective_from must be a date or None")
    if end is not None and not isinstance(end, dt.date):
        raise RegimeValidationError(f"{label} effective_until must be a date or None")
    if start is not None and end is not None and end <= start:
        raise RegimeValidationError(f"{label} interval must be increasing")


def _reject_cycles(transitions: Iterable[RegimeTransition]) -> None:
    outgoing: dict[str, set[str]] = {}
    for transition in transitions:
        for predecessor in transition.predecessor_work_ids:
            outgoing.setdefault(predecessor, set()).update(transition.successor_work_ids)
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(work_id: str) -> None:
        if work_id in visiting:
            raise RegimeValidationError("regime transition graph contains a cycle")
        if work_id in visited:
            return
        visiting.add(work_id)
        for successor in sorted(outgoing[work_id] if work_id in outgoing else ()):
            visit(successor)
        visiting.remove(work_id)
        visited.add(work_id)

    for work_id in sorted(outgoing):
        visit(work_id)


def regime_graph_to_dict(graph: RegimeTransitionGraph) -> dict[str, WireValue]:
    """Serialize a graph for a projection artifact; dates use ISO strings."""

    return {
        "schema": "lawvm.regime_transition_graph.v1",
        "regime_id": graph.regime_id,
        "title": graph.title,
        "works": [
            {
                "work_id": work.work_id,
                "title": work.title,
                "jurisdiction": work.jurisdiction,
                "language": work.language,
                "artifact": work.artifact,
                "effective_from": _date_text(work.effective_from),
                "effective_until": _date_text(work.effective_until),
                "aliases": list(work.aliases),
            }
            for work in graph.works
        ],
        "transitions": [_transition_to_dict(transition) for transition in graph.transitions],
        "residuals": [
            {"code": residual.code, "detail": residual.detail}
            for residual in graph.residuals
        ],
    }


def cross_work_comparison_to_dict(comparison: CrossWorkComparison) -> dict[str, WireValue]:
    """Serialize one typed comparison projection for standalone artifacts."""

    if not isinstance(comparison, CrossWorkComparison):
        raise RegimeValidationError("cross_work_comparison_to_dict needs CrossWorkComparison")
    return _comparison_to_dict(comparison)


def regime_at_date_to_dict(result: RegimeAtDate) -> dict[str, WireValue]:
    """Serialize a dated projection without conflating it with legal state."""

    return {
        "schema": "lawvm.regime_at_date.v1",
        "regime_id": result.regime_id,
        "as_of": result.as_of.isoformat(),
        "primary_work_ids": list(result.primary_work_ids),
        "primary_in_force_works": list(result.primary_work_ids),
        "legacy_relevant_work_ids": list(result.legacy_relevant_work_ids),
        "legacy_relevant_works": list(result.legacy_relevant_work_ids),
        "active_effect_ids": list(result.active_effect_ids),
        "residuals": [
            {"code": residual.code, "detail": residual.detail}
            for residual in result.residuals
        ],
    }


def _transition_to_dict(transition: RegimeTransition) -> dict[str, WireValue]:
    return {
            "transition_id": transition.transition_id,
            "predecessor_work_ids": list(transition.predecessor_work_ids),
            "successor_work_ids": list(transition.successor_work_ids),
            "effective_from": transition.effective_from.isoformat(),
            "disposition": transition.disposition.value,
            "witness_ids": list(transition.witness_ids),
            "witness_text": transition.witness_text,
            "rule_id": transition.rule_id,
            "effects": [
                {
                    "effect_id": effect.effect_id,
                    "transition_id": effect.transition_id,
                    "effect": effect.effect.value,
                    "source_subjects": [_subject_to_dict(subject) for subject in effect.source_subjects],
                    "target_subjects": [_subject_to_dict(subject) for subject in effect.target_subjects],
                    "valid_from": effect.valid_from.isoformat(),
                    "effective_until": _date_text(effect.effective_until),
                    "disposition": effect.disposition.value,
                    "rule_id": effect.rule_id,
                    "witness_ids": list(effect.witness_ids),
                    "claim": {
                        "maximum_axis": effect.claim.maximum_axis.value,
                        "excluded_axes": [axis.value for axis in effect.claim.excluded_axes],
                    },
                    "scope": effect.scope,
                }
                for effect in transition.effects
            ],
            "comparison": _comparison_to_dict(transition.comparison)
            if transition.comparison is not None else None,
        }


def _subject_to_dict(subject: TransitionSubject) -> dict[str, str | None]:
    return {"work_id": subject.work_id, "role": subject.role, "address": subject.address}


def _date_text(value: dt.date | None) -> str | None:
    return value.isoformat() if value is not None else None


def _component_to_dict(component: ComponentSnapshotRef) -> dict[str, str | None]:
    return {
        "work_id": component.work_id,
        "address": component.address,
        "snapshot_date": _date_text(component.snapshot_date),
    }


def _comparison_to_dict(comparison: CrossWorkComparison) -> dict[str, WireValue]:
    return {
            "transition_id": comparison.transition_id,
            "comparison_profile": comparison.comparison_profile,
            "predecessor_snapshot_date": _date_text(comparison.predecessor_snapshot_date),
            "successor_snapshot_date": _date_text(comparison.successor_snapshot_date),
            "predecessor_account": _account_to_dict(comparison.predecessor_account),
            "successor_account": _account_to_dict(comparison.successor_account),
            "assertions": [
                {
                    "assertion_id": assertion.assertion_id,
                    "predecessor_components": [
                        _component_to_dict(component)
                        for component in assertion.predecessor_components
                    ],
                    "successor_components": [
                        _component_to_dict(component)
                        for component in assertion.successor_components
                    ],
                    "claim_axis": assertion.claim_axis.value,
                    "relation_kind": assertion.relation_kind,
                    "disposition": assertion.disposition.value,
                    "basis_records": [
                        {
                            "kind": basis.kind,
                            "value": basis.value,
                            "score": basis.score,
                        }
                        for basis in assertion.basis_records
                    ],
                    "evidence_refs": list(assertion.evidence_refs),
                    "ranking_score": assertion.ranking_score,
                    "claim": (
                        {
                            "maximum_axis": assertion.claim.maximum_axis.value,
                            "excluded_axes": [axis.value for axis in assertion.claim.excluded_axes],
                        }
                        if assertion.claim is not None else None
                    ),
                }
                for assertion in comparison.assertions
            ],
        }


def _account_to_dict(account: ComparisonAccount) -> dict[str, int]:
    return {
        "total": account.total,
        "observed": account.observed,
        "accepted": account.accepted,
        "candidate": account.candidate,
        "ambiguous": account.ambiguous,
        "unmapped": account.unmapped,
        "blocked": account.blocked,
        "out_of_scope": account.out_of_scope,
    }


__all__ = [
    "ClaimBoundary",
    "ComparisonAccount",
    "ComponentSnapshotRef",
    "CorrespondenceBasis",
    "CorrespondenceDisposition",
    "CrossWorkComparison",
    "CrossWorkCorrespondenceAssertion",
    "RelationAxis",
    "RegimeAtDate",
    "RegimeResidual",
    "RegimeTransition",
    "RegimeTransitionEffect",
    "RegimeTransitionGraph",
    "RegimeValidationError",
    "RegimeWork",
    "TransitionDisposition",
    "TransitionSubject",
    "regime_at_date",
    "regime_at_date_to_dict",
    "regime_graph_to_dict",
    "cross_work_comparison_to_dict",
]
