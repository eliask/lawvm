"""Typed reader for ``lawvm.regime_transition_graph.v1`` JSON artifacts.

The core module owns construction and legal semantics.  This module is the
API's strict projection adapter: JSON shape is admitted once into frozen
carriers, and every later query uses those carriers rather than re-scanning
raw dictionaries.  Comparisons are typed, claim-scoped projections with
two-sided terminal accounting; they never authorize replay or identity.
"""

from __future__ import annotations

import datetime as dt
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TypeVar, cast

from lawvm.core.regime_history import (
    RelationAxis,
    RegimeValidationError,
    TransitionDisposition,
)
from lawvm.core.statute_family import FamilyTransitionEffect


REGIME_GRAPH_SCHEMA = "lawvm.regime_transition_graph.v1"


@dataclass(frozen=True, slots=True)
class ArtifactWork:
    work_id: str
    title: str
    jurisdiction: str
    language: str
    artifact: str
    effective_from: dt.date | None
    effective_until: dt.date | None
    aliases: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ArtifactSubject:
    work_id: str
    role: str
    address: str | None


@dataclass(frozen=True, slots=True)
class ArtifactClaim:
    maximum_axis: RelationAxis
    excluded_axes: tuple[RelationAxis, ...]


@dataclass(frozen=True, slots=True)
class ArtifactEffect:
    effect_id: str
    transition_id: str
    effect: FamilyTransitionEffect
    source_subjects: tuple[ArtifactSubject, ...]
    target_subjects: tuple[ArtifactSubject, ...]
    valid_from: dt.date
    effective_until: dt.date | None
    disposition: TransitionDisposition
    rule_id: str
    witness_ids: tuple[str, ...]
    claim: ArtifactClaim
    scope: str


@dataclass(frozen=True, slots=True)
class ArtifactComponent:
    work_id: str
    address: str
    snapshot_date: dt.date | None


@dataclass(frozen=True, slots=True)
class ArtifactBasis:
    kind: str
    value: str
    score: float | None


@dataclass(frozen=True, slots=True)
class ArtifactAssertion:
    assertion_id: str
    predecessor_components: tuple[ArtifactComponent, ...]
    successor_components: tuple[ArtifactComponent, ...]
    claim_axis: RelationAxis
    relation_kind: str
    disposition: str
    basis_records: tuple[ArtifactBasis, ...]
    evidence_refs: tuple[str, ...]
    ranking_score: float | None
    claim: ArtifactClaim | None


@dataclass(frozen=True, slots=True)
class ArtifactAccount:
    total: int
    observed: int
    accepted: int
    candidate: int
    ambiguous: int
    unmapped: int
    blocked: int
    out_of_scope: int

    def __post_init__(self) -> None:
        accounted = (
            self.observed + self.accepted + self.candidate + self.ambiguous
            + self.unmapped + self.blocked + self.out_of_scope
        )
        if accounted != self.total:
            raise RegimeValidationError(
                f"comparison account has {accounted} terminal units for total {self.total}"
            )


@dataclass(frozen=True, slots=True)
class ArtifactComparison:
    transition_id: str
    comparison_profile: str
    predecessor_snapshot_date: dt.date | None
    successor_snapshot_date: dt.date | None
    predecessor_account: ArtifactAccount
    successor_account: ArtifactAccount
    assertions: tuple[ArtifactAssertion, ...]


@dataclass(frozen=True, slots=True)
class ArtifactTransition:
    transition_id: str
    predecessor_work_ids: tuple[str, ...]
    successor_work_ids: tuple[str, ...]
    effective_from: dt.date
    disposition: TransitionDisposition
    witness_ids: tuple[str, ...]
    witness_text: str
    rule_id: str
    effects: tuple[ArtifactEffect, ...]
    comparison: ArtifactComparison | None


@dataclass(frozen=True, slots=True)
class ArtifactResidual:
    code: str
    detail: str


