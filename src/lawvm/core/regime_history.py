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

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from enum import StrEnum
from typing import Iterable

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


@dataclass(frozen=True, slots=True)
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


@dataclass(frozen=True, slots=True)
class TransitionSubject:
    """A typed work or provision endpoint cited by a transition effect."""

    work_id: str
    role: str
    address: str | None = None

    def __post_init__(self) -> None:
        for field_name in ("work_id", "role"):
            value = getattr(self, field_name)
            if not isinstance(value, str) or not value.strip():
                raise RegimeValidationError(f"transition subject {field_name} must be non-empty")
        if self.address is not None and (
            not isinstance(self.address, str) or not self.address.strip()
        ):
            raise RegimeValidationError("transition subject address must be text or None")


@dataclass(frozen=True, slots=True)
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
        for field_name in ("work_id", "title", "jurisdiction", "language", "artifact"):
            value = getattr(self, field_name)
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


@dataclass(frozen=True, slots=True)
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
        for field_name in ("effect_id", "transition_id", "rule_id"):
            value = getattr(self, field_name)
            if not isinstance(value, str) or not value.strip():
                raise RegimeValidationError(f"transition effect {field_name} must be non-empty")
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


@dataclass(frozen=True, slots=True)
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

    def __post_init__(self) -> None:
        for field_name in ("transition_id", "witness_text", "rule_id"):
            value = getattr(self, field_name)
            if not isinstance(value, str) or not value.strip():
                raise RegimeValidationError(f"regime transition {field_name} must be non-empty")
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


@dataclass(frozen=True, slots=True)
class RegimeResidual:
    """A non-authoritative graph/query residual retained for total accounting."""

    code: str
    detail: str

    def __post_init__(self) -> None:
        if not isinstance(self.code, str) or not self.code.strip():
            raise RegimeValidationError("regime residual code must be non-empty")
        if not isinstance(self.detail, str) or not self.detail.strip():
            raise RegimeValidationError("regime residual detail must be non-empty")


@dataclass(frozen=True, slots=True)
class RegimeTransitionGraph:
    """A branch/merge-capable, projection-only regime graph."""

    regime_id: str
    title: str
    works: tuple[RegimeWork, ...]
    transitions: tuple[RegimeTransition, ...]
    residuals: tuple[RegimeResidual, ...] = ()

    def __post_init__(self) -> None:
        for field_name in ("regime_id", "title"):
            value = getattr(self, field_name)
            if not isinstance(value, str) or not value.strip():
                raise RegimeValidationError(f"regime graph {field_name} must be non-empty")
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


@dataclass(frozen=True, slots=True)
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
        all_incoming = [
            transition
            for transition in graph.incoming(work.work_id)
            if transition.disposition.authoritative
        ]
        start = work.effective_from
        if start is None and all_incoming:
            # A successor is not in force before its first witnessed incoming
            # transition, even when the query date precedes that boundary.
            start = min(transition.effective_from for transition in all_incoming)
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
                effect.effect is FamilyTransitionEffect.WORK_REPEAL
                and effect.disposition.authoritative
                and any(subject.work_id == work.work_id for subject in effect.source_subjects)
                for effect in transition.effects
            )
        ]
        if repeal_dates:
            candidate_end = min(repeal_dates)
            end = candidate_end if end is None else min(end, candidate_end)
        if _contains(start, end, as_of):
            primary.append(work.work_id)
    for transition in graph.transitions:
        if not transition.disposition.authoritative or transition.effective_from > as_of:
            continue
        for effect in transition.effects:
            if not effect.disposition.authoritative or not _contains(
                effect.valid_from, effect.effective_until, as_of
            ):
                continue
            active_effect_ids.append(effect.effect_id)
            if effect.effect in _LEGACY_EFFECTS:
                legacy.update(subject.work_id for subject in effect.source_subjects)
                legacy.update(subject.work_id for subject in effect.target_subjects)
        if transition.disposition is not TransitionDisposition.SOURCE_EXPLICIT:
            residuals.append(
                RegimeResidual(
                    "transition_reviewed_projection",
                    f"transition {transition.transition_id} admitted as reviewed, not source-explicit",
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
        for successor in sorted(outgoing.get(work_id, ())):
            visit(successor)
        visiting.remove(work_id)
        visited.add(work_id)

    for work_id in sorted(outgoing):
        visit(work_id)


def regime_graph_to_dict(graph: RegimeTransitionGraph) -> dict[str, object]:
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


def regime_at_date_to_dict(result: RegimeAtDate) -> dict[str, object]:
    """Serialize a dated projection without conflating it with legal state."""

    return {
        "schema": "lawvm.regime_at_date.v1",
        "regime_id": result.regime_id,
        "as_of": result.as_of.isoformat(),
        "primary_work_ids": list(result.primary_work_ids),
        "legacy_relevant_work_ids": list(result.legacy_relevant_work_ids),
        "active_effect_ids": list(result.active_effect_ids),
        "residuals": [
            {"code": residual.code, "detail": residual.detail}
            for residual in result.residuals
        ],
    }


def _transition_to_dict(transition: RegimeTransition) -> dict[str, object]:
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
    }


def _subject_to_dict(subject: TransitionSubject) -> dict[str, str | None]:
    return {"work_id": subject.work_id, "role": subject.role, "address": subject.address}


def _date_text(value: dt.date | None) -> str | None:
    return value.isoformat() if value is not None else None


__all__ = [
    "ClaimBoundary",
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
]
