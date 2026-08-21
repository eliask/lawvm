"""Typed temporal activation and resolution for legal commencement semantics.

This module introduces the minimal typed temporal activation model specified
in the Pro conditional-enactment architecture review.  The core idea: legal
effect time is rule-valued (not always a plain date), and resolution of
contingent rules is a separate fact layer.

Two primary types:

  ActivationRule  — what kind of commencement rule governs an effect
  ResolutionFact  — whether a contingent rule has been resolved by a later
                    legal instrument, remains unknown, or is certified
                    untriggered by source coverage.

And a derived status type:

  TemporalStatus  — the evaluated temporal status at a point in time

The derivation function ``derive_temporal_status`` computes the status from
the rule + optional resolution + an ``as_of`` date.  The projection function
``project_temporal_status`` handles multi-rule / multi-resolution sets.

These types live in core because they are cross-jurisdiction: any legal system
can have fixed-date, decree-set, or conditional commencement.  Jurisdiction-
specific lowering (e.g. entry-into-force patterns to ActivationRule) belongs
in the respective frontend module.

API tier
--------
Shared kernel.  Stable once landed.  Do not add jurisdiction-specific logic
here.

See also
--------
- ``notes/PRO_ON_CONDITIONAL_ENACTMENT_ETC.md`` — the architecture spec
"""

import datetime as dt
from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import Literal
from collections.abc import Mapping

from lawvm.substrate.canonical_json import JsonValue
from lawvm.contracts import WireValue, to_wire_jsonable
from lawvm.core.frozen_values import (
    FrozenDiagnosticValue,
    FrozenDict,
    require_frozen_diagnostic_mapping,
)
from lawvm.core.ir import LegalAddress
from lawvm.core.provenance import OperationSource

ActivationKind = Literal[
    "immediate",
    "fixed_date",
    "pending_decree",
    "pending_condition",
]

IMMEDIATE_KIND: ActivationKind = "immediate"
FIXED_DATE_KIND: ActivationKind = "fixed_date"
PENDING_DECREE_KIND: ActivationKind = "pending_decree"
PENDING_CONDITION_KIND: ActivationKind = "pending_condition"

TEMPORAL_CARRIER_DATE_RULE_ID = "core.temporal.carrier_date_shape_v1"

def _validate_optional_iso_date(value: str, *, field: str) -> None:
    """Validate a carrier date without turning an absent date into a guess."""
    if not isinstance(value, str):
        raise TypeError(f"{field} must be a string")
    if not value:
        return
    try:
        parsed = dt.date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(
            f"{TEMPORAL_CARRIER_DATE_RULE_ID}: {field} must be an exact YYYY-MM-DD calendar date"
        ) from exc
    if parsed.isoformat() != value:
        raise ValueError(
            f"{TEMPORAL_CARRIER_DATE_RULE_ID}: {field} must be an exact YYYY-MM-DD calendar date"
        )


def _validate_required_iso_date(value: str, *, field: str) -> None:
    _validate_optional_iso_date(value, field=field)
    if not value:
        raise ValueError(
            f"{TEMPORAL_CARRIER_DATE_RULE_ID}: {field} must be a non-empty YYYY-MM-DD date"
        )


@dataclass(frozen=True, slots=True, match_args=False)
class ActivationRule:
    """Typed activation rule for a legal temporal effect."""

    kind: ActivationKind
    effective_date: str = ""
    condition_ref: str = ""
    raw_text: str = ""

    def __post_init__(self) -> None:
        if self.kind not in {
            IMMEDIATE_KIND,
            FIXED_DATE_KIND,
            PENDING_DECREE_KIND,
            PENDING_CONDITION_KIND,
        }:
            raise ValueError(f"ActivationRule.kind must be one of {{'immediate', 'fixed_date', 'pending_decree', 'pending_condition'}}, got {self.kind!r}")
        _validate_optional_iso_date(
            self.effective_date,
            field="ActivationRule.effective_date",
        )
        if self.kind == FIXED_DATE_KIND and not self.effective_date:
            raise ValueError(
                "ActivationRule(kind='fixed_date') requires a non-empty effective_date"
            )
        if self.kind in (IMMEDIATE_KIND, FIXED_DATE_KIND) and self.condition_ref:
            raise ValueError(
                f"ActivationRule(kind={self.kind!r}) should not have a condition_ref"
            )


ResolutionStatus = Literal["resolved", "unresolved", "untriggered_certified", "superseded"]