@dataclass(frozen=True, slots=True)
class RegimeArtifactGraph:
    regime_id: str
    title: str
    works: tuple[ArtifactWork, ...]
    transitions: tuple[ArtifactTransition, ...]
    residuals: tuple[ArtifactResidual, ...]

    def __post_init__(self) -> None:
        if not self.works:
            raise RegimeValidationError("regime artifact needs at least one work")
        work_ids = {work.work_id for work in self.works}
        if len(work_ids) != len(self.works):
            raise RegimeValidationError("regime artifact work ids must be unique")
        alias_owners: dict[str, str] = {}
        for work in self.works:
            if len(set(work.aliases)) != len(work.aliases) or work.work_id in work.aliases:
                raise RegimeValidationError("regime work aliases must be unique and not self-aliases")
            for alias in work.aliases:
                owner = alias_owners.get(alias)
                if owner is not None and owner != work.work_id:
                    raise RegimeValidationError(f"regime alias {alias!r} has multiple owners")
                if alias in work_ids and alias != work.work_id:
                    raise RegimeValidationError(f"regime alias {alias!r} collides with a work id")
                alias_owners[alias] = work.work_id
        transition_ids: set[str] = set()
        for transition in self.transitions:
            if transition.transition_id in transition_ids:
                raise RegimeValidationError(
                    f"duplicate regime transition {transition.transition_id!r}"
                )
            transition_ids.add(transition.transition_id)
            if transition.disposition.authoritative and not transition.witness_ids:
                raise RegimeValidationError("authoritative regime transition requires a witness")
            endpoints = (*transition.predecessor_work_ids, *transition.successor_work_ids)
            if any(work_id not in work_ids for work_id in endpoints):
                raise RegimeValidationError("regime transition references an unknown work")
            for effect in transition.effects:
                if effect.transition_id != transition.transition_id:
                    raise RegimeValidationError("regime effect references a different transition")
                subjects = (*effect.source_subjects, *effect.target_subjects)
                if any(subject.work_id not in work_ids for subject in subjects):
                    raise RegimeValidationError("regime effect subject references an unknown work")
                if any(
                    subject.work_id not in transition.predecessor_work_ids
                    for subject in effect.source_subjects
                ) or any(
                    subject.work_id not in transition.successor_work_ids
                    for subject in effect.target_subjects
                ):
                    raise RegimeValidationError(
                        "regime effect subjects fall outside their transition endpoint side"
                    )
            if transition.comparison is not None:
                if transition.comparison.transition_id != transition.transition_id:
                    raise RegimeValidationError("regime comparison references a different transition")
                for assertion in transition.comparison.assertions:
                    if any(
                        component.work_id not in transition.predecessor_work_ids
                        for component in assertion.predecessor_components
                    ) or any(
                        component.work_id not in transition.successor_work_ids
                        for component in assertion.successor_components
                    ):
                        raise RegimeValidationError(
                            "regime comparison component falls outside its transition endpoint side"
                        )
        _reject_cycles(self.transitions)


