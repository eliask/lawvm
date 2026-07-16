"""Execution permit and total permit-mint result carriers."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from .hashing import (
    JsonValue,
    SCHEMA_EXECUTION_PERMIT,
    SCHEMA_PERMIT_MINT_REJECTION,
    SCHEMA_PERMIT_MINT_RESULT,
    _DOMAIN_EXECUTION_PERMIT,
    _DOMAIN_PERMIT_MINT_REJECTION,
    _DOMAIN_PERMIT_MINT_RESULT,
    _normalize_hash_set,
    _normalize_optional,
    _normalize_required,
    _normalize_set,
    _require_enum,
    _require_hash,
    content_address,
)
from .types import (
    DependencyHead,
    EffectiveTimeScope,
    PermitConsumptionSemantics,
    PermitMintRejectionCode,
    PermitMintStatus,
    PermitStatus,
    _normalize_dependencies,
)

@dataclass(frozen=True, slots=True)
class ExecutionPermit:
    """The sole pre-replay carrier in this module with mutation authority."""

    promotion_dossier_root: str
    candidate_claim_id: str
    candidate_id: str
    operation_materiality_commitment: str
    before_state_root: str
    expected_after_state_root: str
    predicted_receipt_set_root: str
    mutation_region: tuple[str, ...]
    branch_id: str
    profile_id: str
    policy_id: str
    policy_profile_fingerprint: str
    checker_id: str
    authority_regime: str
    jurisdiction: str
    effective_time_scope: EffectiveTimeScope
    issued_at: str
    dependency_heads: tuple[DependencyHead, ...]
    declared_migration_paths: tuple[str, ...] = ()
    declared_recovery_paths: tuple[str, ...] = ()
    declared_editorial_projection_paths: tuple[str, ...] = ()
    expires_at: str = ""
    consumption_semantics: PermitConsumptionSemantics = (
        PermitConsumptionSemantics.SINGLE_USE
    )
    permit_status: PermitStatus = PermitStatus.VALID
    permit_id: str = field(init=False)

    def __post_init__(self) -> None:
        _require_enum(
            self.consumption_semantics,
            PermitConsumptionSemantics,
            "consumption_semantics",
        )
        _require_enum(self.permit_status, PermitStatus, "permit_status")
        if not isinstance(self.effective_time_scope, EffectiveTimeScope):
            raise TypeError("effective_time_scope must be EffectiveTimeScope")
        for field_name in (
            "promotion_dossier_root",
            "candidate_claim_id",
            "operation_materiality_commitment",
            "before_state_root",
            "expected_after_state_root",
            "predicted_receipt_set_root",
            "policy_profile_fingerprint",
        ):
            object.__setattr__(
                self,
                field_name,
                _require_hash(getattr(self, field_name), field_name),
            )
        for field_name in (
            "candidate_id",
            "branch_id",
            "profile_id",
            "policy_id",
            "checker_id",
            "authority_regime",
            "jurisdiction",
            "issued_at",
        ):
            object.__setattr__(
                self,
                field_name,
                _normalize_required(getattr(self, field_name), field_name),
            )
        object.__setattr__(self, "expires_at", _normalize_optional(self.expires_at))
        region = _normalize_set(self.mutation_region, "mutation_region")
        if not region:
            raise ValueError("mutation_region must not be empty")
        object.__setattr__(self, "mutation_region", region)
        for field_name in (
            "declared_migration_paths",
            "declared_recovery_paths",
            "declared_editorial_projection_paths",
        ):
            object.__setattr__(
                self,
                field_name,
                _normalize_set(getattr(self, field_name), field_name),
            )
        object.__setattr__(
            self,
            "dependency_heads",
            _normalize_dependencies(self.dependency_heads, "dependency_heads"),
        )
        object.__setattr__(
            self,
            "permit_id",
            content_address(_DOMAIN_EXECUTION_PERMIT, self._identity_body()),
        )

    @property
    def status(self) -> PermitStatus:
        """Compatibility view; the wire field is permit_status."""

        return self.permit_status

    @property
    def authorizes_mutation(self) -> bool:
        return self.permit_status is PermitStatus.VALID

    def _identity_body(self) -> dict[str, JsonValue]:
        return {
            "schema": SCHEMA_EXECUTION_PERMIT,
            "authority_plane": "execution_permit",
            "authorizes_mutation": self.permit_status is PermitStatus.VALID,
            "promotion_dossier_root": self.promotion_dossier_root,
            "candidate_claim_id": self.candidate_claim_id,
            "candidate_id": self.candidate_id,
            "operation_materiality_commitment": (
                self.operation_materiality_commitment
            ),
            "before_state_root": self.before_state_root,
            "expected_after_state_root": self.expected_after_state_root,
            "predicted_receipt_set_root": self.predicted_receipt_set_root,
            "mutation_region": list(self.mutation_region),
            "declared_migration_paths": list(self.declared_migration_paths),
            "declared_recovery_paths": list(self.declared_recovery_paths),
            "declared_editorial_projection_paths": list(
                self.declared_editorial_projection_paths
            ),
            "branch_id": self.branch_id,
            "profile_id": self.profile_id,
            "policy_id": self.policy_id,
            "policy_profile_fingerprint": self.policy_profile_fingerprint,
            "checker_id": self.checker_id,
            "authority_regime": self.authority_regime,
            "jurisdiction": self.jurisdiction,
            "effective_time_scope": self.effective_time_scope.to_canonical_dict(),
            "issued_at": self.issued_at,
            "expires_at": self.expires_at,
            "dependency_heads": [
                dependency.to_canonical_dict()
                for dependency in self.dependency_heads
            ],
            "consumption_semantics": self.consumption_semantics.value,
            "permit_status": self.permit_status.value,
        }

    def recompute_id(self) -> str:
        return content_address(_DOMAIN_EXECUTION_PERMIT, self._identity_body())

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._identity_body(), "permit_id": self.permit_id}


@dataclass(frozen=True, slots=True)
class PermitMintRejection:
    """Typed, conserved reason why a dossier could not mint a permit."""

    code: PermitMintRejectionCode
    message: str
    carrier: str = ""
    expected: str = ""
    actual: str = ""
    residual_ids: tuple[str, ...] = ()
    dependency_ids: tuple[str, ...] = ()
    rejection_id: str = field(init=False)

    def __post_init__(self) -> None:
        _require_enum(self.code, PermitMintRejectionCode, "code")
        object.__setattr__(self, "message", _normalize_required(self.message, "message"))
        object.__setattr__(self, "carrier", _normalize_optional(self.carrier))
        object.__setattr__(self, "expected", _normalize_optional(self.expected))
        object.__setattr__(self, "actual", _normalize_optional(self.actual))
        object.__setattr__(
            self,
            "residual_ids",
            _normalize_hash_set(self.residual_ids, "residual_ids"),
        )
        object.__setattr__(
            self,
            "dependency_ids",
            _normalize_set(self.dependency_ids, "dependency_ids"),
        )
        object.__setattr__(
            self,
            "rejection_id",
            content_address(_DOMAIN_PERMIT_MINT_REJECTION, self._identity_body()),
        )

    def _identity_body(self) -> dict[str, JsonValue]:
        return {
            "schema": SCHEMA_PERMIT_MINT_REJECTION,
            "code": self.code.value,
            "message": self.message,
            "carrier": self.carrier,
            "expected": self.expected,
            "actual": self.actual,
            "residual_ids": list(self.residual_ids),
            "dependency_ids": list(self.dependency_ids),
        }

    def recompute_id(self) -> str:
        return content_address(_DOMAIN_PERMIT_MINT_REJECTION, self._identity_body())

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._identity_body(), "rejection_id": self.rejection_id}


@dataclass(frozen=True, slots=True)
class PermitMintResult:
    """Total permit-minter result: exactly one permit or one typed rejection."""

    result_status: PermitMintStatus
    permit: ExecutionPermit | None = None
    rejection: PermitMintRejection | None = None
    permit_mint_result_id: str = field(init=False)

    authorizes_mutation = False

    def __post_init__(self) -> None:
        _require_enum(self.result_status, PermitMintStatus, "result_status")
        if self.result_status is PermitMintStatus.MINTED:
            if not isinstance(self.permit, ExecutionPermit) or self.rejection is not None:
                raise ValueError("minted result requires exactly one ExecutionPermit")
        elif self.result_status is PermitMintStatus.REJECTED:
            if not isinstance(self.rejection, PermitMintRejection) or self.permit is not None:
                raise ValueError("rejected result requires exactly one PermitMintRejection")
        object.__setattr__(
            self,
            "permit_mint_result_id",
            content_address(_DOMAIN_PERMIT_MINT_RESULT, self._identity_body()),
        )

    @property
    def status(self) -> PermitMintStatus:
        """Compatibility view; the wire field is result_status."""

        return self.result_status

    @classmethod
    def minted(cls, permit: ExecutionPermit) -> PermitMintResult:
        return cls(result_status=PermitMintStatus.MINTED, permit=permit)

    @classmethod
    def rejected(cls, rejection: PermitMintRejection) -> PermitMintResult:
        return cls(result_status=PermitMintStatus.REJECTED, rejection=rejection)

    def _identity_body(self) -> dict[str, JsonValue]:
        return {
            "schema": SCHEMA_PERMIT_MINT_RESULT,
            "authorizes_mutation": False,
            "result_status": self.result_status.value,
            "permit_id": self.permit.permit_id if self.permit is not None else "",
            "rejection": (
                self.rejection.to_canonical_dict()
                if self.rejection is not None
                else None
            ),
        }

    def recompute_id(self) -> str:
        return content_address(_DOMAIN_PERMIT_MINT_RESULT, self._identity_body())

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            **self._identity_body(),
            "permit_mint_result_id": self.permit_mint_result_id,
        }


def _rejected(
    code: PermitMintRejectionCode,
    message: str,
    *,
    carrier: str = "",
    expected: str = "",
    actual: str = "",
    residual_ids: tuple[str, ...] = (),
    dependency_ids: tuple[str, ...] = (),
) -> PermitMintResult:
    return PermitMintResult.rejected(
        PermitMintRejection(
            code=code,
            message=message,
            carrier=carrier,
            expected=expected,
            actual=actual,
            residual_ids=residual_ids,
            dependency_ids=dependency_ids,
        )
    )


def _dependency_dicts(
    dependencies: Sequence[DependencyHead],
) -> tuple[dict[str, JsonValue], ...]:
    return tuple(dependency.to_canonical_dict() for dependency in dependencies)