RESOLVED_STATUS: ResolutionStatus = "resolved"
UNRESOLVED_STATUS: ResolutionStatus = "unresolved"
UNTRIGGERED_CERTIFIED_STATUS: ResolutionStatus = "untriggered_certified"
SUPERSEDED_STATUS: ResolutionStatus = "superseded"

_RESOLUTION_STATUSES = frozenset(
    {
        RESOLVED_STATUS,
        UNRESOLVED_STATUS,
        UNTRIGGERED_CERTIFIED_STATUS,
        SUPERSEDED_STATUS,
    }
)

TriggerCoverageStatus = Literal[
    "complete_no_resolution",
    "complete_with_resolution",
    "incomplete",
    "unknown",
]

TRIGGER_COVERAGE_COMPLETE_NO_RESOLUTION: TriggerCoverageStatus = "complete_no_resolution"
TRIGGER_COVERAGE_COMPLETE_WITH_RESOLUTION: TriggerCoverageStatus = "complete_with_resolution"
TRIGGER_COVERAGE_INCOMPLETE: TriggerCoverageStatus = "incomplete"
TRIGGER_COVERAGE_UNKNOWN: TriggerCoverageStatus = "unknown"

_TRIGGER_COVERAGE_STATUSES = frozenset({
    TRIGGER_COVERAGE_COMPLETE_NO_RESOLUTION,
    TRIGGER_COVERAGE_COMPLETE_WITH_RESOLUTION,
    TRIGGER_COVERAGE_INCOMPLETE,
    TRIGGER_COVERAGE_UNKNOWN,
})


@dataclass(frozen=True, slots=True, match_args=False)
class TriggerCoverage:
    """Epistemic coverage record for contingent trigger source searches."""

    certificate_id: str
    certificate_status: TriggerCoverageStatus
    as_of: str = ""
    activation_rule_ref: str = ""
    source_scope: tuple[str, ...] = ()
    checked_sources: tuple[str, ...] = ()
    missing_sources: tuple[str, ...] = ()
    detail: Mapping[str, FrozenDiagnosticValue] = field(default_factory=FrozenDict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "source_scope", tuple(self.source_scope))
        object.__setattr__(self, "checked_sources", tuple(self.checked_sources))
        object.__setattr__(self, "missing_sources", tuple(self.missing_sources))
        object.__setattr__(
            self,
            "detail",
            require_frozen_diagnostic_mapping(self.detail, path="TriggerCoverage.detail"),
        )
        _validate_optional_iso_date(self.as_of, field="TriggerCoverage.as_of")
        if not self.certificate_id:
            raise ValueError("TriggerCoverage.certificate_id must be non-empty")
        if self.certificate_status not in _TRIGGER_COVERAGE_STATUSES:
            raise ValueError(f"unsupported trigger coverage status: {self.certificate_status!r}")
        if self.certificate_status in {
            TRIGGER_COVERAGE_COMPLETE_NO_RESOLUTION,
            TRIGGER_COVERAGE_COMPLETE_WITH_RESOLUTION,
        }:
            if not self.as_of:
                raise ValueError(
                    f"TriggerCoverage(status={self.certificate_status!r}) requires as_of"
                )
            if not self.checked_sources:
                raise ValueError(
                    f"TriggerCoverage(status={self.certificate_status!r}) requires checked_sources"
                )
        if self.certificate_status == TRIGGER_COVERAGE_INCOMPLETE and not self.missing_sources:
            raise ValueError(
                "TriggerCoverage(status='incomplete') requires missing_sources"
            )

    @property
    def certifies_untriggered(self) -> bool:
        return self.certificate_status == TRIGGER_COVERAGE_COMPLETE_NO_RESOLUTION

    def to_dict(self) -> dict[str, WireValue]:
        return {
            "certificate_id": self.certificate_id,
            "certificate_status": self.certificate_status,
            "as_of": self.as_of,
            "activation_rule_ref": self.activation_rule_ref,
            "source_scope": list(self.source_scope),
            "checked_sources": list(self.checked_sources),
            "missing_sources": list(self.missing_sources),
            "detail": _wire_mapping(self.detail, path="TriggerCoverage.detail"),
        }