def read_regime_artifact(path: Path) -> RegimeArtifactGraph:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise RegimeValidationError(f"regime JSON artifact is unreadable: {path.name}") from exc
    payload = _object(raw, "regime artifact")
    if _required_text(payload, "schema") != REGIME_GRAPH_SCHEMA:
        raise RegimeValidationError(f"regime artifact schema is not {REGIME_GRAPH_SCHEMA}")
    graph = RegimeArtifactGraph(
        regime_id=_required_text(payload, "regime_id"),
        title=_required_text(payload, "title"),
        works=tuple(
            _work(_object(item, "regime work")) for item in _sequence(payload, "works")
        ),
        transitions=tuple(
            _transition(_object(item, "regime transition"))
            for item in _sequence(payload, "transitions")
        ),
        residuals=tuple(
            _residual(_object(item, "regime residual"))
            for item in _sequence(payload, "residuals")
        ),
    )
    # The exporter may include a top-level comparison index for clients that
    # want to discover dossiers without walking every transition.  It is a
    # projection duplicate, not a second source of truth: validate that every
    # indexed comparison is present verbatim on its transition so the API
    # never silently drops or invents an assertion.
    if "comparisons" in payload:
        indexed = tuple(
            _comparison(_object(item, "indexed regime comparison"))
            for item in _sequence(payload, "comparisons")
        )
        by_transition = {
            transition.transition_id: transition.comparison
            for transition in graph.transitions
            if transition.comparison is not None
        }
        seen: set[str] = set()
        for comparison in indexed:
            if comparison.transition_id in seen:
                raise RegimeValidationError(
                    f"duplicate indexed comparison {comparison.transition_id!r}"
                )
            seen.add(comparison.transition_id)
            embedded = by_transition.get(comparison.transition_id)
            if embedded is None or embedded != comparison:
                raise RegimeValidationError(
                    f"indexed comparison {comparison.transition_id!r} does not match its transition"
                )
        if set(by_transition) != seen:
            raise RegimeValidationError(
                "indexed comparisons must enumerate every embedded transition comparison"
            )
    return graph


def _work(payload: Mapping[str, object]) -> ArtifactWork:
    effective_from = _optional_date(payload, "effective_from")
    effective_until = _optional_date(payload, "effective_until")
    if effective_from is not None and effective_until is not None and effective_until <= effective_from:
        raise RegimeValidationError("regime work interval must be increasing")
    return ArtifactWork(
        work_id=_required_text(payload, "work_id"),
        title=_required_text(payload, "title"),
        jurisdiction=_required_text(payload, "jurisdiction"),
        language=_required_text(payload, "language"),
        artifact=_required_text(payload, "artifact"),
        effective_from=effective_from,
        effective_until=effective_until,
        aliases=_text_tuple(payload, "aliases"),
    )


def _transition(payload: Mapping[str, object]) -> ArtifactTransition:
    comparison = payload.get("comparison")
    transition_id = _required_text(payload, "transition_id")
    predecessor_ids = _text_tuple(payload, "predecessor_work_ids")
    successor_ids = _text_tuple(payload, "successor_work_ids")
    if not predecessor_ids or not successor_ids:
        raise RegimeValidationError("regime transition requires predecessor and successor works")
    if set(predecessor_ids) & set(successor_ids):
        raise RegimeValidationError("regime transition cannot use a work on both sides")
    return ArtifactTransition(
        transition_id=transition_id,
        predecessor_work_ids=predecessor_ids,
        successor_work_ids=successor_ids,
        effective_from=_required_date(payload, "effective_from"),
        disposition=_enum(
            TransitionDisposition,
            _required_text(payload, "disposition"),
            "transition disposition",
        ),
        witness_ids=_text_tuple(payload, "witness_ids"),
        witness_text=_required_text(payload, "witness_text"),
        rule_id=_required_text(payload, "rule_id"),
        effects=tuple(
            _effect(_object(item, "regime effect"))
            for item in _sequence(payload, "effects")
        ),
        comparison=(
            None
            if comparison is None
            else _comparison(_object(comparison, "regime comparison"))
        ),
    )


def _comparison(payload: Mapping[str, object]) -> ArtifactComparison:
    return ArtifactComparison(
        transition_id=_required_text(payload, "transition_id"),
        comparison_profile=_required_text(payload, "comparison_profile"),
        predecessor_snapshot_date=_optional_date(payload, "predecessor_snapshot_date"),
        successor_snapshot_date=_optional_date(payload, "successor_snapshot_date"),
        predecessor_account=_account(
            _object(payload.get("predecessor_account"), "predecessor account")
        ),
        successor_account=_account(
            _object(payload.get("successor_account"), "successor account")
        ),
        assertions=tuple(
            _assertion(_object(item, "correspondence assertion"))
            for item in _sequence(payload, "assertions")
        ),
    )


