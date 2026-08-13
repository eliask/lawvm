"""Lower proved Polish commencement rules into the shared temporal waist.

The parser in :mod:`lawvm.poland.commencement` owns Polish surface meaning.
This module performs only the typed conversion into a core ``TemporalEvent``;
it never derives a date from metadata or from an unparsed source clause.
Publication-relative rules therefore require an explicit publication date, and
external-event rules remain pending ``ActivationRule`` conditions.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from enum import StrEnum

from lawvm.core.ir import LegalAddress
from lawvm.core.provenance import OperationSource
from lawvm.core.temporal import (
    ActivationRule,
    FIXED_DATE_KIND,
    PENDING_CONDITION_KIND,
    TemporalEvent,
    TemporalOperationSelector,
    TemporalScope,
)
from lawvm.poland.commencement import (
    PLCommencementKind,
    PLCommencementRule,
    resolve_publication_relative_date,
)
from lawvm.poland.temporal_effects import (
    PLExpiryBoundary,
    PLTemporalEffect,
    PLTemporalEffectKind,
)
from lawvm.substrate.canonical_json import JsonValue


POLAND_TEMPORAL_LOWERING_SCHEMA = "lawvm.poland.temporal_lowering.v1"


class PLTemporalLoweringDisposition(StrEnum):
    LOWERED = "lowered"
    RESIDUAL = "typed_residual"


class PLTemporalEffectLoweringDisposition(StrEnum):
    LOWERED = "lowered"
    RESIDUAL = "typed_residual"


@dataclass(frozen=True, slots=True)
class PLTemporalLoweringResidual:
    source_text: str
    rule_id: str
    reason: str

    def __post_init__(self) -> None:
        if not self.source_text or not self.rule_id or not self.reason:
            raise ValueError("temporal lowering residual fields are required")
        object.__setattr__(self, "source_text", self.source_text[:400])
        object.__setattr__(self, "reason", self.reason[:400])

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.temporal_lowering_residual.v1",
            "source_text": self.source_text,
            "rule_id": self.rule_id,
            "reason": self.reason,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLTemporalLoweringResult:
    disposition: PLTemporalLoweringDisposition
    event: TemporalEvent | None = None
    residual: PLTemporalLoweringResidual | None = None

    def __post_init__(self) -> None:
        if (self.event is None) == (self.residual is None):
            raise ValueError("temporal lowering result must carry exactly one outcome")
        expected = (
            PLTemporalLoweringDisposition.LOWERED
            if self.event is not None
            else PLTemporalLoweringDisposition.RESIDUAL
        )
        if self.disposition is not expected:
            raise ValueError("temporal lowering disposition does not match its carrier")

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": POLAND_TEMPORAL_LOWERING_SCHEMA,
            "disposition": self.disposition.value,
            "event_id": self.event.event_id if self.event is not None else "",
            "event_kind": self.event.kind if self.event is not None else "",
            "effective": self.event.effective if self.event is not None else "",
            "residual": self.residual.to_jsonable() if self.residual is not None else None,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLTemporalEffectLoweringResidual:
    source_text: str
    rule_id: str
    reason: str

    def __post_init__(self) -> None:
        if not self.source_text or not self.rule_id or not self.reason:
            raise ValueError("temporal-effect lowering residual fields are required")
        object.__setattr__(self, "source_text", self.source_text[:400])
        object.__setattr__(self, "reason", self.reason[:400])

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.temporal_effect_lowering_residual.v1",
            "source_text": self.source_text,
            "rule_id": self.rule_id,
            "reason": self.reason,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLTemporalEffectLoweringResult:
    disposition: PLTemporalEffectLoweringDisposition
    events: tuple[TemporalEvent, ...] = ()
    residual: PLTemporalEffectLoweringResidual | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "events", tuple(self.events))
        if (bool(self.events)) == (self.residual is not None):
            raise ValueError("temporal-effect lowering result must carry exactly one outcome")
        expected = (
            PLTemporalEffectLoweringDisposition.LOWERED
            if self.events
            else PLTemporalEffectLoweringDisposition.RESIDUAL
        )
        if self.disposition is not expected:
            raise ValueError("temporal-effect lowering disposition does not match its carrier")

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.temporal_effect_lowering.v1",
            "disposition": self.disposition.value,
            "event_ids": [event.event_id for event in self.events],
            "event_kinds": [event.kind for event in self.events],
            "residual": self.residual.to_jsonable() if self.residual is not None else None,
            "replay_authorized": False,
        }


def _residual(rule: PLCommencementRule, *, rule_id: str, reason: str) -> PLTemporalLoweringResult:
    return PLTemporalLoweringResult(
        disposition=PLTemporalLoweringDisposition.RESIDUAL,
        residual=PLTemporalLoweringResidual(
            source_text=rule.source_text,
            rule_id=rule_id,
            reason=f"{reason}; source={rule.source_text[:400]!r}",
        ),
    )


def _effect_residual(
    effect: PLTemporalEffect,
    *,
    rule_id: str,
    reason: str,
) -> PLTemporalEffectLoweringResult:
    return PLTemporalEffectLoweringResult(
        disposition=PLTemporalEffectLoweringDisposition.RESIDUAL,
        residual=PLTemporalEffectLoweringResidual(
            source_text=effect.source_text,
            rule_id=rule_id,
            reason=f"{reason}; source={effect.source_text[:400]!r}",
        ),
    )


def _next_day(value: str) -> str:
    return (date.fromisoformat(value) + timedelta(days=1)).isoformat()


def lower_poland_temporal_effect_events(
    effect: PLTemporalEffect,
    *,
    source_work_id: str,
    event_id: str,
    target_statute: str = "",
    exact_addresses: tuple[LegalAddress, ...] = (),
    address_prefixes: tuple[LegalAddress, ...] = (),
    operation_id: str = "",
    group_id: str = "",
    enacted_date: str = "",
) -> PLTemporalEffectLoweringResult:
    """Lower proved advanced temporal evidence into core event carriers.

    Only source-owned shapes with explicit endpoint semantics are lowered.
    Savings/transition clauses remain residual because this adapter has no
    typed applicability/transition carrier and must not invent one.
    Temporary intervals emit a commencement plus an expiry event; the Polish
    ``do dnia`` endpoint is represented as an exclusive next-day cutoff for
    the core timeline.  The operation/group selector and addresses are
    caller-supplied; this function never derives legal scope from prose.
    """

    if not isinstance(effect, PLTemporalEffect):
        raise TypeError("lower_poland_temporal_effect_events expects PLTemporalEffect")
    if not source_work_id.strip() or not event_id.strip():
        raise ValueError("source_work_id and event_id are required")
    if operation_id and group_id:
        raise ValueError("operation_id and group_id are mutually exclusive")
    if not any((operation_id, group_id, exact_addresses, address_prefixes)):
        return _effect_residual(
            effect,
            rule_id="POLAND.TEMPORAL_EFFECT.LOWER.EXPLICIT_SCOPE_REQUIRED",
            reason="advanced temporal lowering requires an explicit operation, group, or address scope",
        )
    if effect.kind is PLTemporalEffectKind.SAVINGS_TRANSITION:
        return _effect_residual(
            effect,
            rule_id="POLAND.TEMPORAL_EFFECT.LOWER.SAVINGS_REQUIRES_TRANSITION_CARRIER",
            reason="savings/transition formula has no typed applicability and transition carrier",
        )

    try:
        start_date = date.fromisoformat(effect.start_date)
        if effect.kind is PLTemporalEffectKind.TEMPORARY_INTERVAL:
            end_date = date.fromisoformat(effect.end_date)
            if end_date <= start_date:
                return _effect_residual(
                    effect,
                    rule_id="POLAND.TEMPORAL_EFFECT.LOWER.INTERVAL_ORDER",
                    reason="temporary interval end must be after its start",
                )
        else:
            end_date = None
    except ValueError as exc:
        return _effect_residual(
            effect,
            rule_id="POLAND.TEMPORAL_EFFECT.LOWER.DATE_INVALID",
            reason=str(exc),
        )

    target_operation = (
        TemporalOperationSelector(source_statute=source_work_id, operation_id=operation_id)
        if operation_id
        else None
    )
    scope = TemporalScope(
        target_statute=target_statute or source_work_id,
        exact_addresses=exact_addresses,
        address_prefixes=address_prefixes,
    )
    source = OperationSource(
        statute_id=source_work_id,
        enacted=enacted_date,
        effective=effect.start_date,
        expires=(
            _next_day(effect.end_date)
            if effect.kind is PLTemporalEffectKind.TEMPORARY_INTERVAL
            else ""
        ),
        raw_text=effect.source_text,
    )
    activation = ActivationRule(
        kind=FIXED_DATE_KIND,
        effective_date=effect.start_date,
        raw_text=effect.source_text,
    )
    if effect.kind is PLTemporalEffectKind.RETROACTIVE_FORCE:
        event = TemporalEvent(
            event_id=event_id,
            kind="commence",
            scope=scope,
            effective=effect.start_date,
            source=source,
            activation_rule=activation,
            group_id=group_id or None,
            derived_from_effect_intent=effect.rule_id,
            target_operation=target_operation,
        )
        return PLTemporalEffectLoweringResult(
            disposition=PLTemporalEffectLoweringDisposition.LOWERED,
            events=(event,),
        )
    if effect.kind is PLTemporalEffectKind.EXPIRY:
        if effect.expiry_boundary is None:
            return _effect_residual(
                effect,
                rule_id="POLAND.TEMPORAL_EFFECT.LOWER.ENDPOINT_UNOWNED",
                reason="expiry endpoint semantics are not typed",
            )
        expires = (
            effect.start_date
            if effect.expiry_boundary is PLExpiryBoundary.ON_DATE
            else _next_day(effect.start_date)
        )
        event = TemporalEvent(
            event_id=event_id,
            kind="expire",
            scope=scope,
            expires=expires,
            source=source,
            group_id=group_id or None,
            derived_from_effect_intent=effect.rule_id,
            target_operation=target_operation,
        )
        return PLTemporalEffectLoweringResult(
            disposition=PLTemporalEffectLoweringDisposition.LOWERED,
            events=(event,),
        )
    if effect.kind is PLTemporalEffectKind.TEMPORARY_INTERVAL:
        if end_date is None:
            raise AssertionError("temporary interval date validation lost end date")
        expires = _next_day(effect.end_date)
        commence = TemporalEvent(
            event_id=f"{event_id}:commence",
            kind="commence",
            scope=scope,
            effective=effect.start_date,
            source=source,
            activation_rule=activation,
            group_id=group_id or None,
            derived_from_effect_intent=effect.rule_id,
            target_operation=target_operation,
        )
        expire = TemporalEvent(
            event_id=f"{event_id}:expire",
            kind="expire",
            scope=scope,
            expires=expires,
            source=source,
            group_id=group_id or None,
            derived_from_effect_intent=effect.rule_id,
            target_operation=target_operation,
        )
        return PLTemporalEffectLoweringResult(
            disposition=PLTemporalEffectLoweringDisposition.LOWERED,
            events=(commence, expire),
        )
    return _effect_residual(
        effect,
        rule_id="POLAND.TEMPORAL_EFFECT.LOWER.UNSUPPORTED_KIND",
        reason=f"unsupported advanced temporal effect kind {effect.kind.value!r}",
    )


def lower_poland_commencement_event(
    rule: PLCommencementRule,
    *,
    source_work_id: str,
    event_id: str,
    publication_date: str = "",
    enacted_date: str = "",
    target_statute: str = "",
    exact_addresses: tuple[LegalAddress, ...] = (),
    address_prefixes: tuple[LegalAddress, ...] = (),
    operation_id: str = "",
    group_id: str = "",
) -> PLTemporalLoweringResult:
    """Lower one source-proved commencement rule into a ``TemporalEvent``.

    ``operation_id`` and ``group_id`` are mutually exclusive binding choices.
    With neither, the event is scope-standalone and can only be consumed by a
    later timeline admission step that supplies an exact scope.  This adapter
    does not infer addresses from labels or from rendered text.
    """

    if not isinstance(rule, PLCommencementRule):
        raise TypeError("lower_poland_commencement_event expects PLCommencementRule")
    if not source_work_id.strip() or not event_id.strip():
        raise ValueError("source_work_id and event_id are required")
    if operation_id and group_id:
        raise ValueError("operation_id and group_id are mutually exclusive")

    effective = ""
    activation: ActivationRule
    if rule.kind is PLCommencementKind.FIXED_DATE:
        effective = rule.fixed_date
        activation = ActivationRule(
            kind=FIXED_DATE_KIND,
            effective_date=effective,
            raw_text=rule.source_text,
        )
    elif rule.kind in {
        PLCommencementKind.PUBLICATION_DAY,
        PLCommencementKind.PUBLICATION_RELATIVE_DAYS,
        PLCommencementKind.PUBLICATION_RELATIVE_MONTHS,
    }:
        if not publication_date:
            return _residual(
                rule,
                rule_id="POLAND.TEMPORAL.LOWER.PUBLICATION_DATE_REQUIRED",
                reason="publication-relative commencement cannot be resolved without the witnessed publication date",
            )
        try:
            effective = resolve_publication_relative_date(rule, publication_date)
        except (TypeError, ValueError) as exc:
            return _residual(
                rule,
                rule_id="POLAND.TEMPORAL.LOWER.PUBLICATION_DATE_INVALID",
                reason=str(exc),
            )
        activation = ActivationRule(
            kind=FIXED_DATE_KIND,
            effective_date=effective,
            raw_text=rule.source_text,
        )
    elif rule.kind is PLCommencementKind.EXTERNAL_EVENT:
        activation = ActivationRule(
            kind=PENDING_CONDITION_KIND,
            condition_ref=rule.external_event,
            raw_text=rule.source_text,
        )
    else:
        return _residual(
            rule,
            rule_id="POLAND.TEMPORAL.LOWER.UNSUPPORTED_RULE",
            reason=f"commencement kind {rule.kind.value!r} has no admitted temporal lowering",
        )

    source = OperationSource(
        statute_id=source_work_id,
        enacted=enacted_date,
        effective=effective,
        raw_text=rule.source_text,
    )
    target_operation = (
        TemporalOperationSelector(source_statute=source_work_id, operation_id=operation_id)
        if operation_id
        else None
    )
    event = TemporalEvent(
        event_id=event_id,
        kind="commence",
        scope=TemporalScope(
            target_statute=target_statute or source_work_id,
            exact_addresses=exact_addresses,
            address_prefixes=address_prefixes,
        ),
        effective=effective,
        source=source,
        activation_rule=activation,
        group_id=group_id or None,
        derived_from_effect_intent=rule.rule_id,
        target_operation=target_operation,
    )
    return PLTemporalLoweringResult(
        disposition=PLTemporalLoweringDisposition.LOWERED,
        event=event,
    )


__all__ = [
    "PLTemporalEffectLoweringDisposition",
    "PLTemporalEffectLoweringResidual",
    "PLTemporalEffectLoweringResult",
    "PLTemporalLoweringDisposition",
    "PLTemporalLoweringResidual",
    "PLTemporalLoweringResult",
    "POLAND_TEMPORAL_LOWERING_SCHEMA",
    "lower_poland_commencement_event",
    "lower_poland_temporal_effect_events",
]