@dataclass(frozen=True, slots=True, match_args=False)
class ResolutionFact:
    """Resolution state for a contingent activation rule.

    ``unresolved`` means source coverage does not establish the trigger state.
    ``untriggered_certified`` means checked source coverage establishes that
    the contingent trigger has not happened as of the relevant query horizon.
    """

    resolution_status: ResolutionStatus
    resolved_effective: str = ""
    authority_source: str = ""
    coverage_certificate_id: str = ""

    def __post_init__(self) -> None:
        if self.resolution_status not in _RESOLUTION_STATUSES:
            raise ValueError(
                "ResolutionFact.resolution_status must be one of "
                f"{sorted(_RESOLUTION_STATUSES)!r}"
            )
        _validate_optional_iso_date(
            self.resolved_effective,
            field="ResolutionFact.resolved_effective",
        )
        if self.resolution_status == RESOLVED_STATUS and not self.resolved_effective:
            raise ValueError(
                "ResolutionFact(resolution_status='resolved') requires a non-empty resolved_effective"
            )
        if (
            self.resolution_status == UNTRIGGERED_CERTIFIED_STATUS
            and not self.authority_source
            and not self.coverage_certificate_id
        ):
            raise ValueError(
                "ResolutionFact(resolution_status='untriggered_certified') requires authority_source "
                "or coverage_certificate_id"
            )

    @property
    def is_resolved(self) -> bool:
        return self.resolution_status == RESOLVED_STATUS

    @property
    def is_unresolved(self) -> bool:
        return self.resolution_status == UNRESOLVED_STATUS

    @property
    def is_untriggered_certified(self) -> bool:
        return self.resolution_status == UNTRIGGERED_CERTIFIED_STATUS

    @property
    def is_superseded(self) -> bool:
        return self.resolution_status == SUPERSEDED_STATUS


def _wire_mapping(value: JsonValue, *, path: str) -> dict[str, WireValue]:
    """Project temporal coverage detail through the exact wire waist."""

    encoded = to_wire_jsonable(value, path=path)
    if not isinstance(encoded, dict):
        raise TypeError(f"{path} must encode as a mapping")
    return encoded


# ---------------------------------------------------------------------------
# TemporalStatus — derived evaluation at a point in time
# ---------------------------------------------------------------------------

TemporalStatus = Literal[
    "active",
    "scheduled",
    "pending_external_resolution",
    "inactive",
]


# ---------------------------------------------------------------------------
# Derivation logic
# ---------------------------------------------------------------------------


def derive_temporal_status(
    rule: ActivationRule,
    resolution: ResolutionFact | None,
    as_of: str,
) -> TemporalStatus:
    """Derive the temporal status of an effect at ``as_of`` from its activation rule.

    Parameters
    ----------
    rule
        The activation rule governing this effect.
    resolution
        Optional resolution fact for contingent rules.  Ignored for
        ``"immediate"`` and ``"fixed_date"`` kinds.
    as_of
        ISO-8601 date string for the evaluation point.

    Returns
    -------
    TemporalStatus
        One of ``"active"``, ``"scheduled"``,
        ``"pending_external_resolution"``, ``"inactive"``.
    """
    _validate_required_iso_date(as_of, field="derive_temporal_status.as_of")
    if rule.kind == IMMEDIATE_KIND:
        return "active"

    if rule.kind == FIXED_DATE_KIND:
        # Compare lexicographically — ISO dates sort correctly
        if rule.effective_date <= as_of:
            return "active"
        return "scheduled"

    # Contingent kinds: pending_decree, pending_condition
    if resolution is None:
        return "pending_external_resolution"

    if resolution.is_superseded:
        return "inactive"

    if resolution.is_unresolved:
        return "pending_external_resolution"

    if resolution.is_untriggered_certified:
        return "inactive"

    # resolved
    if resolution.resolved_effective <= as_of:
        return "active"
    return "scheduled"


# ---------------------------------------------------------------------------
# Projection over multiple rules
# ---------------------------------------------------------------------------


def project_temporal_status(
    activation_rules: list[ActivationRule],
    resolution_facts: list[ResolutionFact],
    as_of: str,
) -> TemporalStatus:
    """Project the overall temporal status from multiple activation rules.

    When multiple rules exist (e.g. stacked amendments with different
    commencement conditions), the projection is conservative:

    - If any rule is ``"pending_external_resolution"``, the overall status
      is ``"pending_external_resolution"`` (uncertainty dominates).
    - Otherwise, if any rule is ``"active"``, the overall is ``"active"``.
    - Otherwise, if any rule is ``"scheduled"``, the overall is ``"scheduled"``.
    - Otherwise ``"inactive"``.

    The ``resolution_facts`` list is matched positionally to
    ``activation_rules``: ``resolution_facts[i]`` resolves
    ``activation_rules[i]``.  If the resolution list is shorter, missing
    entries are treated as ``None`` (no resolution).

    Parameters
    ----------
    activation_rules
        One or more activation rules for the effect(s).
    resolution_facts
        Resolution facts, positionally matched.  May be shorter than
        ``activation_rules``.
    as_of
        ISO-8601 date for evaluation.

    Returns
    -------
    TemporalStatus
        Conservative projection across all rules.
    """
    _validate_required_iso_date(as_of, field="project_temporal_status.as_of")
    if not activation_rules:
        return "inactive"

    statuses: list[TemporalStatus] = []
    for i, rule in enumerate(activation_rules):
        res = resolution_facts[i] if i < len(resolution_facts) else None
        statuses.append(derive_temporal_status(rule, res, as_of))

    # Uncertainty dominates
    if "pending_external_resolution" in statuses:
        return "pending_external_resolution"
    if "active" in statuses:
        return "active"
    if "scheduled" in statuses:
        return "scheduled"
    return "inactive"


