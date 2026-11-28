"""Frozen synthetic test-model module; not an active production owner.

Machine-checkable assumption expiry for public reliance identity.

:class:`~lawvm.core.assumption_register.AssumptionRegister` keeps
``expires_when`` as human-readable prose so the hashed assumption body stays
stable.  This module is the separate **reliance-plane** assessment: a typed
expiry predicate evaluated against an explicit world snapshot.  Assessments
never enter semantic object hashes; they *do* enter the public reliance
certificate root (public-reliance lifecycle contract).

Unmachineable predicates remain explicit human-review obligations with owners.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import ClassVar, Final

from lawvm.core.assumption_register import AssumptionEffect, AssumptionRegister
from lawvm.substrate.canonical_json import JsonValue, nfc
from lawvm.substrate.roots import leaf_hash, set_root

SCHEMA_EXPIRY_PREDICATE: Final[str] = (
    "lawvm.public_reliance.assumption_expiry_predicate.internal.v0"
)
SCHEMA_WORLD_SNAPSHOT: Final[str] = (
    "lawvm.public_reliance.assumption_world_snapshot.internal.v0"
)
SCHEMA_ASSUMPTION_ASSESSMENT: Final[str] = (
    "lawvm.public_reliance.assumption_assessment.internal.v0"
)

_DOMAIN_PREDICATE: Final[str] = "public_reliance_expiry_predicate"
_DOMAIN_SNAPSHOT: Final[str] = "public_reliance_world_snapshot"
_DOMAIN_ASSESSMENT: Final[str] = "public_reliance_assumption_assessment"
_DOMAIN_ASSESSMENT_SET: Final[str] = "public_reliance_assumption_assessment_set"


class PublicRelianceAssumptionError(ValueError):
    """Malformed assumption-expiry / assessment carrier."""


class ExpiryPredicateKind(StrEnum):
    """Closed machine-checkable (or explicitly human) expiry families."""

    SOURCE_BECOMES_AVAILABLE = "source_becomes_available"
    PARSER_SCHEMA_VERSION_CHANGES = "parser_schema_version_changes"
    EVIDENCE_ACCOUNT_ADVANCES = "evidence_account_advances"
    CALIBRATION_DOMAIN_EXPANDS = "calibration_domain_expands"
    EXTERNAL_REVIEW_ARRIVES = "external_review_arrives"
    DATE_OR_POLICY_THRESHOLD_PASSES = "date_or_policy_threshold_passes"
    HUMAN_REVIEW_OBLIGATION = "human_review_obligation"


class AssumptionLiveStatus(StrEnum):
    """Whether a declared assumption is still binding for reliance."""

    LIVE = "live"
    EXPIRED = "expired"
    TRIGGERED = "triggered"


class AssumptionUniverseStatus(StrEnum):
    """Whether the assessed assumption set is closed for this certificate."""

    CLOSED = "closed"
    OPEN = "open"
    UNKNOWN = "unknown"


def _text[T](value: T, field_name: str) -> str:
    if type(value) is not str or not value.strip() or value != nfc(value):
        raise PublicRelianceAssumptionError(f"{field_name} must be canonical NFC text")
    if value != value.strip():
        raise PublicRelianceAssumptionError(
            f"{field_name} must not carry surrounding whitespace"
        )
    return value


def _hash[T](value: T, field_name: str) -> str:
    text = _text(value, field_name)
    if len(text) != 71 or not text.startswith("sha256:"):
        raise PublicRelianceAssumptionError(f"{field_name} must be a sha256 content hash")
    try:
        int(text[7:], 16)
    except ValueError as exc:
        raise PublicRelianceAssumptionError(
            f"{field_name} has non-hex digest text"
        ) from exc
    return text


def _optional_hash[T](value: T, field_name: str) -> str | None:
    if value is None:
        return None
    return _hash(value, field_name)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AssumptionExpiryPredicate:
    """Typed revisit condition for one declared non-guarantee."""

    kind: ExpiryPredicateKind
    subject: str
    expected_token: str
    owner: str
    human_review_required: bool = False
    predicate_id: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not isinstance(self.kind, ExpiryPredicateKind):
            raise PublicRelianceAssumptionError(
                "AssumptionExpiryPredicate.kind must be ExpiryPredicateKind"
            )
        object.__setattr__(self, "subject", _text(self.subject, "subject"))
        object.__setattr__(
            self, "expected_token", _text(self.expected_token, "expected_token")
        )
        object.__setattr__(self, "owner", _text(self.owner, "owner"))
        if type(self.human_review_required) is not bool:
            raise PublicRelianceAssumptionError(
                "human_review_required must be exactly bool"
            )
        if (
            self.kind is ExpiryPredicateKind.HUMAN_REVIEW_OBLIGATION
            and not self.human_review_required
        ):
            raise PublicRelianceAssumptionError(
                "HUMAN_REVIEW_OBLIGATION predicates must set human_review_required"
            )
        object.__setattr__(self, "predicate_id", leaf_hash(_DOMAIN_PREDICATE, self._body()))

    def _body(self) -> dict[str, JsonValue]:
        return {
            "schema": SCHEMA_EXPIRY_PREDICATE,
            "kind": self.kind.value,
            "subject": self.subject,
            "expected_token": self.expected_token,
            "owner": self.owner,
            "human_review_required": self.human_review_required,
        }

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._body(), "predicate_id": self.predicate_id}


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AssumptionWorldSnapshot:
    """Explicit world facts against which expiry predicates are evaluated.

    Keys are predicate subjects; values are the observed token / head for that
    subject.  Absent subjects leave machine predicates LIVE (not expired) and
    leave human-review obligations as TRIGGERED (must recheck).
    """

    observed_tokens: Mapping[str, str]
    as_of_date: str | None = None
    snapshot_id: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not isinstance(self.observed_tokens, Mapping):
            raise PublicRelianceAssumptionError("observed_tokens must be a Mapping")
        cleaned: dict[str, str] = {}
        for key, value in self.observed_tokens.items():
            k = _text(key, "observed_tokens.key")
            if k in cleaned:
                raise PublicRelianceAssumptionError(
                    f"observed_tokens has duplicate key {k!r}"
                )
            cleaned[k] = _text(value, f"observed_tokens[{k}]")
        object.__setattr__(self, "observed_tokens", dict(sorted(cleaned.items())))
        if self.as_of_date is not None:
            object.__setattr__(
                self, "as_of_date", _text(self.as_of_date, "as_of_date")
            )
        object.__setattr__(self, "snapshot_id", leaf_hash(_DOMAIN_SNAPSHOT, self._body()))

    def _body(self) -> dict[str, JsonValue]:
        return {
            "schema": SCHEMA_WORLD_SNAPSHOT,
            "observed_tokens": dict(self.observed_tokens),
            "as_of_date": self.as_of_date,
        }

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._body(), "snapshot_id": self.snapshot_id}


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AssumptionAssessment:
    """Reliance-plane status of one AssumptionRegister entry."""

    assumption_id: str
    effect: AssumptionEffect
    live_status: AssumptionLiveStatus
    expiry_predicate: AssumptionExpiryPredicate
    evidence_head: str | None
    lifecycle_head: str | None
    next_recheck_condition: str
    assessment_id: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "assumption_id", _hash(self.assumption_id, "assumption_id")
        )
        if self.effect not in {"blocks_clean", "qualifies", "outside_claim"}:
            raise PublicRelianceAssumptionError(
                f"effect must be a closed AssumptionEffect, got {self.effect!r}"
            )
        if not isinstance(self.live_status, AssumptionLiveStatus):
            raise PublicRelianceAssumptionError(
                "live_status must be AssumptionLiveStatus"
            )
        if not isinstance(self.expiry_predicate, AssumptionExpiryPredicate):
            raise PublicRelianceAssumptionError(
                "expiry_predicate must be AssumptionExpiryPredicate"
            )
        object.__setattr__(
            self,
            "evidence_head",
            _optional_hash(self.evidence_head, "evidence_head"),
        )
        object.__setattr__(
            self,
            "lifecycle_head",
            _optional_hash(self.lifecycle_head, "lifecycle_head"),
        )
        object.__setattr__(
            self,
            "next_recheck_condition",
            _text(self.next_recheck_condition, "next_recheck_condition"),
        )
        object.__setattr__(
            self, "assessment_id", leaf_hash(_DOMAIN_ASSESSMENT, self._body())
        )

    def _body(self) -> dict[str, JsonValue]:
        return {
            "schema": SCHEMA_ASSUMPTION_ASSESSMENT,
            "assumption_id": self.assumption_id,
            "effect": self.effect,
            "live_status": self.live_status.value,
            "expiry_predicate_id": self.expiry_predicate.predicate_id,
            "evidence_head": self.evidence_head,
            "lifecycle_head": self.lifecycle_head,
            "next_recheck_condition": self.next_recheck_condition,
        }

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            **self._body(),
            "assessment_id": self.assessment_id,
            "expiry_predicate": self.expiry_predicate.to_canonical_dict(),
        }


def evaluate_expiry_predicate(
    predicate: AssumptionExpiryPredicate,
    world: AssumptionWorldSnapshot,
) -> AssumptionLiveStatus:
    """Evaluate one typed expiry predicate against an explicit world snapshot."""

    if not isinstance(predicate, AssumptionExpiryPredicate):
        raise PublicRelianceAssumptionError(
            "predicate must be AssumptionExpiryPredicate"
        )
    if not isinstance(world, AssumptionWorldSnapshot):
        raise PublicRelianceAssumptionError("world must be AssumptionWorldSnapshot")

    if predicate.kind is ExpiryPredicateKind.HUMAN_REVIEW_OBLIGATION:
        # Human obligations stay TRIGGERED until an owner records a review token
        # that matches the expected token (acknowledgement).
        observed = world.observed_tokens.get(predicate.subject)
        if observed is None:
            return AssumptionLiveStatus.TRIGGERED
        if observed == predicate.expected_token:
            return AssumptionLiveStatus.EXPIRED
        return AssumptionLiveStatus.TRIGGERED

    if predicate.kind is ExpiryPredicateKind.DATE_OR_POLICY_THRESHOLD_PASSES:
        if world.as_of_date is None:
            return AssumptionLiveStatus.LIVE
        if world.as_of_date >= predicate.expected_token:
            return AssumptionLiveStatus.TRIGGERED
        return AssumptionLiveStatus.LIVE

    observed = world.observed_tokens.get(predicate.subject)
    if observed is None:
        return AssumptionLiveStatus.LIVE
    if observed == predicate.expected_token:
        # expected_token is the *pre-expiry* token; matching means still live.
        return AssumptionLiveStatus.LIVE
    # Any distinct observed token means the world advanced past the assumption.
    return AssumptionLiveStatus.TRIGGERED


def assess_assumption(
    assumption: AssumptionRegister,
    predicate: AssumptionExpiryPredicate,
    world: AssumptionWorldSnapshot,
    *,
    evidence_head: str | None = None,
    lifecycle_head: str | None = None,
) -> AssumptionAssessment:
    """Build one reliance assessment for a declared assumption."""

    if not isinstance(assumption, AssumptionRegister):
        raise PublicRelianceAssumptionError(
            "assumption must be AssumptionRegister"
        )
    live_status = evaluate_expiry_predicate(predicate, world)
    if live_status is AssumptionLiveStatus.TRIGGERED:
        next_recheck = (
            f"recheck:{predicate.kind.value}:{predicate.subject}:"
            f"{predicate.expected_token}"
        )
    elif live_status is AssumptionLiveStatus.EXPIRED:
        next_recheck = f"retired:{predicate.predicate_id}"
    elif live_status is AssumptionLiveStatus.LIVE:
        next_recheck = (
            f"await:{predicate.kind.value}:{predicate.subject}:"
            f"{predicate.expected_token}"
        )
    else:
        raise PublicRelianceAssumptionError(
            f"unsupported live status {live_status!r}"
        )
    return AssumptionAssessment(
        assumption_id=assumption.assumption_id(),
        effect=assumption.effect,
        live_status=live_status,
        expiry_predicate=predicate,
        evidence_head=evidence_head,
        lifecycle_head=lifecycle_head,
        next_recheck_condition=next_recheck,
    )


def assumption_assessments_root(
    assessments: Sequence[AssumptionAssessment],
) -> str:
    """SetRoot over assessment ids — identity-bearing for reliance certificates."""

    return set_root(
        _DOMAIN_ASSESSMENT_SET, [a.assessment_id for a in assessments]
    )


def blocks_clean_claim(assessments: Sequence[AssumptionAssessment]) -> bool:
    """True when any LIVE/TRIGGERED assessment carries ``blocks_clean``."""

    for assessment in assessments:
        if assessment.effect != "blocks_clean":
            continue
        if assessment.live_status in {
            AssumptionLiveStatus.LIVE,
            AssumptionLiveStatus.TRIGGERED,
        }:
            return True
    return False
