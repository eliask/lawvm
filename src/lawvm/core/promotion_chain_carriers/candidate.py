"""Candidate claim: one candidate value plus source/set and claim evidence."""

from dataclasses import dataclass, field

from .candidate_set import CandidateRecord
from .hashing import (
    JsonValue,
    SCHEMA_CANDIDATE_CLAIM,
    _DOMAIN_CANDIDATE_CLAIM,
    _normalize_hash_set,
    _normalize_required,
    _normalize_set,
    _require_hash,
    content_address,
)
from .types import EffectiveTimeScope, PayloadMaterialityKind


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CandidateClaim:
    """Source/set-bound evidence over one existing candidate materiality value.

    Sharing the record does not establish accepted membership or authority.
    Untrusted receiving boundaries validate the live nested graph independently.
    The v1 canonical projection remains flattened and excludes the record leaf.
    """

    source_witness_set_id: str
    candidate_set_hash: str
    candidate: CandidateRecord
    parser_lineage_id: str
    elaborator_lineage_id: str
    lowerer_lineage_id: str
    residual_ids: tuple[str, ...] = ()
    forbidden_shortcuts: tuple[str, ...] = ()
    candidate_claim_id: str = field(init=False)

    authorizes_mutation = False

    def __post_init__(self) -> None:
        if type(self.candidate) is not CandidateRecord:
            raise TypeError("candidate must be an exact CandidateRecord")
        object.__setattr__(
            self, "source_witness_set_id", _require_hash(self.source_witness_set_id, "source_witness_set_id")
        )
        object.__setattr__(self, "candidate_set_hash", _require_hash(self.candidate_set_hash, "candidate_set_hash"))
        object.__setattr__(self, "parser_lineage_id", _normalize_required(self.parser_lineage_id, "parser_lineage_id"))
        object.__setattr__(
            self, "elaborator_lineage_id", _normalize_required(self.elaborator_lineage_id, "elaborator_lineage_id")
        )
        object.__setattr__(
            self, "lowerer_lineage_id", _normalize_required(self.lowerer_lineage_id, "lowerer_lineage_id")
        )
        object.__setattr__(self, "residual_ids", _normalize_hash_set(self.residual_ids, "residual_ids"))
        object.__setattr__(self, "forbidden_shortcuts", _normalize_set(self.forbidden_shortcuts, "forbidden_shortcuts"))
        object.__setattr__(self, "candidate_claim_id", content_address(_DOMAIN_CANDIDATE_CLAIM, self._identity_body()))

    @property
    def candidate_id(self) -> str:
        return self.candidate.candidate_id

    @property
    def action_family(self) -> str:
        return self.candidate.action_family

    @property
    def target_address(self) -> tuple[tuple[str, str], ...]:
        return self.candidate.target_address

    @property
    def target_region(self) -> tuple[str, ...]:
        return self.candidate.target_region

    @property
    def payload_materiality_kind(self) -> PayloadMaterialityKind:
        return self.candidate.payload_materiality_kind

    @property
    def payload_materiality_commitment(self) -> str:
        return self.candidate.payload_materiality_commitment

    @property
    def effective_time_scope(self) -> EffectiveTimeScope:
        return self.candidate.effective_time_scope

    @property
    def extent_commitment(self) -> str:
        return self.candidate.extent_commitment

    @property
    def branch_id(self) -> str:
        return self.candidate.branch_id

    @property
    def authority_regime(self) -> str:
        return self.candidate.authority_regime

    @property
    def jurisdiction(self) -> str:
        return self.candidate.jurisdiction

    @property
    def expected_migration_paths(self) -> tuple[str, ...]:
        return self.candidate.expected_migration_paths

    @property
    def expected_recovery_paths(self) -> tuple[str, ...]:
        return self.candidate.expected_recovery_paths

    @property
    def expected_editorial_projection_paths(self) -> tuple[str, ...]:
        return self.candidate.expected_editorial_projection_paths

    @property
    def target_region_commitment(self) -> str:
        return self.candidate.target_region_commitment

    @property
    def operation_materiality_commitment(self) -> str:
        return self.candidate.operation_materiality_commitment

    def recompute_target_region_commitment(self) -> str:
        return self.candidate.recompute_target_region_commitment()

    def recompute_operation_materiality_commitment(self) -> str:
        return self.candidate.recompute_operation_materiality_commitment()

    def _identity_body(self) -> dict[str, JsonValue]:
        return {
            "schema": SCHEMA_CANDIDATE_CLAIM,
            "authority_plane": "evidence",
            "authorizes_mutation": False,
            "source_witness_set_id": self.source_witness_set_id,
            "candidate_set_hash": self.candidate_set_hash,
            **self.candidate._identity_body(),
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