@dataclass(frozen=True, slots=True, match_args=False)
class TemporalScope:
    """Operational scope for a temporal event.

    This is the adopted long-term temporal scope carrier. Some producer lanes
    may populate temporal fields at the boundary, but core does not treat
    them as a second authority surface.
    """

    target_statute: str = ""
    exact_addresses: tuple["LegalAddress", ...] = ()
    address_prefixes: tuple["LegalAddress", ...] = ()
    predicates: tuple[JsonValue, ...] = ()
    include_future_descendants: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "exact_addresses", tuple(self.exact_addresses))
        object.__setattr__(self, "address_prefixes", tuple(self.address_prefixes))
        object.__setattr__(self, "predicates", tuple(self.predicates))
        if not isinstance(self.target_statute, str):
            raise ValueError("TemporalScope.target_statute must be a string")
        if not all(isinstance(address, LegalAddress) for address in self.exact_addresses):
            raise ValueError("TemporalScope.exact_addresses must contain LegalAddress records")
        if not all(isinstance(address, LegalAddress) for address in self.address_prefixes):
            raise ValueError("TemporalScope.address_prefixes must contain LegalAddress records")
        if not isinstance(self.include_future_descendants, bool):
            raise ValueError("TemporalScope.include_future_descendants must be a boolean")


@dataclass(frozen=True, slots=True, match_args=False)
class TemporalOperationSelector:
    """Exact operation identity selected by a cross-effect temporal rewrite."""

    source_statute: str
    operation_id: str
    supersedes_group_id: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.source_statute, str) or not self.source_statute.strip():
            raise ValueError(
                "TemporalOperationSelector.source_statute must be non-empty"
            )
        if not isinstance(self.operation_id, str) or not self.operation_id.strip():
            raise ValueError(
                "TemporalOperationSelector.operation_id must be non-empty"
            )
        if not isinstance(self.supersedes_group_id, str):
            raise ValueError(
                "TemporalOperationSelector.supersedes_group_id must be a string"
            )


TemporalEventKind = Literal[
    "commence",
    "expire",
    "suspend",
    "revive",
    "set_applicability",
]


class TemporalEventBindingMode(StrEnum):
    """How a temporal event is allowed to acquire execution scope.

    A mode omitted by older producers is canonicalized once from carrier
    shape during construction: an exact selector wins, otherwise a non-empty
    group binds to operations in that group, and a carrier with neither is an
    explicit scope-standalone event. Selection failure never changes this
    mode.
    """

    EXACT_OPERATION = "exact_operation"
    OPERATION_GROUP = "operation_group"
    SCOPE_STANDALONE = "scope_standalone"


