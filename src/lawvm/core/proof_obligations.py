"""Shared evidence contract for proof obligations at promotion boundaries."""

from dataclasses import dataclass, field
from typing import Literal
from collections.abc import Mapping

from lawvm.contracts import WireValue, to_wire_jsonable
from lawvm.core.frozen_values import FrozenDict, freeze_mapping
from lawvm.substrate.canonical_json import JsonValue

ProofObligationStatus = Literal["complete", "blocked", "unavailable"]

PROOF_OBLIGATION_COMPLETE: ProofObligationStatus = "complete"
PROOF_OBLIGATION_BLOCKED: ProofObligationStatus = "blocked"
PROOF_OBLIGATION_UNAVAILABLE: ProofObligationStatus = "unavailable"

_VALID_STATUSES = frozenset(
    {
        PROOF_OBLIGATION_COMPLETE,
        PROOF_OBLIGATION_BLOCKED,
        PROOF_OBLIGATION_UNAVAILABLE,
    }
)
_RESERVED_DETAIL_KEYS = frozenset(
    {
        "scope_id",
        "phase",
        "rule_id",
        "reason",
        "proof_status",
        "proved_proofs",
        "missing_proofs",
        "blocker_counts",
        "next_promotion_allowed",
        "next_promotion_requires",
    }
)
PROOF_OBLIGATION_STRING_RULE_ID = "proof_obligations.string_field"
PROOF_OBLIGATION_SEQUENCE_RULE_ID = "proof_obligations.string_sequence"
PROOF_OBLIGATION_COUNT_MAPPING_RULE_ID = "proof_obligations.count_mapping"


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ProofObligationCoverage:
    """Evidence envelope for a bounded promotion proof boundary.

    The certificate separates proofs already discharged from proofs still
    missing before a row may be promoted to execution or replay.
    """

    scope_id: str
    phase: str
    rule_id: str
    reason: str
    proof_status: ProofObligationStatus
    proved_proofs: tuple[str, ...] = ()
    missing_proofs: tuple[str, ...] = ()
    blocker_counts: Mapping[str, int] = field(default_factory=FrozenDict)
    next_promotion_allowed: bool = False
    next_promotion_requires: tuple[str, ...] = ()
    detail: Mapping[str, JsonValue] = field(default_factory=FrozenDict)

    def __post_init__(self) -> None:
        scope_id = _required_string("scope_id", self.scope_id)
        phase = _required_string("phase", self.phase)
        rule_id = _required_string("rule_id", self.rule_id)
        reason = _required_string("reason", self.reason)
        status = _required_string("proof_status", self.proof_status)
        if status not in _VALID_STATUSES:
            raise ValueError(
                "ProofObligationCoverage.proof_status must be one of "
                f"{sorted(_VALID_STATUSES)}"
            )
        if not isinstance(self.next_promotion_allowed, bool):
            raise ValueError(
                "ProofObligationCoverage.next_promotion_allowed must be boolean"
            )
        proved = _string_tuple("proved_proofs", self.proved_proofs)
        missing = _string_tuple("missing_proofs", self.missing_proofs)
        next_requires = _string_tuple(
            "next_promotion_requires",
            self.next_promotion_requires,
        )
        if status == PROOF_OBLIGATION_COMPLETE and missing:
            raise ValueError(
                "ProofObligationCoverage(status='complete') requires no missing_proofs"
            )
        if self.next_promotion_allowed and status != PROOF_OBLIGATION_COMPLETE:
            raise ValueError(
                "ProofObligationCoverage.next_promotion_allowed requires complete status"
            )
        blockers = _int_mapping("blocker_counts", self.blocker_counts)
        _reject_reserved_detail_keys(self.detail)
        object.__setattr__(self, "scope_id", scope_id)
        object.__setattr__(self, "phase", phase)
        object.__setattr__(self, "rule_id", rule_id)
        object.__setattr__(self, "reason", reason)
        object.__setattr__(self, "proof_status", status)
        object.__setattr__(self, "proved_proofs", proved)
        object.__setattr__(self, "missing_proofs", missing)
        object.__setattr__(self, "blocker_counts", blockers)
        object.__setattr__(self, "next_promotion_requires", next_requires)
        object.__setattr__(self, "detail", freeze_mapping(self.detail))

    def to_dict(self) -> dict[str, WireValue]:
        payload: dict[str, WireValue] = {
            "scope_id": self.scope_id,
            "phase": self.phase,
            "rule_id": self.rule_id,
            "reason": self.reason,
            "proof_status": self.proof_status,
            "proved_proofs": list(self.proved_proofs),
            "missing_proofs": list(self.missing_proofs),
            "blocker_counts": dict(self.blocker_counts),
            "next_promotion_allowed": self.next_promotion_allowed,
            "next_promotion_requires": list(self.next_promotion_requires),
        }
        payload.update(_wire_mapping(self.detail, path="ProofObligationCoverage.detail"))
        return payload