def _account(payload: Mapping[str, object]) -> ArtifactAccount:
    values: dict[str, int] = {}
    for name in (
        "total", "observed", "accepted", "candidate", "ambiguous", "unmapped", "blocked", "out_of_scope"
    ):
        value = payload.get(name)
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            raise RegimeValidationError(f"comparison account {name} must be non-negative integer")
        values[name] = value
    return ArtifactAccount(**values)


def _assertion(payload: Mapping[str, object]) -> ArtifactAssertion:
    disposition = _required_text(payload, "disposition")
    allowed = {"observation", "source_explicit", "reviewed", "candidate", "ambiguous", "blocked", "unmapped"}
    if disposition not in allowed:
        raise RegimeValidationError(f"unknown correspondence disposition {disposition!r}")
    evidence_refs = _text_tuple(payload, "evidence_refs")
    if disposition in {"source_explicit", "reviewed"} and not evidence_refs:
        raise RegimeValidationError("accepted correspondence requires evidence refs")
    ranking = _optional_score(payload, "ranking_score")
    claim_raw = payload.get("claim")
    predecessors = tuple(
        _component(_object(item, "predecessor component"))
        for item in _sequence(payload, "predecessor_components")
    )
    successors = tuple(
        _component(_object(item, "successor component"))
        for item in _sequence(payload, "successor_components")
    )
    if not predecessors and not successors:
        raise RegimeValidationError("correspondence assertion requires a component endpoint")
    return ArtifactAssertion(
        assertion_id=_required_text(payload, "assertion_id"),
        predecessor_components=predecessors,
        successor_components=successors,
        claim_axis=_enum(
            RelationAxis, _required_text(payload, "claim_axis"), "correspondence claim axis"
        ),
        relation_kind=_required_text(payload, "relation_kind"),
        disposition=disposition,
        basis_records=tuple(
            _basis(_object(item, "correspondence basis"))
            for item in _sequence(payload, "basis_records")
        ),
        evidence_refs=evidence_refs,
        ranking_score=ranking,
        claim=None if claim_raw is None else _claim(_object(claim_raw, "assertion claim")),
    )


def _component(payload: Mapping[str, object]) -> ArtifactComponent:
    return ArtifactComponent(
        work_id=_required_text(payload, "work_id"),
        address=_required_text(payload, "address"),
        snapshot_date=_optional_date(payload, "snapshot_date"),
    )


def _basis(payload: Mapping[str, object]) -> ArtifactBasis:
    return ArtifactBasis(
        kind=_required_text(payload, "kind"),
        value=_text(payload, "value"),
        score=_optional_score(payload, "score"),
    )


def _optional_score(payload: Mapping[str, object], key: str) -> float | None:
    value = payload.get(key)
    if value is None:
        return None
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise RegimeValidationError(f"regime artifact {key} must be numeric or None")
    score = float(value)
    if not 0.0 <= score <= 1.0:
        raise RegimeValidationError(f"regime artifact {key} must be in [0, 1]")
    return score


def _effect(payload: Mapping[str, object]) -> ArtifactEffect:
    disposition = _enum(
        TransitionDisposition, _required_text(payload, "disposition"), "effect disposition"
    )
    witnesses = _text_tuple(payload, "witness_ids")
    if disposition.authoritative and not witnesses:
        raise RegimeValidationError("authoritative regime effect requires a witness")
    valid_from = _required_date(payload, "valid_from")
    effective_until = _optional_date(payload, "effective_until")
    if effective_until is not None and effective_until <= valid_from:
        raise RegimeValidationError("regime effect interval must be increasing")
    return ArtifactEffect(
        effect_id=_required_text(payload, "effect_id"),
        transition_id=_required_text(payload, "transition_id"),
        effect=_enum(
            FamilyTransitionEffect,
            _required_text(payload, "effect"),
            "transition effect kind",
        ),
        source_subjects=tuple(
            _subject(_object(item, "source subject"))
            for item in _sequence(payload, "source_subjects")
        ),
        target_subjects=tuple(
            _subject(_object(item, "target subject"))
            for item in _sequence(payload, "target_subjects")
        ),
        valid_from=valid_from,
        effective_until=effective_until,
        disposition=disposition,
        rule_id=_required_text(payload, "rule_id"),
        witness_ids=witnesses,
        claim=_claim(_object(payload.get("claim"), "effect claim")),
        scope=_text(payload, "scope"),
    )