@dataclass(frozen=True, slots=True, match_args=False)
class TemporalEvent:
    """Operational temporal carrier for executable timeline/PIT selection."""

    event_id: str
    kind: TemporalEventKind
    scope: TemporalScope
    effective: str = ""
    expires: str = ""
    source: OperationSource | None = None
    activation_rule: ActivationRule | None = None
    group_id: str | None = None
    derived_from_effect_intent: str | None = None
    target_operation: TemporalOperationSelector | None = None
    binding_mode: TemporalEventBindingMode | None = None

    def __post_init__(self) -> None:
        if not self.event_id:
            raise ValueError("TemporalEvent.event_id must be non-empty")
        if self.kind not in {"commence", "expire", "suspend", "revive", "set_applicability"}:
            raise ValueError(f"unsupported TemporalEvent.kind: {self.kind!r}")
        if not isinstance(self.scope, TemporalScope):
            raise ValueError("TemporalEvent.scope must be a TemporalScope")
        if not isinstance(self.effective, str):
            raise ValueError("TemporalEvent.effective must be a string")
        if not isinstance(self.expires, str):
            raise ValueError("TemporalEvent.expires must be a string")
        if self.source is not None and not isinstance(self.source, OperationSource):
            raise ValueError("TemporalEvent.source must be an OperationSource when provided")
        if self.activation_rule is not None and not isinstance(self.activation_rule, ActivationRule):
            raise ValueError("TemporalEvent.activation_rule must be an ActivationRule when provided")
        if self.group_id is not None and not isinstance(self.group_id, str):
            raise ValueError("TemporalEvent.group_id must be a string when provided")
        if self.derived_from_effect_intent is not None and not isinstance(
            self.derived_from_effect_intent,
            str,
        ):
            raise ValueError(
                "TemporalEvent.derived_from_effect_intent must be a string when provided"
            )
        if self.target_operation is not None and not isinstance(
            self.target_operation,
            TemporalOperationSelector,
        ):
            raise ValueError(
                "TemporalEvent.target_operation must be a "
                "TemporalOperationSelector when provided"
            )
        binding_mode = self.binding_mode
        if binding_mode is None:
            if self.target_operation is not None:
                binding_mode = TemporalEventBindingMode.EXACT_OPERATION
            elif self.group_id:
                binding_mode = TemporalEventBindingMode.OPERATION_GROUP
            else:
                binding_mode = TemporalEventBindingMode.SCOPE_STANDALONE
        elif not isinstance(binding_mode, TemporalEventBindingMode):
            raise ValueError(
                "TemporalEvent.binding_mode must be a "
                "TemporalEventBindingMode when provided"
            )
        object.__setattr__(self, "binding_mode", binding_mode)
        if (
            binding_mode is TemporalEventBindingMode.EXACT_OPERATION
            and self.target_operation is None
        ):
            raise ValueError(
                "TemporalEvent exact_operation binding requires target_operation"
            )
        if binding_mode is TemporalEventBindingMode.OPERATION_GROUP:
            if not self.group_id:
                raise ValueError(
                    "TemporalEvent operation_group binding requires non-empty group_id"
                )
            if self.target_operation is not None:
                raise ValueError(
                    "TemporalEvent operation_group binding cannot carry "
                    "target_operation"
                )
        if (
            binding_mode is TemporalEventBindingMode.SCOPE_STANDALONE
            and self.target_operation is not None
        ):
            raise ValueError(
                "TemporalEvent scope_standalone binding cannot carry "
                "target_operation"
            )

    def with_fields(self, **changes: object) -> "TemporalEvent":
        """Named successor: patch init fields; re-derives empty binding_mode."""
        allowed = {
            "event_id",
            "kind",
            "scope",
            "effective",
            "expires",
            "source",
            "activation_rule",
            "group_id",
            "derived_from_effect_intent",
            "target_operation",
            "binding_mode",
        }
        unknown = set(changes) - allowed
        if unknown:
            raise TypeError(
                "TemporalEvent.with_fields() got unexpected field(s): "
                + ", ".join(sorted(unknown))
            )
        shape_keys = {"target_operation", "group_id"}
        if shape_keys & set(changes) and "binding_mode" not in changes:
            changes = {**changes, "binding_mode": None}
        return replace(self, **changes)  # type: ignore[arg-type]

    @property
    def has_activation_rule(self) -> bool:
        """True when this temporal event carries an embedded activation rule."""
        return self.activation_rule is not None

    @property
    def activation_rule_kind(self) -> str:
        """Return the embedded activation rule kind, or empty string if absent."""
        if self.activation_rule is None:
            return ""
        return self.activation_rule.kind


__all__ = [
    "ActivationKind",
    "ActivationRule",
    "IMMEDIATE_KIND",
    "FIXED_DATE_KIND",
    "PENDING_DECREE_KIND",
    "PENDING_CONDITION_KIND",
    "TEMPORAL_CARRIER_DATE_RULE_ID",
    "TriggerCoverageStatus",
    "TriggerCoverage",
    "TRIGGER_COVERAGE_COMPLETE_NO_RESOLUTION",
    "TRIGGER_COVERAGE_COMPLETE_WITH_RESOLUTION",
    "TRIGGER_COVERAGE_INCOMPLETE",
    "TRIGGER_COVERAGE_UNKNOWN",
    "ResolutionStatus",
    "ResolutionFact",
    "RESOLVED_STATUS",
    "UNRESOLVED_STATUS",
    "UNTRIGGERED_CERTIFIED_STATUS",
    "SUPERSEDED_STATUS",
    "TemporalStatus",
    "TemporalEvent",
    "TemporalEventBindingMode",
    "TemporalEventKind",
    "TemporalOperationSelector",
    "TemporalScope",
    "derive_temporal_status",
    "project_temporal_status",
]