def _required_string(field_name: str, value: JsonValue) -> str:
    if not isinstance(value, str):
        raise TypeError(
            f"ProofObligationCoverage.{field_name} must be a string; "
            f"rule_id={PROOF_OBLIGATION_STRING_RULE_ID}"
        )
    text = value.strip()
    if not text:
        raise ValueError(f"ProofObligationCoverage.{field_name} is required")
    return text


def _string_tuple(field_name: str, values: JsonValue) -> tuple[str, ...]:
    if isinstance(values, str) or not isinstance(values, tuple):
        raise TypeError(
            f"ProofObligationCoverage.{field_name} must be a tuple of strings; "
            f"rule_id={PROOF_OBLIGATION_SEQUENCE_RULE_ID}"
        )
    if not all(isinstance(value, str) for value in values):
        raise TypeError(
            f"ProofObligationCoverage.{field_name} must contain strings; "
            f"rule_id={PROOF_OBLIGATION_SEQUENCE_RULE_ID}"
        )
    if any(not value.strip() for value in values):
        raise ValueError(
            f"ProofObligationCoverage.{field_name} must contain non-empty strings; "
            f"rule_id={PROOF_OBLIGATION_SEQUENCE_RULE_ID}"
        )
    return values


def _int_mapping(field_name: str, value: JsonValue) -> Mapping[str, int]:
    if not isinstance(value, Mapping):
        raise TypeError(
            f"ProofObligationCoverage.{field_name} must be a mapping; "
            f"rule_id={PROOF_OBLIGATION_COUNT_MAPPING_RULE_ID}"
        )
    normalized: dict[str, int] = {}
    for key, count in value.items():
        if not isinstance(key, str):
            raise TypeError(
                f"ProofObligationCoverage.{field_name} keys must be strings; "
                f"rule_id={PROOF_OBLIGATION_COUNT_MAPPING_RULE_ID}"
            )
        if not key.strip():
            raise ValueError(
                f"ProofObligationCoverage.{field_name} keys must be non-empty; "
                f"rule_id={PROOF_OBLIGATION_COUNT_MAPPING_RULE_ID}"
            )
        if not isinstance(count, int) or isinstance(count, bool):
            raise ValueError(
                f"ProofObligationCoverage.{field_name} values must be integers; "
                f"rule_id={PROOF_OBLIGATION_COUNT_MAPPING_RULE_ID}"
            )
        if count < 0:
            raise ValueError(
                f"ProofObligationCoverage.{field_name} values must be non-negative; "
                f"rule_id={PROOF_OBLIGATION_COUNT_MAPPING_RULE_ID}"
            )
        normalized[key] = count
    return freeze_mapping(normalized)


def _reject_reserved_detail_keys(values: Mapping[str, JsonValue]) -> None:
    if not isinstance(values, Mapping):
        raise ValueError("ProofObligationCoverage.detail must be a mapping")
    overlaps = sorted(_RESERVED_DETAIL_KEYS.intersection(values.keys()))
    if overlaps:
        joined = ", ".join(overlaps)
        raise ValueError(
            f"proof obligation detail must not override certificate keys: {joined}"
        )


def _wire_mapping(value: JsonValue, *, path: str) -> dict[str, WireValue]:
    """Project proof-detail evidence through the exact wire boundary."""

    encoded = to_wire_jsonable(value, path=path)
    if not isinstance(encoded, dict):
        raise TypeError(f"{path} must encode as a mapping")
    return encoded