def _subject(payload: Mapping[str, object]) -> ArtifactSubject:
    return ArtifactSubject(
        work_id=_required_text(payload, "work_id"),
        role=_required_text(payload, "role"),
        address=_optional_text(payload, "address"),
    )


def _claim(payload: Mapping[str, object]) -> ArtifactClaim:
    maximum = _enum(
        RelationAxis, _required_text(payload, "maximum_axis"), "claim maximum axis"
    )
    excluded = tuple(
        _enum(RelationAxis, value, "claim excluded axis")
        for value in _text_tuple(payload, "excluded_axes")
    )
    if maximum in excluded:
        raise RegimeValidationError("claim maximum axis cannot also be excluded")
    return ArtifactClaim(maximum_axis=maximum, excluded_axes=excluded)


def _residual(payload: Mapping[str, object]) -> ArtifactResidual:
    return ArtifactResidual(
        code=_required_text(payload, "code"), detail=_required_text(payload, "detail")
    )


def _object(value: object, label: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping) or any(not isinstance(key, str) for key in value):
        raise RegimeValidationError(f"{label} must be an object with text keys")
    return cast(Mapping[str, object], value)


def _sequence(payload: Mapping[str, object], key: str) -> Sequence[object]:
    value = payload.get(key)
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes, bytearray)):
        raise RegimeValidationError(f"regime artifact {key} must be an array")
    return value


def _text(payload: Mapping[str, object], key: str) -> str:
    value = payload.get(key)
    if not isinstance(value, str):
        raise RegimeValidationError(f"regime artifact {key} must be text")
    return value


def _required_text(payload: Mapping[str, object], key: str) -> str:
    value = _text(payload, key)
    if not value.strip():
        raise RegimeValidationError(f"regime artifact {key} must be non-empty")
    return value


def _optional_text(payload: Mapping[str, object], key: str) -> str | None:
    value = payload.get(key)
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise RegimeValidationError(f"regime artifact {key} must be non-empty text or None")
    return value


def _text_tuple(payload: Mapping[str, object], key: str) -> tuple[str, ...]:
    values = _sequence(payload, key)
    if any(not isinstance(value, str) or not value.strip() for value in values):
        raise RegimeValidationError(f"regime artifact {key} entries must be non-empty text")
    return tuple(value for value in values if isinstance(value, str))


def _required_date(payload: Mapping[str, object], key: str) -> dt.date:
    value = _required_text(payload, key)
    try:
        return dt.date.fromisoformat(value)
    except ValueError as exc:
        raise RegimeValidationError(f"regime artifact {key} must be an ISO date") from exc


def _optional_date(payload: Mapping[str, object], key: str) -> dt.date | None:
    value = payload.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise RegimeValidationError(f"regime artifact {key} must be an ISO date or None")
    try:
        return dt.date.fromisoformat(value)
    except ValueError as exc:
        raise RegimeValidationError(f"regime artifact {key} must be an ISO date or None") from exc


_EnumT = TypeVar("_EnumT")


def _enum(enum_type: type[_EnumT], value: str, label: str) -> _EnumT:
    try:
        return enum_type(value)
    except ValueError as exc:
        raise RegimeValidationError(f"unknown {label} {value!r}") from exc


def _reject_cycles(transitions: tuple[ArtifactTransition, ...]) -> None:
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


__all__ = [
    "ArtifactEffect",
    "ArtifactAssertion",
    "ArtifactComparison",
    "ArtifactSubject",
    "ArtifactTransition",
    "ArtifactWork",
    "REGIME_GRAPH_SCHEMA",
    "RegimeArtifactGraph",
    "read_regime_artifact",
]
