"""Closed vocabularies and support records for promotion-chain carriers."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum

from .hashing import (
    JsonValue,
    SCHEMA_PROMOTION_RESIDUAL,
    SCHEMA_PROMOTION_RESIDUAL_DISPOSITION,
    _DOMAIN_PROMOTION_RESIDUAL,
    _DOMAIN_PROMOTION_RESIDUAL_DISPOSITION,
    _normalize_optional,
    _normalize_required,
    _require_bool,
    _require_enum,
    _require_hash,
    content_address,
)

class PayloadMaterialityKind(StrEnum):
    PAYLOAD = "payload"
    NO_PAYLOAD = "no_payload"
    TOMBSTONE = "tombstone"

class AssessmentStatus(StrEnum):
    ELIGIBLE_FOR_DRY_RUN = "eligible_for_dry_run"
    BLOCKED = "blocked"
    UNRESOLVED = "unresolved"


class DryRunStatus(StrEnum):
    PROVED = "proved"
    FAILED = "failed"
    UNRESOLVED = "unresolved"


class ProofCheckStatus(StrEnum):
    CLEAN = "clean"
    BLOCKED = "blocked"
    UNRESOLVED = "unresolved"


class DeterminismStatus(StrEnum):
    PROVED = "proved"
    FAILED = "failed"
    UNRESOLVED = "unresolved"


class AdjudicationStatus(StrEnum):
    SOURCE_PROOF_SUFFICIENT = "source_proof_sufficient"
    AGREEMENT_CONFIRMED = "agreement_confirmed"
    ORACLE_SUSPECT = "oracle_suspect"
    MANUAL_CLAIM_VALIDATED = "manual_claim_validated"
    MANUAL_FRONTIER = "manual_frontier"
    NON_COMMENSURABLE = "non_commensurable"
    REJECTED = "rejected"
    UNRESOLVED = "unresolved"


class DependencyStatus(StrEnum):
    ACTIVE = "active"
    RETRACTED = "retracted"
    SUPERSEDED = "superseded"


class ResidualDispositionStatus(StrEnum):
    RESOLVED = "resolved"


class PermitStatus(StrEnum):
    VALID = "valid"
    CONSUMED = "consumed"
    REVOKED = "revoked"
    EXPIRED = "expired"
    INVALID = "invalid"


class PermitConsumptionSemantics(StrEnum):
    SINGLE_USE = "single_use"
    MULTI_USE = "multi_use"


class PermitMintStatus(StrEnum):
    MINTED = "minted"
    REJECTED = "rejected"


class PermitMintRejectionCode(StrEnum):
    MISSING_CARRIER = "missing_carrier"
    CARRIER_HASH_MISMATCH = "carrier_hash_mismatch"
    CARRIER_BINDING_MISMATCH = "carrier_binding_mismatch"
    CARRIER_RUNTIME_TYPE_MISMATCH = "carrier_runtime_type_mismatch"
    CARRIER_FIELD_INVALID = "carrier_field_invalid"
    RESIDUAL_INTEGRITY_MISMATCH = "residual_integrity_mismatch"
    DOSSIER_RESIDUAL_MULTIPLICITY = "dossier_residual_multiplicity"
    DEPENDENCY_MULTIPLICITY = "dependency_multiplicity"
    SOURCE_WITNESS_SET_INCOMPLETE = "source_witness_set_incomplete"
    SOURCE_WITNESS_SET_SNAPSHOT_MISMATCH = "source_witness_set_snapshot_mismatch"
    CANDIDATE_SET_NOT_MINTABLE = "candidate_set_not_mintable"
    CANDIDATE_SET_SNAPSHOT_MISMATCH = "candidate_set_snapshot_mismatch"
    CLAIM_SOURCE_SET_MISMATCH = "claim_source_set_mismatch"
    CLAIM_CANDIDATE_SET_MISMATCH = "claim_candidate_set_mismatch"
    SELECTED_CANDIDATE_ABSENT = "selected_candidate_absent"
    SELECTED_CANDIDATE_DUPLICATE = "selected_candidate_duplicate"
    SELECTION_NOT_SINGLETON = "selection_not_singleton"
    CANDIDATE_RECORD_ABSENT = "candidate_record_absent"
    CANDIDATE_RECORD_DUPLICATE = "candidate_record_duplicate"
    CANDIDATE_MATERIALITY_MISMATCH = "candidate_materiality_mismatch"
    CANDIDATE_MATERIALITY_INTEGRITY_MISMATCH = (
        "candidate_materiality_integrity_mismatch"
    )
    BLOCKING_RESIDUAL = "blocking_residual"
    UNVERIFIED_RESIDUAL_DISPOSITION = "unverified_residual_disposition"
    ASSESSMENT_NOT_ELIGIBLE = "assessment_not_eligible"
    DRY_RUN_NOT_PROVED = "dry_run_not_proved"
    DRY_RUN_CHECK_NOT_CLEAN = "dry_run_check_not_clean"
    DETERMINISM_NOT_PROVED = "determinism_not_proved"
    ADJUDICATION_REJECTED = "adjudication_rejected"
    ADJUDICATION_NOT_ALLOWED = "adjudication_not_allowed"
    RETRACTED_DEPENDENCY = "retracted_dependency"
    SUPERSEDED_DEPENDENCY = "superseded_dependency"
    # No independent verifier exists yet. The minter is REJECTION-ONLY until an
    # independent PROMOTION_VERIFIER_V0 over the closed transition-account
    # vocabulary is supplied (sol dup-fork adjudication 2026-07-16 §3 step 1;
    # normative independent-checker rule PROMOTION_CHAIN_AUTHORIZATION_SUBJECT.md
    # §7). Self-verification by the producing minter is NOT independent
    # verification, so even a fully structurally-valid dossier yields this
    # rejection rather than a permit.
    VERIFIER_ABSENT = "verifier_absent"


_PERMIT_ELIGIBLE_ADJUDICATION_STATUSES: frozenset[AdjudicationStatus] = frozenset(
    {
        AdjudicationStatus.AGREEMENT_CONFIRMED,
        AdjudicationStatus.MANUAL_CLAIM_VALIDATED,
        AdjudicationStatus.ORACLE_SUSPECT,
        AdjudicationStatus.SOURCE_PROOF_SUFFICIENT,
    }
)

_DEFAULT_ALLOWED_ADJUDICATION_STATUSES: tuple[AdjudicationStatus, ...] = (
    AdjudicationStatus.AGREEMENT_CONFIRMED,
    AdjudicationStatus.MANUAL_CLAIM_VALIDATED,
    AdjudicationStatus.ORACLE_SUSPECT,
    AdjudicationStatus.SOURCE_PROOF_SUFFICIENT,
)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class EffectiveTimeScope:
    """The exact effective/recorded-time scope bound into claim and permit identity."""

    valid_from: str
    valid_to: str = ""
    recorded_at: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "valid_from", _normalize_required(self.valid_from, "valid_from"))
        object.__setattr__(self, "valid_to", _normalize_optional(self.valid_to))
        object.__setattr__(self, "recorded_at", _normalize_optional(self.recorded_at))

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "valid_from": self.valid_from,
            "valid_to": self.valid_to,
            "recorded_at": self.recorded_at,
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class DependencyHead:
    """One dependency/retraction-ledger head committed by a dossier and permit."""

    dependency_id: str
    head_hash: str
    dependency_status: DependencyStatus = DependencyStatus.ACTIVE
    superseded_by_head: str = ""

    def __post_init__(self) -> None:
        _require_enum(
            self.dependency_status,
            DependencyStatus,
            "dependency_status",
        )
        object.__setattr__(self, "dependency_id",
            _normalize_required(self.dependency_id, "dependency_id"),
        )
        object.__setattr__(self, "head_hash", _require_hash(self.head_hash, "head_hash"))
        superseded = _normalize_optional(self.superseded_by_head)
        if superseded:
            superseded = _require_hash(superseded, "superseded_by_head")
        if self.dependency_status is DependencyStatus.SUPERSEDED and not superseded:
            raise ValueError("superseded dependency must name superseded_by_head")
        if self.dependency_status is not DependencyStatus.SUPERSEDED and superseded:
            raise ValueError("superseded_by_head is only valid for a superseded dependency")
        object.__setattr__(self, "superseded_by_head", superseded)

    @property
    def status(self) -> DependencyStatus:
        """Compatibility view; the wire field is namespaced dependency_status."""

        return self.dependency_status

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "dependency_id": self.dependency_id,
            "head_hash": self.head_hash,
            "dependency_status": self.dependency_status.value,
            "superseded_by_head": self.superseded_by_head,
        }


def _normalize_dependencies(
    dependencies: Sequence[DependencyHead],
    field_name: str,
) -> tuple[DependencyHead, ...]:
    for index, dependency in enumerate(dependencies):
        if not isinstance(dependency, DependencyHead):
            raise TypeError(f"{field_name}[{index}] must be DependencyHead")
    ordered = tuple(sorted(dependencies, key=lambda item: item.dependency_id))
    ids = [item.dependency_id for item in ordered]
    if len(ids) != len(set(ids)):
        raise ValueError(f"{field_name} contains duplicate dependency_id values")
    return ordered


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class PromotionResidual:
    """One immutable residual committed by the promotion dossier."""

    code: str
    blocking: bool
    open: bool = True
    subject_id: str = ""
    detail_hash: str = ""
    residual_id: str = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "code", _normalize_required(self.code, "code"))
        object.__setattr__(self, "blocking", _require_bool(self.blocking, "blocking"))
        object.__setattr__(self, "open", _require_bool(self.open, "open"))
        object.__setattr__(self, "subject_id", _normalize_optional(self.subject_id))
        detail_hash = _normalize_optional(self.detail_hash)
        if detail_hash:
            detail_hash = _require_hash(detail_hash, "detail_hash")
        object.__setattr__(self, "detail_hash", detail_hash)
        object.__setattr__(self, "residual_id",
            content_address(_DOMAIN_PROMOTION_RESIDUAL, self._identity_body()),
        )

    @property
    def is_open_blocking(self) -> bool:
        return bool(self.blocking and self.open)

    def _identity_body(self) -> dict[str, JsonValue]:
        return {
            "schema": SCHEMA_PROMOTION_RESIDUAL,
            "code": self.code,
            "blocking": self.blocking,
            "open": self.open,
            "subject_id": self.subject_id,
            "detail_hash": self.detail_hash,
        }

    def recompute_id(self) -> str:
        return content_address(_DOMAIN_PROMOTION_RESIDUAL, self._identity_body())

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._identity_body(), "residual_id": self.residual_id}


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class PromotionResidualDisposition:
    """Current proof-linked disposition of one immutable residual fact.

    The original :class:`PromotionResidual` is never rewritten.  A consumer
    must independently re-derive the named proof before this evidence can
    affect a phase-local decision.
    """

    original_residual_id: str
    residual_code: str
    disposition_status: ResidualDispositionStatus
    disposition_rule_id: str
    proof_root: str
    disposition_id: str = field(init=False)

    authorizes_mutation = False
    grants_execution_permit = False

    def __post_init__(self) -> None:
        _require_enum(
            self.disposition_status,
            ResidualDispositionStatus,
            "disposition_status",
        )
        object.__setattr__(self, "original_residual_id",
            _require_hash(
                self.original_residual_id,
                "original_residual_id",
            ),
        )
        object.__setattr__(self, 'residual_code',
            _normalize_required(self.residual_code, 'residual_code'),
        )
        object.__setattr__(self, 'disposition_rule_id',
            _normalize_required(self.disposition_rule_id, 'disposition_rule_id'),
        )
        object.__setattr__(self, "proof_root",
            _require_hash(self.proof_root, "proof_root"),
        )
        object.__setattr__(self, "disposition_id",
            content_address(
                _DOMAIN_PROMOTION_RESIDUAL_DISPOSITION,
                self._identity_body(),
            ),
        )

    def _identity_body(self) -> dict[str, JsonValue]:
        return {
            "schema": SCHEMA_PROMOTION_RESIDUAL_DISPOSITION,
            "authority_plane": "evidence",
            "authorizes_mutation": False,
            "grants_execution_permit": False,
            "original_residual_id": self.original_residual_id,
            "residual_code": self.residual_code,
            "disposition_status": self.disposition_status.value,
            "disposition_rule_id": self.disposition_rule_id,
            "proof_root": self.proof_root,
        }

    def recompute_id(self) -> str:
        return content_address(
            _DOMAIN_PROMOTION_RESIDUAL_DISPOSITION,
            self._identity_body(),
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            **self._identity_body(),
            "disposition_id": self.disposition_id,
        }
