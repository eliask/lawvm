"""Lower source-proved Polish Constitutional Tribunal effects.

The TK parser owns the Polish judgment language.  This adapter only accepts a
dated, typed loss-of-force carrier and caller-supplied execution scope.  A
delayed or otherwise unresolved judgment remains a residual; no date is
derived from a publication date, metadata candidate, or raw judgment prose.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from lawvm.core.ir import LegalAddress
from lawvm.core.provenance import OperationSource
from lawvm.core.temporal import TemporalEvent, TemporalOperationSelector, TemporalScope
from lawvm.poland.constitutional_effects import (
    PLConstitutionalEffect,
    PLConstitutionalEffectKind,
)
from lawvm.substrate.canonical_json import JsonValue


POLAND_CONSTITUTIONAL_LOWERING_SCHEMA = "lawvm.poland.constitutional_lowering.v1"


class PLConstitutionalLoweringDisposition(StrEnum):
    LOWERED = "lowered"
    RESIDUAL = "typed_residual"


@dataclass(frozen=True, slots=True)
class PLConstitutionalResolutionWitness:
    """An adjudicated authoritative date for a delayed TK effect."""

    judgment_id: str
    loss_of_force_date: str
    authority_locator: str
    witness_sha256: str
    witness_text: str
    rule_id: str = "POLAND.CONSTITUTIONAL.RESOLUTION.WITNESSED"
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        for name, value in (
            ("judgment_id", self.judgment_id),
            ("loss_of_force_date", self.loss_of_force_date),
            ("authority_locator", self.authority_locator),
            ("witness_sha256", self.witness_sha256),
            ("witness_text", self.witness_text),
            ("rule_id", self.rule_id),
        ):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"PLConstitutionalResolutionWitness.{name} is required")
        if len(self.witness_sha256) != 64 or any(
            character not in "0123456789abcdef" for character in self.witness_sha256
        ):
            raise ValueError("PLConstitutionalResolutionWitness.witness_sha256 must be lowercase hex")
        try:
            parsed = date.fromisoformat(self.loss_of_force_date)
        except ValueError as exc:
            raise ValueError(
                "POLAND.CONSTITUTIONAL.RESOLUTION.DATE_INVALID: loss_of_force_date must be YYYY-MM-DD"
            ) from exc
        if parsed.isoformat() != self.loss_of_force_date:
            raise ValueError(
                "POLAND.CONSTITUTIONAL.RESOLUTION.DATE_INVALID: loss_of_force_date must be YYYY-MM-DD"
            )
        object.__setattr__(self, "witness_text", self.witness_text[:400])
        if self.replay_authorized:
            raise ValueError("constitutional resolution witnesses cannot authorize replay")

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.constitutional_resolution_witness.v1",
            "judgment_id": self.judgment_id,
            "loss_of_force_date": self.loss_of_force_date,
            "authority_locator": self.authority_locator,
            "witness_sha256": self.witness_sha256,
            "witness_text": self.witness_text,
            "rule_id": self.rule_id,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLConstitutionalLoweringResidual:
    source_text: str
    rule_id: str
    reason: str

    def __post_init__(self) -> None:
        if not self.source_text or not self.rule_id or not self.reason:
            raise ValueError("constitutional lowering residual fields are required")
        object.__setattr__(self, "source_text", self.source_text[:400])
        object.__setattr__(self, "reason", self.reason[:400])

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.constitutional_lowering_residual.v1",
            "source_text": self.source_text,
            "rule_id": self.rule_id,
            "reason": self.reason,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLConstitutionalLoweringResult:
    disposition: PLConstitutionalLoweringDisposition
    event: TemporalEvent | None = None
    residual: PLConstitutionalLoweringResidual | None = None
    resolution_witness: PLConstitutionalResolutionWitness | None = None

    def __post_init__(self) -> None:
        if (self.event is None) == (self.residual is None):
            raise ValueError("constitutional lowering result must carry exactly one outcome")
        if self.resolution_witness is not None and not isinstance(
            self.resolution_witness,
            PLConstitutionalResolutionWitness,
        ):
            raise TypeError("resolution_witness must be PLConstitutionalResolutionWitness or None")
        if self.event is None and self.resolution_witness is not None:
            raise ValueError("a resolution witness may accompany only a lowered event")
        expected = (
            PLConstitutionalLoweringDisposition.LOWERED
            if self.event is not None
            else PLConstitutionalLoweringDisposition.RESIDUAL
        )
        if self.disposition is not expected:
            raise ValueError("constitutional lowering disposition does not match its carrier")

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": POLAND_CONSTITUTIONAL_LOWERING_SCHEMA,
            "disposition": self.disposition.value,
            "event_id": self.event.event_id if self.event is not None else "",
            "event_kind": self.event.kind if self.event is not None else "",
            "effective": self.event.effective if self.event is not None else "",
            "expires": self.event.expires if self.event is not None else "",
            "resolution_witness": (
                self.resolution_witness.to_jsonable()
                if self.resolution_witness is not None
                else None
            ),
            "residual": self.residual.to_jsonable() if self.residual is not None else None,
            "replay_authorized": False,
        }


def _residual(
    effect: PLConstitutionalEffect,
    *,
    rule_id: str,
    reason: str,
) -> PLConstitutionalLoweringResult:
    return PLConstitutionalLoweringResult(
        disposition=PLConstitutionalLoweringDisposition.RESIDUAL,
        residual=PLConstitutionalLoweringResidual(
            source_text=effect.source_text,
            rule_id=rule_id,
            reason=f"{reason}; source={effect.source_text[:400]!r}",
        ),
    )


def lower_poland_constitutional_effect_event(
    effect: PLConstitutionalEffect,
    *,
    event_id: str,
    exact_addresses: tuple[LegalAddress, ...] = (),
    address_prefixes: tuple[LegalAddress, ...] = (),
    operation_id: str = "",
    group_id: str = "",
    enacted_date: str = "",
    resolution_witness: PLConstitutionalResolutionWitness | None = None,
) -> PLConstitutionalLoweringResult:
    """Lower a dated TK loss-of-force effect into a core expiry event.

    The target work and judgment publication are already typed on ``effect``.
    Scope is deliberately separate: a ``PLTargetRef`` from judgment prose is
    not converted here, so callers must provide exact LegalAddress records or
    an exact operation/group selector from the replay lane.  Delayed effects
    additionally require a caller-supplied, hash-bound resolution witness;
    this function never derives a date from the delay wording.
    """

    if not isinstance(effect, PLConstitutionalEffect):
        raise TypeError("lower_poland_constitutional_effect_event expects PLConstitutionalEffect")
    if resolution_witness is not None and not isinstance(
        resolution_witness,
        PLConstitutionalResolutionWitness,
    ):
        raise TypeError("resolution_witness must be PLConstitutionalResolutionWitness or None")
    if not event_id.strip():
        raise ValueError("event_id is required")
    if operation_id and group_id:
        raise ValueError("operation_id and group_id are mutually exclusive")
    if not any((exact_addresses, address_prefixes, operation_id, group_id)):
        return _residual(
            effect,
            rule_id="POLAND.CONSTITUTIONAL.LOWER.EXPLICIT_SCOPE_REQUIRED",
            reason="TK lowering requires exact addresses, an operation, or an operation group",
        )
    if effect.decision_kind not in {
        PLConstitutionalEffectKind.LOSS_OF_FORCE,
        PLConstitutionalEffectKind.SCOPE_LIMITED,
    } and resolution_witness is None:
        return _residual(
            effect,
            rule_id="POLAND.CONSTITUTIONAL.LOWER.DELAYED_OR_PENDING",
            reason="delayed or pending TK effects require an authoritative resolution witness",
        )
    if resolution_witness is not None and resolution_witness.judgment_id != effect.judgment_id:
        return _residual(
            effect,
            rule_id="POLAND.CONSTITUTIONAL.LOWER.RESOLUTION_ID_MISMATCH",
            reason=(
                "resolution witness judgment id does not match the typed TK effect "
                f"({resolution_witness.judgment_id!r} != {effect.judgment_id!r})"
            ),
        )
    loss_date_text = (
        resolution_witness.loss_of_force_date
        if resolution_witness is not None
        else effect.loss_of_force_date
    )
    try:
        loss_date = date.fromisoformat(loss_date_text).isoformat()
    except ValueError as exc:
        return _residual(
            effect,
            rule_id="POLAND.CONSTITUTIONAL.LOWER.DATE_INVALID",
            reason=str(exc),
        )

    target_operation = (
        TemporalOperationSelector(
            source_statute=effect.publication_id,
            operation_id=operation_id,
        )
        if operation_id
        else None
    )
    event = TemporalEvent(
        event_id=event_id,
        kind="expire",
        scope=TemporalScope(
            target_statute=effect.target_work_id,
            exact_addresses=exact_addresses,
            address_prefixes=address_prefixes,
        ),
        expires=loss_date,
        source=OperationSource(
            statute_id=effect.publication_id,
            enacted=enacted_date,
            effective=loss_date,
            expires=loss_date,
            raw_text=effect.source_text,
        ),
        group_id=group_id or None,
        derived_from_effect_intent=effect.rule_id,
        target_operation=target_operation,
    )
    return PLConstitutionalLoweringResult(
        disposition=PLConstitutionalLoweringDisposition.LOWERED,
        event=event,
        resolution_witness=resolution_witness,
    )


__all__ = [
    "PLConstitutionalLoweringDisposition",
    "PLConstitutionalLoweringResidual",
    "PLConstitutionalLoweringResult",
    "PLConstitutionalResolutionWitness",
    "POLAND_CONSTITUTIONAL_LOWERING_SCHEMA",
    "lower_poland_constitutional_effect_event",
]
