"""Candidate-claim carrier."""

from __future__ import annotations

from dataclasses import dataclass, field

from .hashing import (
    JsonValue,
    SCHEMA_CANDIDATE_CLAIM,
    _DOMAIN_CANDIDATE_CLAIM,
    _DOMAIN_MUTATION_REGION,
    _DOMAIN_OPERATION_MATERIALITY,
    _normalize_address,
    _normalize_hash_set,
    _normalize_required,
    _normalize_set,
    _require_enum,
    _require_hash,
    content_address,
)
from .materiality import operation_materiality_body
from .types import (
    EffectiveTimeScope,
    PayloadMaterialityKind,
)

@dataclass(frozen=True, slots=True)
class CandidateClaim:
    """Content-addressed claim over one stable candidate and its full materiality."""

    source_witness_set_id: str
    candidate_set_hash: str
    candidate_id: str
    action_family: str
    target_address: tuple[tuple[str, str], ...]
    target_region: tuple[str, ...]
    payload_materiality_kind: PayloadMaterialityKind
    payload_materiality_commitment: str
    effective_time_scope: EffectiveTimeScope
    extent_commitment: str
    branch_id: str
    authority_regime: str
    jurisdiction: str
    parser_lineage_id: str
    elaborator_lineage_id: str
    lowerer_lineage_id: str
    expected_migration_paths: tuple[str, ...] = ()
    expected_recovery_paths: tuple[str, ...] = ()
    expected_editorial_projection_paths: tuple[str, ...] = ()
    residual_ids: tuple[str, ...] = ()
    forbidden_shortcuts: tuple[str, ...] = ()
    target_region_commitment: str = field(init=False)
    operation_materiality_commitment: str = field(init=False)
    candidate_claim_id: str = field(init=False)

    authorizes_mutation = False

    def __post_init__(self) -> None:
        _require_enum(
            self.payload_materiality_kind,
            PayloadMaterialityKind,
            "payload_materiality_kind",
        )
        if not isinstance(self.effective_time_scope, EffectiveTimeScope):
            raise TypeError("effective_time_scope must be EffectiveTimeScope")
        object.__setattr__(self, "source_witness_set_id",
            _require_hash(self.source_witness_set_id, "source_witness_set_id"),
        )
        object.__setattr__(self, "candidate_set_hash",
            _require_hash(self.candidate_set_hash, "candidate_set_hash"),
        )
        object.__setattr__(self, "candidate_id",
            _normalize_required(self.candidate_id, "candidate_id"),
        )
        object.__setattr__(self, "action_family",
            _normalize_required(self.action_family, "action_family"),
        )
        object.__setattr__(self, "target_address", _normalize_address(self.target_address))
        region = _normalize_set(self.target_region, "target_region")
        if not region:
            raise ValueError("target_region must not be empty")
        object.__setattr__(self, "target_region", region)
        object.__setattr__(self, "payload_materiality_commitment",
            _require_hash(
                self.payload_materiality_commitment,
                "payload_materiality_commitment",
            ),
        )
        object.__setattr__(self, "extent_commitment",
            _require_hash(self.extent_commitment, "extent_commitment"),
        )
        object.__setattr__(self, 'branch_id',
            _normalize_required(self.branch_id, 'branch_id'),
        )
        object.__setattr__(self, 'authority_regime',
            _normalize_required(self.authority_regime, 'authority_regime'),
        )
        object.__setattr__(self, 'jurisdiction',
            _normalize_required(self.jurisdiction, 'jurisdiction'),
        )
        object.__setattr__(self, 'parser_lineage_id',
            _normalize_required(self.parser_lineage_id, 'parser_lineage_id'),
        )
        object.__setattr__(self, 'elaborator_lineage_id',
            _normalize_required(self.elaborator_lineage_id, 'elaborator_lineage_id'),
        )
        object.__setattr__(self, 'lowerer_lineage_id',
            _normalize_required(self.lowerer_lineage_id, 'lowerer_lineage_id'),
        )
        object.__setattr__(self, 'expected_migration_paths',
            _normalize_set(self.expected_migration_paths, 'expected_migration_paths'),
        )
        object.__setattr__(self, 'expected_recovery_paths',
            _normalize_set(self.expected_recovery_paths, 'expected_recovery_paths'),
        )
        object.__setattr__(self, 'expected_editorial_projection_paths',
            _normalize_set(self.expected_editorial_projection_paths, 'expected_editorial_projection_paths'),
        )
        object.__setattr__(self, 'forbidden_shortcuts',
            _normalize_set(self.forbidden_shortcuts, 'forbidden_shortcuts'),
        )
        object.__setattr__(self, "residual_ids",
            _normalize_hash_set(self.residual_ids, "residual_ids"),
        )
        target_region_commitment = content_address(
            _DOMAIN_MUTATION_REGION,
            list(self.target_region),
        )
        object.__setattr__(self, "target_region_commitment",
            target_region_commitment,
        )
        materiality = content_address(
            _DOMAIN_OPERATION_MATERIALITY,
            self._operation_materiality_body(),
        )
        object.__setattr__(self, "operation_materiality_commitment",
            materiality,
        )
        object.__setattr__(self, "candidate_claim_id",
            content_address(_DOMAIN_CANDIDATE_CLAIM, self._identity_body()),
        )

    def _operation_materiality_body(self) -> dict[str, JsonValue]:
        # Shared canonicalizer: a pre-claim CandidateRecord computes the same
        # body from the same normalized inputs (sol permit design §4.2).
        return operation_materiality_body(
            candidate_id=self.candidate_id,
            action_family=self.action_family,
            target_address=self.target_address,
            target_region_commitment=self.recompute_target_region_commitment(),
            payload_materiality_kind=self.payload_materiality_kind,
            payload_materiality_commitment=self.payload_materiality_commitment,
            effective_time_scope=self.effective_time_scope,
            extent_commitment=self.extent_commitment,
            branch_id=self.branch_id,
            authority_regime=self.authority_regime,
            jurisdiction=self.jurisdiction,
            expected_migration_paths=self.expected_migration_paths,
            expected_recovery_paths=self.expected_recovery_paths,
            expected_editorial_projection_paths=self.expected_editorial_projection_paths,
        )

    def recompute_target_region_commitment(self) -> str:
        return content_address(_DOMAIN_MUTATION_REGION, list(self.target_region))

    def recompute_operation_materiality_commitment(self) -> str:
        return content_address(
            _DOMAIN_OPERATION_MATERIALITY,
            self._operation_materiality_body(),
        )

    def _identity_body(self) -> dict[str, JsonValue]:
        return {
            "schema": SCHEMA_CANDIDATE_CLAIM,
            "authority_plane": "evidence",
            "authorizes_mutation": False,
            "source_witness_set_id": self.source_witness_set_id,
            "candidate_set_hash": self.candidate_set_hash,
            **self._operation_materiality_body(),
            "target_region": list(self.target_region),
            "operation_materiality_commitment": self.operation_materiality_commitment,
            "parser_lineage_id": self.parser_lineage_id,
            "elaborator_lineage_id": self.elaborator_lineage_id,
            "lowerer_lineage_id": self.lowerer_lineage_id,
            "residual_ids": list(self.residual_ids),
            "forbidden_shortcuts": list(self.forbidden_shortcuts),
        }

    def recompute_id(self) -> str:
        return content_address(_DOMAIN_CANDIDATE_CLAIM, self._identity_body())

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._identity_body(), "candidate_claim_id": self.candidate_claim_id}
