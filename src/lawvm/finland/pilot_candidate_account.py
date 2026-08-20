"""Pinned FI source-to-candidate account for amendment ``2000/1021``.

The account joins the already-owned source occurrence, the canonical
``ClauseParseResult``, the complete canonical-stage population, and the live
amendment temporal authority.  It captures the one interpretation the real
compiler actually produced and closes only that bounded, declared
``compiler_emitted_interpretations`` population.  It does not claim exhaustive
legal interpretation, invent rival operations, feed replay, or grant authority.

AGENTS.md §2.6a lifecycle: this is a narrow production seam over existing
carriers.  Stop at ``SourceWitnessSet → CandidateSet → CandidateClaim``; retain
the real-corpus join and fail-closed tests; replace the pinned coordinator when
a qualified general candidate producer owns the same population.
"""

from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import ClassVar, TypeAlias, cast

from lawvm.substrate.canonical_json import JsonValue
from lawvm.core.candidate_set_coverage import (
    CANDIDATE_SET_COMPLETE,
    CandidateSetCoverage,
)
from lawvm.core.clause_ast import (
    ClauseAST,
    ClauseNode,
    ItemShiftClause,
    LabelAmend,
    MetaClause,
    NamedRowClause,
    RefAmend,
    ScopedBlock,
    TextAmend,
    VerbGroup,
)
from lawvm.core.filter_result import FilterResult
from lawvm.core.ir import LegalAddress, LegalOperation
from lawvm.core.parse_witness import (
    ParseWitness,
    ResolutionWitness,
    parse_witness_to_dict,
)
from lawvm.core.promotion_chain_carriers.candidate import CandidateClaim
from lawvm.core.promotion_chain_carriers.candidate_set import CandidateRecord, CandidateSet
from lawvm.core.promotion_chain_carriers.execution_subject import (
    UnrepresentableSubjectError,
    applicability_extent_commitment,
    closed_scope_predicate_projection,
    elaborated_payload_commitment,
)
from lawvm.core.promotion_chain_carriers.hashing import (
    JsonValue,
    canonical_json_bytes,
    content_address,
    detail_commitment,
    is_content_hash,
)
from lawvm.core.promotion_chain_carriers.source_set import SourceWitnessSet
from lawvm.core.promotion_chain_carriers.types import (
    EffectiveTimeScope,
    PayloadMaterialityKind,
    PromotionResidual,
)
from lawvm.core.provenance import OperationSource
from lawvm.core.semantic_types import StructuralAction
from lawvm.core.stage_result import CoverageCertificate, StageResult
from lawvm.finland.execution_subject_adapter import (
    fi_composite_operation_projection,
    extract_closed_executable_operation,
    project_closed_elaboration_bundle,
)
from lawvm.finland.source_normalize import (
    project_source_semantic_operation,
    project_source_semantic_resolved_op,
)
from lawvm.finland.execution_subject_reconcile import FiClaimActionFamily
from lawvm.finland.effective_date_authority import FI_TYPED_ENTRY_INTO_FORCE_STEP
from lawvm.finland.effective_date_authority import (
    FixedEntryIntoForceAuthority,
    project_fixed_entry_into_force_authority,
)
from lawvm.finland.johtolause.api import ClauseParseResult
from lawvm.finland.johtolause.totality import (
    PARSE_TOTALITY_FULL,
    ParseTotalityCoverageRow,
    ParseTotalityCoverageStatus,
    ParseTotalityMode,
    ParseTotalityPolicy,
    ParseTotalityResidualKind,
    ParseTotalityResidualRow,
)
from lawvm.finland.ops import ResolvedOp
from lawvm.finland.pilot_text_occurrence import (
    FI_PILOT_AMENDING_WORK_ID,
    FI_PILOT_SOURCE_LANE,
    FI_PILOT_TARGET_WORK_ID,
    FiPilotOccurrenceResult,
    FiPilotOccurrenceScope,
)
from lawvm.finland.process_temporal_authority import AmendmentTemporalAuthority
from lawvm.finland.pilot_validation_traversal import deduplicate_nested_validation

FI_PILOT_CANDIDATE_IDENTITY_SCHEMA_VERSION = "v4"
FI_PILOT_V3_CANDIDATE_ID = (
    "sha256:85b0e5892ef30933e0984be573be1d17ba68769f3bcd76023b5d85f195c287a5"
)
FI_PILOT_V4_CANDIDATE_ID = (
    "sha256:a0575ecfdeee7aa22a12b8c03b7a193ebe825357c18c40a707ac3d4664ee8a95"
)

_ACCOUNT_DOMAIN = "lawvm.fi.pilot_candidate_account.v5"
_CANDIDATE_ID_V3_DOMAIN = "lawvm.fi.pilot_candidate_id.v3"
_CANDIDATE_ID_DOMAIN = (
    f"lawvm.fi.pilot_candidate_id.{FI_PILOT_CANDIDATE_IDENTITY_SCHEMA_VERSION}"
)
_CLAUSE_AST_PRECURSOR_DOMAIN = "lawvm.fi.pilot_clause_ast_precursor.v1"
_CLAUSE_AST_POPULATION_DOMAIN = "lawvm.fi.pilot_clause_ast_leaf_population.v1"
_GENERATOR_DOMAIN = (
    f"lawvm.fi.pilot_candidate_generator.{FI_PILOT_CANDIDATE_IDENTITY_SCHEMA_VERSION}"
)
_PARSER_OUTPUT_DOMAIN = (
    f"lawvm.fi.pilot_candidate_parser_output.{FI_PILOT_CANDIDATE_IDENTITY_SCHEMA_VERSION}"
)
_STAGE_OUTPUT_DOMAIN = "lawvm.fi.pilot_candidate_stage_output.v3"
_SOURCE_POLICY_DOMAIN = "lawvm.fi.pilot_candidate_source_policy.v1"
_RESIDUAL_DETAIL_DOMAIN = "lawvm.fi.pilot_candidate_residual_detail.v2"
_RESIDUAL_OWNERSHIP_DOMAIN = "lawvm.fi.pilot_candidate_residual_ownership.v1"
_CANDIDATE_IDENTITY_CROSSWALK_DOMAIN = (
    "lawvm.fi.pilot_candidate_identity.crosswalk.v3_to_v4"
)
_ACCOUNT_MIGRATION_DOMAIN = "lawvm.fi.pilot_candidate_account.migration.v5"

def _source_semantic_operation(operation: LegalOperation) -> LegalOperation:
    """Project source-order metadata out of one semantic operation carrier.

    Native XML positional labels are source evidence.  The Finland source
    normalization owner already removes them at replay publication; the pilot
    candidate identity must apply that same typed projection before hashing its
    operation/payload seam, otherwise parser-order metadata becomes a false
    candidate identity change.
    """

    if type(operation) is not LegalOperation:
        raise FiPilotCandidateAccountError(
            "source semantic projection requires an exact LegalOperation"
        )
    return project_source_semantic_operation(operation)


def _source_semantic_resolved_op(rop: ResolvedOp) -> ResolvedOp:
    """Carry the source-witness projection through all typed payload lanes."""

    if type(rop) is not ResolvedOp:
        raise FiPilotCandidateAccountError(
            "source semantic projection requires an exact ResolvedOp"
        )
    try:
        return project_source_semantic_resolved_op(rop)
    except TypeError as error:
        raise FiPilotCandidateAccountError(str(error)) from error

FI_PILOT_CANDIDATE_GENERATOR_RULE_ID = "fi_2000_1021_compiler_candidate_capture_v3"
FI_PILOT_CANDIDATE_V3_IDENTITY_MIGRATION_POLICY = (
    "v2_was_process_local_observation_only;"
    "no_known_persisted_v2_artifact_population_exists_to_crosswalk"
)
FI_PILOT_CANDIDATE_V4_IDENTITY_MIGRATION_RULE_ID = (
    "fi.pilot.candidate_identity.v3_to_v4.null_optional_operation_fields.v2"
)
FI_PILOT_ACCOUNT_V5_IDENTITY_MIGRATION_POLICY = (
    "v4_account_candidate_set_and_claim_were_process_local_observation_only;"
    "v5_embeds_the_explicit_candidate_v3_to_v4_three_field_absent_to_null_crosswalk;"
    "no_known_persisted_v4_account_or_derived_carrier_population_exists_to_crosswalk"
)
_FI_PILOT_RESIDUAL_OWNERSHIP_IDENTITY_POLICY = (
    "v3_account_candidate_set_and_claim_were_process_local_observation_only;"
    "v4_closes_only_the_declared_compiler_emitted_population_and_rephases_later_residuals;"
    "candidate_id_v3_semantics_are_unchanged;"
    "no_known_persisted_v3_account_population_exists_to_crosswalk"
)
FI_PILOT_PARSE_TOTALITY_UNCHECKED = "fi_pilot_parse_totality_unchecked"
FI_PILOT_SOURCE_COORDINATE_TRACE_INCOMPLETE = "fi_pilot_source_coordinate_trace_incomplete"
FI_PILOT_EXECUTION_SUBJECT_COMPATIBILITY_UNPROVED = (
    "fi_pilot_execution_subject_compatibility_unproved"
)
FI_PILOT_TEMPORAL_AUTHORITY_ESTIMATED = "fi_pilot_temporal_authority_estimated"
FI_PILOT_DEFAULT_ENACTED_BRANCH_RULE_ID = "fi.promotion.default_enacted_branch.actual.v1"
FI_PILOT_SOURCE_STAMP_JOIN_RULE_ID = "fi.pilot.parser_operation_source_stamp_join.v1"
_CANDIDATE_COVERAGE_REASON = (
    "the exact occurrence produced one grammar-owned ClauseAST leaf, "
    "one parser operation, and one clean canonical-stage operation"
)
_CANDIDATE_FORBIDDEN_SHORTCUTS = (
    "bounded_compiler_population_as_legal_interpretation_exhaustiveness",
    "candidate_account_as_replay_authorization",
    "filtered_token_span_as_exact_source_coordinate",
    "official_oracle_overlap_as_candidate_authority",
)


class FiPilotCandidateAccountError(ValueError):
    """The pinned source/parser/compiler join is malformed or inconsistent."""


class FiPilotParseTotalityIncomplete(FiPilotCandidateAccountError):
    """The exact full parse-totality gate did not close."""


class FiPilotTemporalAuthorityIncomplete(FiPilotCandidateAccountError):
    """The exact source-qualified temporal gate did not close."""


@dataclass(frozen=True, slots=True)
class FiPilotCandidateIdentityV3ToV4Crosswalk:
    """Exact semantic-equivalence row for the closed-op null-field schema delta."""

    candidate_id_before: str
    candidate_id_after: str
    prior_domain: str = _CANDIDATE_ID_V3_DOMAIN
    current_domain: str = _CANDIDATE_ID_DOMAIN
    prior_schema: str = "v3"
    current_schema: str = "v4"
    changed_paths: tuple[tuple[str, ...], ...] = (
        ("legal_operation", "target_version_dependency"),
        ("legal_operation", "text_split"),
        ("legal_operation", "parameter_update"),
    )
    rule_id: str = FI_PILOT_CANDIDATE_V4_IDENTITY_MIGRATION_RULE_ID
    crosswalk_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    effect_execution_authorization: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if (
            self.candidate_id_before != FI_PILOT_V3_CANDIDATE_ID
            or self.candidate_id_after != FI_PILOT_V4_CANDIDATE_ID
            or self.prior_domain != _CANDIDATE_ID_V3_DOMAIN
            or self.current_domain != _CANDIDATE_ID_DOMAIN
            or self.prior_schema != "v3"
            or self.current_schema != "v4"
            or self.changed_paths
            != (
                ("legal_operation", "target_version_dependency"),
                ("legal_operation", "text_split"),
                ("legal_operation", "parameter_update"),
            )
            or self.rule_id
            != FI_PILOT_CANDIDATE_V4_IDENTITY_MIGRATION_RULE_ID
        ):
            raise FiPilotCandidateAccountError(
                "candidate identity crosswalk is not the pinned v3→v4 schema row"
            )
        object.__setattr__(self, "crosswalk_root", self.recompute_crosswalk_root())

    def recompute_crosswalk_root(self) -> str:
        if (
            self.candidate_id_before != FI_PILOT_V3_CANDIDATE_ID
            or self.candidate_id_after != FI_PILOT_V4_CANDIDATE_ID
            or self.prior_domain != _CANDIDATE_ID_V3_DOMAIN
            or self.current_domain != _CANDIDATE_ID_DOMAIN
            or self.prior_schema != "v3"
            or self.current_schema != "v4"
            or self.changed_paths
            != (
                ("legal_operation", "target_version_dependency"),
                ("legal_operation", "text_split"),
                ("legal_operation", "parameter_update"),
            )
            or self.rule_id
            != FI_PILOT_CANDIDATE_V4_IDENTITY_MIGRATION_RULE_ID
        ):
            raise FiPilotCandidateAccountError(
                "candidate identity crosswalk is not the pinned v3→v4 schema row"
            )
        return content_address(
            _CANDIDATE_IDENTITY_CROSSWALK_DOMAIN,
            {
                "prior_domain": self.prior_domain,
                "current_domain": self.current_domain,
                "prior_schema": self.prior_schema,
                "current_schema": self.current_schema,
                "candidate_id_before": self.candidate_id_before,
                "candidate_id_after": self.candidate_id_after,
                "changed_paths": [list(path) for path in self.changed_paths],
                "rule_id": self.rule_id,
                "semantic_equivalence": (
                    "the current closed LegalOperation projection equals the "
                    "legacy projection after restoring exactly three absent keys "
                    "as target_version_dependency=null, text_split=null, and "
                    "parameter_update=null"
                ),
                "authorizes_mutation": False,
            },
        )


@dataclass(frozen=True, slots=True)
class FiPilotAccountV5ZeroPopulationMigration:
    """Typed v4→v5 account event embedding the candidate identity crosswalk."""

    candidate_identity_crosswalk: FiPilotCandidateIdentityV3ToV4Crosswalk
    prior_persisted_population_count: int = 0
    crosswalk_rows: tuple[tuple[str, str], ...] = ()
    migration_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    effect_execution_authorization: ClassVar[bool] = False
    candidate_identity_semantic_equivalence_checked: ClassVar[bool] = True

    def __post_init__(self) -> None:
        if (
            type(self.candidate_identity_crosswalk)
            is not FiPilotCandidateIdentityV3ToV4Crosswalk
            or self.candidate_identity_crosswalk.crosswalk_root
            != self.candidate_identity_crosswalk.recompute_crosswalk_root()
        ):
            raise FiPilotCandidateAccountError(
                "v5 account migration requires the live candidate identity crosswalk"
            )
        if (
            type(self.prior_persisted_population_count) is not int
            or self.prior_persisted_population_count != 0
            or type(self.crosswalk_rows) is not tuple
            or self.crosswalk_rows
        ):
            raise FiPilotCandidateAccountError(
                "zero-population migration cannot carry prior rows or crosswalks"
            )
        object.__setattr__(self, "migration_root", self.recompute_migration_root())

    def recompute_migration_root(self) -> str:
        if (
            type(self.candidate_identity_crosswalk)
            is not FiPilotCandidateIdentityV3ToV4Crosswalk
            or self.candidate_identity_crosswalk.crosswalk_root
            != self.candidate_identity_crosswalk.recompute_crosswalk_root()
        ):
            raise FiPilotCandidateAccountError(
                "v5 account migration requires the live candidate identity crosswalk"
            )
        if (
            type(self.prior_persisted_population_count) is not int
            or self.prior_persisted_population_count != 0
            or type(self.crosswalk_rows) is not tuple
            or self.crosswalk_rows
        ):
            raise FiPilotCandidateAccountError(
                "zero-population migration cannot carry prior rows or crosswalks"
            )
        return content_address(
            _ACCOUNT_MIGRATION_DOMAIN,
            {
                "prior_account_schema": "v4",
                "current_account_schema": "v5",
                "affected_identity_kinds": [
                    "fi_pilot_parser_output",
                    "fi_pilot_stage_output",
                    "fi_pilot_candidate_generator",
                    "fi_pilot_candidate",
                    "fi_pilot_candidate_account",
                    "candidate_set",
                    "candidate_claim",
                ],
                "candidate_identity_crosswalk_root": (
                    self.candidate_identity_crosswalk.recompute_crosswalk_root()
                ),
                "prior_persisted_population_count": (
                    self.prior_persisted_population_count
                ),
                "crosswalk_rows": [
                    list(row) for row in self.crosswalk_rows
                ],
                "migration_policy": (
                    FI_PILOT_ACCOUNT_V5_IDENTITY_MIGRATION_POLICY
                ),
                "candidate_identity_semantic_equivalence_checked": True,
                "authorizes_mutation": False,
            },
        )


class FiPilotResidualOwnerPhase(StrEnum):
    """The later proof phase that owns one non-candidate frontier."""

    SOURCE_QUALIFICATION = "source_qualification"
    EXECUTION_SUBJECT_PREPARATION = "execution_subject_preparation"


@dataclass(frozen=True, slots=True)
class FiPilotOwnedFrontierResidual:
    """A preserved v3 residual rephased outside the closed CandidateSet."""

    residual: PromotionResidual
    owner_phase: FiPilotResidualOwnerPhase
    ownership_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    effect_execution_authorization: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.residual) is not PromotionResidual:
            raise TypeError("residual must be exactly PromotionResidual")
        if type(self.owner_phase) is not FiPilotResidualOwnerPhase:
            raise TypeError("owner_phase must be a registered FI pilot phase")
        expected_phase = {
            FI_PILOT_SOURCE_COORDINATE_TRACE_INCOMPLETE: (
                FiPilotResidualOwnerPhase.SOURCE_QUALIFICATION
            ),
            FI_PILOT_EXECUTION_SUBJECT_COMPATIBILITY_UNPROVED: (
                FiPilotResidualOwnerPhase.EXECUTION_SUBJECT_PREPARATION
            ),
        }.get(self.residual.code)
        if expected_phase is None or self.owner_phase is not expected_phase:
            raise FiPilotCandidateAccountError(
                "frontier residual code is not bound to its registered owner phase"
            )
        if not self.residual.is_open_blocking:
            raise FiPilotCandidateAccountError(
                "rephased frontier residual must remain open and blocking"
            )
        if self.residual.residual_id != self.residual.recompute_id():
            raise FiPilotCandidateAccountError(
                "rephased frontier residual cached identity is stale"
            )
        object.__setattr__(
            self,
            "ownership_root",
            self.recompute_ownership_root(),
        )

    def recompute_ownership_root(self) -> str:
        return content_address(
            _RESIDUAL_OWNERSHIP_DOMAIN,
            {
                "residual_id": self.residual.recompute_id(),
                "residual_code": self.residual.code,
                "owner_phase": self.owner_phase.value,
                "migration_policy": (
                    _FI_PILOT_RESIDUAL_OWNERSHIP_IDENTITY_POLICY
                ),
                "authorizes_mutation": False,
                "grants_execution_permit": False,
                "effect_execution_authorization": False,
            },
        )


_CLAUSE_AST_LEAF_TYPES = (
    RefAmend,
    LabelAmend,
    TextAmend,
    MetaClause,
    ItemShiftClause,
    NamedRowClause,
)


@dataclass(frozen=True, slots=True)
class FiPilotClauseAstLeafRejection:
    """One actual typed AST leaf withheld from the exact pilot account."""

    node: ClauseNode
    governing_verb: StructuralAction | None
    enclosing_scope: LegalAddress | None
    reason_code: str

    authorizes_mutation: ClassVar[bool] = False
    effect_execution_authorization: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.node) not in _CLAUSE_AST_LEAF_TYPES:
            raise TypeError("node must be an exact registered ClauseAST leaf")
        if (
            self.governing_verb is not None
            and type(self.governing_verb) is not StructuralAction
        ):
            raise TypeError("governing_verb must be exactly StructuralAction or None")
        if self.enclosing_scope is not None and type(self.enclosing_scope) is not LegalAddress:
            raise TypeError("enclosing_scope must be exactly LegalAddress or None")
        if (
            type(self.reason_code) is not str
            or not self.reason_code
            or self.reason_code != self.reason_code.strip()
        ):
            raise ValueError("reason_code must be exact non-empty stripped text")


@dataclass(frozen=True, slots=True)
class FiPilotCandidateAccountRejection:
    code: str
    source_root: str
    message: str
    source_snippet: str = ""
    evidence_root: str = ""
    supplied_clause_ast: ClauseAST | None = None
    rejected_ast_leaves: tuple[FiPilotClauseAstLeafRejection, ...] = ()
    ast_structural_reasons: tuple[str, ...] = ()
    prelowering_population: FiPilotPreloweringPopulation | None = None

    authorizes_mutation: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    effect_execution_authorization: ClassVar[bool] = False
    reliance_denominator_eligible: ClassVar[bool] = False

    def __post_init__(self) -> None:
        for field_name in ("code", "source_root", "message"):
            value = getattr(self, field_name)
            if type(value) is not str or not value or value != value.strip():
                raise ValueError(f"{field_name} must be exact non-empty stripped text")
        if type(self.source_snippet) is not str or len(self.source_snippet) > 400:
            raise ValueError("source_snippet must be bounded exact text")
        if type(self.evidence_root) is not str:
            raise TypeError("evidence_root must be exact text")
        if self.evidence_root and not is_content_hash(self.evidence_root):
            raise ValueError("evidence_root must be a content address when present")
        if self.supplied_clause_ast is not None and type(self.supplied_clause_ast) is not ClauseAST:
            raise TypeError("supplied_clause_ast must be exactly ClauseAST or None")
        if type(self.rejected_ast_leaves) is not tuple or any(
            type(row) is not FiPilotClauseAstLeafRejection
            for row in self.rejected_ast_leaves
        ):
            raise TypeError(
                "rejected_ast_leaves must be an exact tuple of typed leaf rejections"
            )
        if type(self.ast_structural_reasons) is not tuple or any(
            type(reason) is not str or not reason or reason != reason.strip()
            for reason in self.ast_structural_reasons
        ):
            raise TypeError(
                "ast_structural_reasons must be exact non-empty stripped text"
            )
        if (
            self.rejected_ast_leaves or self.ast_structural_reasons
        ) and self.supplied_clause_ast is None:
            raise ValueError(
                "AST rejection accounting requires the actual supplied ClauseAST"
            )
        if (
            self.prelowering_population is not None
            and type(self.prelowering_population) is not FiPilotPreloweringPopulation
        ):
            raise TypeError(
                "prelowering_population must be exactly "
                "FiPilotPreloweringPopulation or None"
            )
        if self.prelowering_population is not None:
            live_population_root = (
                self.prelowering_population.recompute_population_root()
            )
            if self.prelowering_population.population_root != live_population_root:
                raise ValueError(
                    "prelowering_population cached identity must reconcile live"
                )
            if self.evidence_root != live_population_root:
                raise ValueError(
                    "evidence_root must bind the supplied prelowering_population"
                )


@dataclass(frozen=True, slots=True)
class FiPilotClauseAstCandidate:
    """One non-authorizing semantic leaf from the canonical FI ClauseAST."""

    occurrence_account_root: str
    occurrence_text_hash: str
    parser_input_text_hash: str
    verb_action: StructuralAction
    node_action: StructuralAction
    target_address: tuple[tuple[str, str], ...]
    anchor_address: tuple[tuple[str, str], ...]
    notes: tuple[str, ...]
    is_exception: bool
    source_tokens: tuple[int, int]
    witness_rule_id: str
    resolution_kind: str
    resolution_detail: str
    parse_witness: ParseWitness
    precursor_id: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    effect_execution_authorization: ClassVar[bool] = False
    proves_source_to_ast_complete: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not is_content_hash(self.occurrence_account_root):
            raise ValueError(
                "occurrence_account_root must be a canonical content address"
            )
        for field_name in ("occurrence_text_hash", "parser_input_text_hash"):
            if not is_content_hash(getattr(self, field_name)):
                raise ValueError(f"{field_name} must be a canonical content address")
        if type(self.verb_action) is not StructuralAction:
            raise TypeError("verb_action must be exactly StructuralAction")
        if type(self.node_action) is not StructuralAction:
            raise TypeError("node_action must be exactly StructuralAction")
        if self.verb_action is not self.node_action:
            raise ValueError("ClauseAST verb and leaf action disagree")
        for field_name in ("target_address", "anchor_address"):
            address = getattr(self, field_name)
            if type(address) is not tuple:
                raise TypeError(f"{field_name} must be an exact tuple")
            if field_name == "target_address" and not address:
                raise ValueError("target_address must be non-empty")
            if any(
                type(row) is not tuple
                or len(row) != 2
                or any(
                    type(part) is not str
                    or not part
                    or part != part.strip()
                    for part in row
                )
                for row in address
            ):
                raise ValueError(
                    f"{field_name} rows must be exact non-empty stripped text pairs"
                )
        if type(self.notes) is not tuple or any(type(note) is not str for note in self.notes):
            raise TypeError("notes must be an exact tuple of text")
        if type(self.is_exception) is not bool:
            raise TypeError("is_exception must be exactly bool")
        if (
            type(self.source_tokens) is not tuple
            or len(self.source_tokens) != 2
            or any(type(value) is not int for value in self.source_tokens)
        ):
            raise TypeError("source_tokens must be an exact two-int tuple")
        if type(self.parse_witness) is not ParseWitness:
            raise TypeError("parse_witness must be exactly ParseWitness")
        for field_name in ("witness_rule_id", "resolution_kind", "resolution_detail"):
            if type(getattr(self, field_name)) is not str:
                raise TypeError(f"{field_name} must be exact text")
        if self.witness_rule_id != self.parse_witness.rule_id:
            raise ValueError("ClauseAST witness rule differs from its typed parse witness")
        if self.parse_witness.source_span != self.source_tokens:
            raise ValueError("parse witness span disagrees with ClauseAST source tokens")
        object.__setattr__(self, "precursor_id", self.recompute_precursor_id())

    def _semantic_projection(self) -> dict[str, JsonValue]:
        return {
            "verb_action": self.verb_action.value,
            "node_action": self.node_action.value,
            "target_address": [[kind, label] for kind, label in self.target_address],
            "anchor_address": [[kind, label] for kind, label in self.anchor_address],
            "notes": list(self.notes),
            "is_exception": self.is_exception,
            "source_tokens": list(self.source_tokens),
            "witness_rule_id": self.witness_rule_id,
            "resolution_kind": self.resolution_kind,
            "resolution_detail": self.resolution_detail,
            "parse_witness": self._validated_parse_witness_projection(),
        }

    def _validated_parse_witness_projection(self) -> JsonValue:
        """Validate the nested witness at the hash-bearing carrier boundary."""

        try:
            witness = self.parse_witness
            if type(witness) is not ParseWitness:
                raise ValueError("parse_witness must be exactly ParseWitness")
            resolution = witness.resolution
            if resolution is not None and type(resolution) is not ResolutionWitness:
                raise ValueError(
                    "parse_witness resolution must be exactly ResolutionWitness"
                )
            return cast(JsonValue, parse_witness_to_dict(witness))
        except (AttributeError, TypeError, ValueError) as error:
            raise ValueError(
                "parse_witness must retain its complete typed nested structure"
            ) from error

    def recompute_precursor_id(self) -> str:
        return content_address(
            _CLAUSE_AST_PRECURSOR_DOMAIN,
            {
                "occurrence_account_root": self.occurrence_account_root,
                "occurrence_text_hash": self.occurrence_text_hash,
                "parser_input_text_hash": self.parser_input_text_hash,
                "parser_input_transform": "strip_outer_whitespace_v1",
                "semantic_leaf": self._semantic_projection(),
            },
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "precursor_id": self.recompute_precursor_id(),
            "occurrence_account_root": self.occurrence_account_root,
            "occurrence_text_hash": self.occurrence_text_hash,
            "parser_input_text_hash": self.parser_input_text_hash,
            "semantic_leaf": self._semantic_projection(),
        }


@dataclass(frozen=True, slots=True)
class FiPilotPreloweringPopulation:
    """Closed account over this parse's ClauseAST semantic-leaf denominator."""

    occurrence_account_root: str
    occurrence_text_hash: str
    parser_input_text_hash: str
    candidates: tuple[FiPilotClauseAstCandidate, ...]
    coverage: CoverageCertificate
    verb_group_count: int
    scoped_block_count: int
    population_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    effect_execution_authorization: ClassVar[bool] = False
    proves_source_to_ast_complete: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not is_content_hash(self.occurrence_account_root):
            raise ValueError(
                "occurrence_account_root must be a canonical content address"
            )
        for field_name in ("occurrence_text_hash", "parser_input_text_hash"):
            if not is_content_hash(getattr(self, field_name)):
                raise ValueError(f"{field_name} must be a canonical content address")
        if type(self.candidates) is not tuple or any(
            type(candidate) is not FiPilotClauseAstCandidate
            for candidate in self.candidates
        ):
            raise TypeError("candidates must be an exact tuple of ClauseAST candidates")
        if type(self.coverage) is not CoverageCertificate:
            raise TypeError("coverage must be exactly CoverageCertificate")
        if self.coverage.unit != "clause_ast_leaf_nodes":
            raise ValueError("coverage unit must name ClauseAST semantic leaves")
        if (
            not self.coverage.is_partition()
            or self.coverage.total != len(self.candidates)
        ):
            raise ValueError("ClauseAST leaf coverage is not an exact partition")
        for field_name in ("verb_group_count", "scoped_block_count"):
            value = getattr(self, field_name)
            if type(value) is not int or value < 0:
                raise ValueError(f"{field_name} must be a non-negative exact int")
        if any(
            candidate.occurrence_account_root != self.occurrence_account_root
            or candidate.occurrence_text_hash != self.occurrence_text_hash
            or candidate.parser_input_text_hash != self.parser_input_text_hash
            for candidate in self.candidates
        ):
            raise ValueError("ClauseAST candidate population has a foreign source binding")
        object.__setattr__(self, "population_root", self.recompute_population_root())

    def recompute_population_root(self) -> str:
        precursor_ids = tuple(
            candidate.recompute_precursor_id() for candidate in self.candidates
        )
        if any(
            candidate.precursor_id != precursor_id
            for candidate, precursor_id in zip(
                self.candidates,
                precursor_ids,
                strict=True,
            )
        ):
            raise FiPilotCandidateAccountError(
                "ClauseAST precursor cached identity is stale"
            )
        if any(
            candidate.occurrence_account_root != self.occurrence_account_root
            or candidate.occurrence_text_hash != self.occurrence_text_hash
            or candidate.parser_input_text_hash != self.parser_input_text_hash
            for candidate in self.candidates
        ):
            raise FiPilotCandidateAccountError(
                "ClauseAST precursor source binding is stale"
            )
        identity_counts: dict[str, int] = {}
        for precursor_id in precursor_ids:
            identity_counts[precursor_id] = identity_counts.get(precursor_id, 0) + 1
        duplicate_row_count = sum(
            count for count in identity_counts.values() if count > 1
        )
        expected_coverage = CoverageCertificate(
            unit="clause_ast_leaf_nodes",
            total=len(self.candidates),
            owned=len(self.candidates) - duplicate_row_count,
            violation=duplicate_row_count,
            totality_claimed=True,
        )
        if self.coverage != expected_coverage:
            raise FiPilotCandidateAccountError(
                "ClauseAST leaf coverage disagrees with live row multiplicity"
            )
        return content_address(
            _CLAUSE_AST_POPULATION_DOMAIN,
            {
                "rule_id": FI_PILOT_CANDIDATE_GENERATOR_RULE_ID,
                "denominator": "ClauseAST semantic leaf nodes for this one parse",
                "occurrence_account_root": self.occurrence_account_root,
                "occurrence_text_hash": self.occurrence_text_hash,
                "parser_input_text_hash": self.parser_input_text_hash,
                "parser_input_transform": "strip_outer_whitespace_v1",
                "verb_group_count": self.verb_group_count,
                "scoped_block_count": self.scoped_block_count,
                "coverage": {
                    "unit": self.coverage.unit,
                    "total": self.coverage.total,
                    "owned": self.coverage.owned,
                    "benign": self.coverage.benign,
                    "residual": self.coverage.residual,
                    "violation": self.coverage.violation,
                    "totality_claimed": self.coverage.totality_claimed,
                },
                "candidates": [
                    candidate.to_canonical_dict() for candidate in self.candidates
                ],
            },
        )


@dataclass(frozen=True, slots=True)
class FiPilotCandidateAccount:
    """Hash-bound, non-authorizing first-link account for the real FI pilot."""

    occurrence: FiPilotOccurrenceScope
    parse_result: ClauseParseResult
    canonical_stages: tuple[StageResult[list[ResolvedOp]], ...]
    occurrence_account_root: str
    prelowering_population: FiPilotPreloweringPopulation
    parser_output_root: str
    canonical_stage_root: str
    source_witness_set: SourceWitnessSet
    candidate_set: CandidateSet
    selected_claim: CandidateClaim
    temporal_authority: AmendmentTemporalAuthority
    frontier_residuals: tuple[FiPilotOwnedFrontierResidual, ...]
    identity_migration: FiPilotAccountV5ZeroPopulationMigration
    account_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    effect_execution_authorization: ClassVar[bool] = False
    proves_declared_compiler_candidate_population_complete: ClassVar[bool] = True
    proves_legal_interpretation_exhaustiveness: ClassVar[bool] = False
    reliance_denominator_eligible: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.occurrence) is not FiPilotOccurrenceScope:
            raise TypeError("occurrence must be exactly FiPilotOccurrenceScope")
        if type(self.parse_result) is not ClauseParseResult:
            raise TypeError("parse_result must be exactly ClauseParseResult")
        if type(self.canonical_stages) is not tuple:
            raise TypeError("canonical_stages must be an exact tuple")
        if not is_content_hash(self.occurrence_account_root):
            raise ValueError(
                "occurrence_account_root must be a canonical content address"
            )
        for field_name in ("parser_output_root", "canonical_stage_root"):
            if not is_content_hash(getattr(self, field_name)):
                raise ValueError(f"{field_name} must be a canonical content address")
        if type(self.source_witness_set) is not SourceWitnessSet:
            raise TypeError("source_witness_set must be exactly SourceWitnessSet")
        if type(self.prelowering_population) is not FiPilotPreloweringPopulation:
            raise TypeError(
                "prelowering_population must be exactly FiPilotPreloweringPopulation"
            )
        if type(self.candidate_set) is not CandidateSet:
            raise TypeError("candidate_set must be exactly CandidateSet")
        if type(self.selected_claim) is not CandidateClaim:
            raise TypeError("selected_claim must be exactly CandidateClaim")
        if type(self.temporal_authority) is not AmendmentTemporalAuthority:
            raise TypeError("temporal_authority must be exactly AmendmentTemporalAuthority")
        if type(self.frontier_residuals) is not tuple or any(
            type(item) is not FiPilotOwnedFrontierResidual
            for item in self.frontier_residuals
        ):
            raise TypeError(
                "frontier_residuals must be an exact tuple of owned residuals"
            )
        if type(self.identity_migration) is not FiPilotAccountV5ZeroPopulationMigration:
            raise TypeError(
                "identity_migration must be the exact v5 zero-population record"
            )
        object.__setattr__(self, "account_root", self.recompute_account_root())

    # The account graph is immutable, but one process boundary can reach this
    # exact carrier through many parent proof edges.  Keep the expensive live
    # reconstruction deduplicated only inside that boundary; the traversal is
    # discarded on return, so a later public validation still rechecks every
    # field (including hostile ``object.__setattr__`` tampering).
    @deduplicate_nested_validation
    def recompute_account_root(self) -> str:
        if (
            not self.occurrence.supplied_occurrence_account_reconciled
            or self.occurrence.recompute_account_root()
            != self.occurrence_account_root
        ):
            raise FiPilotCandidateAccountError(
                "account occurrence carrier is not exact and live-reconciled"
            )
        live_prelowering = _prelowering_population(
            self.occurrence,
            self.parse_result,
        )
        if type(live_prelowering) is not FiPilotPreloweringPopulation:
            raise FiPilotCandidateAccountError(
                "live parser input no longer produces the closed ClauseAST population"
            )
        if (
            live_prelowering.recompute_population_root()
            != self.prelowering_population.recompute_population_root()
        ):
            raise FiPilotCandidateAccountError(
                "stored ClauseAST population differs from live parser reconstruction"
            )
        live_parser_root, parsed_operation = _parser_output_root(
            self.occurrence,
            self.parse_result,
            live_prelowering,
        )
        if live_parser_root != self.parser_output_root:
            raise FiPilotCandidateAccountError(
                "parser output root differs from live typed reconstruction"
            )
        (
            live_stage_root,
            rop,
            elaboration_bundle,
            resolved_operation,
        ) = _stage_output(self.canonical_stages)
        if live_stage_root != self.canonical_stage_root:
            raise FiPilotCandidateAccountError(
                "canonical stage root differs from live typed reconstruction"
            )
        expected_candidate, expected_crosswalk = _derive_candidate_record(
            occurrence=self.occurrence,
            prelowering_population=live_prelowering,
            parsed_operation=parsed_operation,
            rop=rop,
            elaboration_bundle=elaboration_bundle,
            resolved_operation=resolved_operation,
            temporal_authority=self.temporal_authority,
        )
        if (
            self.prelowering_population.population_root
            != self.prelowering_population.recompute_population_root()
        ):
            raise FiPilotCandidateAccountError(
                "pre-lowering ClauseAST population cached identity is stale"
            )
        if self.prelowering_population.occurrence_account_root != self.occurrence_account_root:
            raise FiPilotCandidateAccountError(
                "pre-lowering ClauseAST population is bound to another occurrence"
            )
        if len(self.prelowering_population.candidates) != 1:
            raise FiPilotCandidateAccountError(
                "pilot account requires exactly one pre-lowering ClauseAST precursor"
            )
        if self.source_witness_set.source_witness_set_id != self.source_witness_set.recompute_id():
            raise FiPilotCandidateAccountError("source witness set cached identity is stale")
        expected_source_set = _source_witness_set(self.occurrence)
        if (
            self.source_witness_set.source_witness_set_id
            != expected_source_set.source_witness_set_id
        ):
            raise FiPilotCandidateAccountError(
                "source witness set differs from the occurrence-owned witness"
            )
        if self.candidate_set.candidate_set_hash != self.candidate_set.recompute_hash():
            raise FiPilotCandidateAccountError("candidate set cached identity is stale")
        if not self.candidate_set.recompute_mintability():
            raise FiPilotCandidateAccountError(
                "bounded compiler-emitted candidate population is not complete"
            )
        coverage = self.candidate_set.coverage
        if (
            self.candidate_set.construction_family
            != "fi_whole_section_replace_interpretation"
            or coverage.candidate_set_kind
            != "compiler_emitted_interpretations"
            or coverage.phase != "elaborate"
            or coverage.rule_id != FI_PILOT_CANDIDATE_GENERATOR_RULE_ID
            or coverage.reason != _CANDIDATE_COVERAGE_REASON
            or coverage.completeness_status != CANDIDATE_SET_COMPLETE
            or coverage.candidate_count != 1
            or coverage.candidate_ids
            != (self.selected_claim.candidate_id,)
            or coverage.selected_candidate_ids
            != (self.selected_claim.candidate_id,)
            or coverage.missing_candidate_count != 0
            or coverage.blocker_counts
            or coverage.blocker_families
            or not coverage.next_promotion_allowed
            or coverage.next_promotion_requires
            or self.candidate_set.scope_id
            != self.occurrence.binding.occurrence.occurrence_id
            or coverage.scope_id
            != self.occurrence.binding.occurrence.occurrence_id
        ):
            raise FiPilotCandidateAccountError(
                "candidate coverage differs from the exact bounded compiler population"
            )
        if self.candidate_set.residuals or self.candidate_set.all_residuals:
            raise FiPilotCandidateAccountError(
                "later proof residuals must not remain inside CandidateSet"
            )
        frontier_by_code = {
            item.residual.code: item for item in self.frontier_residuals
        }
        if (
            len(frontier_by_code) != len(self.frontier_residuals)
            or set(frontier_by_code)
            != {
                FI_PILOT_SOURCE_COORDINATE_TRACE_INCOMPLETE,
                FI_PILOT_EXECUTION_SUBJECT_COMPATIBILITY_UNPROVED,
            }
        ):
            raise FiPilotCandidateAccountError(
                "account frontier differs from the exact rephased residual set"
            )
        for item in self.frontier_residuals:
            if item.ownership_root != item.recompute_ownership_root():
                raise FiPilotCandidateAccountError(
                    "frontier residual ownership identity is stale"
                )
        expected_frontier = _frontier_residuals(
            self.occurrence_account_root,
            rop,
        )
        if tuple(
            sorted(item.recompute_ownership_root() for item in self.frontier_residuals)
        ) != tuple(
            sorted(item.recompute_ownership_root() for item in expected_frontier)
        ):
            raise FiPilotCandidateAccountError(
                "rephased frontier residual identities differ from live derivation"
            )
        if self.selected_claim.candidate_claim_id != self.selected_claim.recompute_id():
            raise FiPilotCandidateAccountError("selected claim cached identity is stale")
        if self.selected_claim.source_witness_set_id != self.source_witness_set.source_witness_set_id:
            raise FiPilotCandidateAccountError("selected claim is not bound to the source witness set")
        if self.selected_claim.candidate_set_hash != self.candidate_set.candidate_set_hash:
            raise FiPilotCandidateAccountError("selected claim is not bound to the candidate set")
        if self.candidate_set.coverage.selected_candidate_ids != (
            self.selected_claim.candidate_id,
        ):
            raise FiPilotCandidateAccountError("candidate coverage does not select exactly the claim")
        accepted = self.candidate_set.candidates.accepted_items
        if len(accepted) != 1 or accepted[0].candidate_id != self.selected_claim.candidate_id:
            raise FiPilotCandidateAccountError("selected candidate is not the sole accepted record")
        if (
            accepted[0].to_canonical_dict()
            != expected_candidate.to_canonical_dict()
        ):
            raise FiPilotCandidateAccountError(
                "selected candidate differs from live parser/stage derivation"
            )
        if (
            self.identity_migration.migration_root
            != self.identity_migration.recompute_migration_root()
            or self.identity_migration.candidate_identity_crosswalk
            != expected_crosswalk
        ):
            raise FiPilotCandidateAccountError(
                "v5 identity migration does not bind the live v3→v4 candidate crosswalk"
            )
        precursor = self.prelowering_population.candidates[0]
        if (
            precursor.node_action is not StructuralAction.REPLACE
            or precursor.target_address != accepted[0].target_address
        ):
            raise FiPilotCandidateAccountError(
                "ClauseAST precursor does not match the selected downstream candidate"
            )
        if (
            accepted[0].operation_materiality_commitment
            != self.selected_claim.operation_materiality_commitment
        ):
            raise FiPilotCandidateAccountError("selected record and claim materiality differ")
        expected_frontier_ids = tuple(
            sorted(item.residual.recompute_id() for item in self.frontier_residuals)
        )
        if self.selected_claim.residual_ids != expected_frontier_ids:
            raise FiPilotCandidateAccountError(
                "selected claim does not conserve the rephased frontier residuals"
            )
        if (
            self.selected_claim.parser_lineage_id
            != "finland.johtolause.parse_clause:grammar_owned"
            or self.selected_claim.elaborator_lineage_id
            != "finland.compile_group.elaborate_group"
            or self.selected_claim.lowerer_lineage_id
            != "finland.compile_group.lower_group"
            or self.selected_claim.forbidden_shortcuts
            != _CANDIDATE_FORBIDDEN_SHORTCUTS
        ):
            raise FiPilotCandidateAccountError(
                "selected claim lineage or forbidden-shortcut contract is not exact"
            )
        expected_generator_fingerprint = content_address(
            _GENERATOR_DOMAIN,
            {
                "rule_id": FI_PILOT_CANDIDATE_GENERATOR_RULE_ID,
                "occurrence_account_root": self.occurrence_account_root,
                "prelowering_population_root": (
                    self.prelowering_population.recompute_population_root()
                ),
                "parser_output_root": self.parser_output_root,
                "canonical_stage_root": self.canonical_stage_root,
                "captured_candidate_id": accepted[0].candidate_id,
                "branch_crosswalk_rule_id": FI_PILOT_DEFAULT_ENACTED_BRANCH_RULE_ID,
                "source_stamp_join_rule_id": FI_PILOT_SOURCE_STAMP_JOIN_RULE_ID,
                "temporal_authority": _temporal_authority_projection(
                    self.temporal_authority
                ),
            },
        )
        if self.candidate_set.generator_fingerprint != expected_generator_fingerprint:
            raise FiPilotCandidateAccountError(
                "candidate generator fingerprint disagrees with temporal authority"
            )
        return content_address(
            _ACCOUNT_DOMAIN,
            {
                "occurrence_account_root": self.occurrence_account_root,
                "prelowering_population_root": (
                    self.prelowering_population.recompute_population_root()
                ),
                "parser_output_root": self.parser_output_root,
                "canonical_stage_root": self.canonical_stage_root,
                "source_witness_set_id": self.source_witness_set.recompute_id(),
                "candidate_set_hash": self.candidate_set.recompute_hash(),
                "selected_claim_id": self.selected_claim.recompute_id(),
                "temporal_authority": _temporal_authority_projection(
                    self.temporal_authority
                ),
                "candidate_residual_ids": [],
                "frontier_residual_ownership_roots": sorted(
                    item.recompute_ownership_root()
                    for item in self.frontier_residuals
                ),
                "identity_migration_root": (
                    self.identity_migration.recompute_migration_root()
                ),
            },
        )

    @property
    def supplied_account_reconciled(self) -> bool:
        try:
            return self.account_root == self.recompute_account_root()
        except (FiPilotCandidateAccountError, TypeError, ValueError):
            return False


FiPilotCandidateAccountResult: TypeAlias = (
    FiPilotCandidateAccount | FiPilotCandidateAccountRejection
)


def _rejection(
    code: str,
    message: str,
    source_root: str,
    snippet: str = "",
    evidence_root: str = "",
    supplied_clause_ast: ClauseAST | None = None,
    rejected_ast_leaves: tuple[FiPilotClauseAstLeafRejection, ...] = (),
    ast_structural_reasons: tuple[str, ...] = (),
    prelowering_population: FiPilotPreloweringPopulation | None = None,
) -> FiPilotCandidateAccountRejection:
    return FiPilotCandidateAccountRejection(
        code=code,
        source_root=source_root or "source_unavailable",
        message=message,
        source_snippet=snippet[:400],
        evidence_root=evidence_root,
        supplied_clause_ast=supplied_clause_ast,
        rejected_ast_leaves=rejected_ast_leaves,
        ast_structural_reasons=ast_structural_reasons,
        prelowering_population=prelowering_population,
    )


def _parser_input_text_hash(parser_text: str) -> str:
    return content_address("lawvm.fi.pilot_parser_input_text.v1", parser_text)


def _prelowering_population(
    occurrence: FiPilotOccurrenceScope,
    parse_result: ClauseParseResult,
) -> FiPilotPreloweringPopulation | FiPilotCandidateAccountRejection:
    """Inventory the exact pilot AST without inventing a second AST schema."""

    if type(parse_result) is not ClauseParseResult:
        raise FiPilotCandidateAccountError(
            "parse_result must be exactly ClauseParseResult"
        )
    ast = parse_result.clause_ast
    if type(ast) is not ClauseAST:
        raise FiPilotCandidateAccountError(
            "parse result clause_ast must be exactly ClauseAST"
        )
    parser_text = occurrence.extraction.canonical_text.strip()
    if ast.source_text != parser_text:
        raise FiPilotCandidateAccountError(
            "ClauseAST source text differs from the named stripped parser input"
        )

    parser_text_hash = _parser_input_text_hash(parser_text)
    occurrence_root = occurrence.recompute_account_root()
    candidates: list[FiPilotClauseAstCandidate] = []
    rejected: list[FiPilotClauseAstLeafRejection] = []
    structural_reasons: list[str] = []
    scoped_block_count = 0

    def reject_leaf(
        node: ClauseNode,
        *,
        governing_verb: StructuralAction | None,
        enclosing_scope: LegalAddress | None,
        reason_code: str,
    ) -> None:
        rejected.append(
            FiPilotClauseAstLeafRejection(
                node=node,
                governing_verb=governing_verb,
                enclosing_scope=enclosing_scope,
                reason_code=reason_code,
            )
        )

    def _visit(
        node: object,
        *,
        governing_verb: StructuralAction | None,
        enclosing_scope: LegalAddress | None = None,
    ) -> None:
        nonlocal scoped_block_count
        if type(node) is ScopedBlock:
            block = node
            scoped_block_count += 1
            structural_reasons.append(
                "scoped_block_not_admitted_for_exact_pilot"
            )
            block_scope = block.scope
            if type(block_scope) is not LegalAddress:
                structural_reasons.append("malformed_scoped_block_scope")
                block_scope = None
            children = block.children
            if type(children) is not tuple:
                structural_reasons.append("malformed_scoped_block_children")
            if isinstance(children, (tuple, list)):
                for child in children:
                    _visit(
                        child,
                        governing_verb=governing_verb,
                        enclosing_scope=block_scope,
                    )
            return
        if type(node) not in _CLAUSE_AST_LEAF_TYPES:
            structural_reasons.append(
                "unregistered_clause_ast_leaf_runtime_type"
            )
            return

        leaf = cast(ClauseNode, node)
        reason_code = ""
        if governing_verb is None:
            reason_code = "invalid_group_verb"
        elif type(node) is not RefAmend:
            reason_code = "unsupported_semantic_leaf"
        else:
            ref = node
            if (
                type(ref.target) is not LegalAddress
                or (
                    ref.anchor is not None
                    and type(ref.anchor) is not LegalAddress
                )
            ):
                reason_code = "malformed_ref_amend_leaf"
            elif enclosing_scope is not None:
                reason_code = "scoped_block_not_admitted_for_exact_pilot"
            elif governing_verb is not ref.action:
                reason_code = "verb_leaf_action_disagreement"
            elif ref.is_exception:
                reason_code = "exception_semantics_not_carried_downstream"
            elif (
                ref.target.special is not None
                or ref.target.ordinals
                or ref.target.root is not None
                or (
                    ref.anchor is not None
                    and (
                        ref.anchor.special is not None
                        or ref.anchor.ordinals
                        or ref.anchor.root is not None
                    )
                )
            ):
                reason_code = "unrepresentable_pilot_address_shape"
            elif (
                type(ref.source_tokens) is not tuple
                or type(ref.parse_witness) is not ParseWitness
                or type(ref.witness_rule_id) is not str
            ):
                reason_code = "missing_closed_parse_witness"

        if reason_code:
            reject_leaf(
                leaf,
                governing_verb=governing_verb,
                enclosing_scope=enclosing_scope,
                reason_code=reason_code,
            )
            return

        ref = cast(RefAmend, node)
        try:
            candidates.append(
                FiPilotClauseAstCandidate(
                    occurrence_account_root=occurrence_root,
                    occurrence_text_hash=occurrence.extraction.canonical_text_hash,
                    parser_input_text_hash=parser_text_hash,
                    verb_action=cast(StructuralAction, governing_verb),
                    node_action=ref.action,
                    target_address=ref.target.path,
                    anchor_address=(
                        ref.anchor.path if ref.anchor is not None else ()
                    ),
                    notes=ref.notes,
                    is_exception=ref.is_exception,
                    source_tokens=cast(tuple[int, int], ref.source_tokens),
                    witness_rule_id=cast(str, ref.witness_rule_id),
                    resolution_kind=ref.resolution_kind or "",
                    resolution_detail=ref.resolution_detail or "",
                    parse_witness=cast(ParseWitness, ref.parse_witness),
                )
            )
        except (TypeError, ValueError):
            reject_leaf(
                ref,
                governing_verb=governing_verb,
                enclosing_scope=enclosing_scope,
                reason_code="malformed_ref_amend_leaf",
            )

    verb_groups = ast.verb_groups
    if type(verb_groups) is not tuple:
        structural_reasons.append("malformed_verb_group_population")
    if isinstance(verb_groups, (tuple, list)):
        for group in verb_groups:
            if type(group) is not VerbGroup:
                structural_reasons.append("non_verb_group_container")
                continue
            governing_verb = (
                group.verb
                if type(group.verb) is StructuralAction
                else None
            )
            if governing_verb is None:
                structural_reasons.append("invalid_group_verb")
            nodes = group.nodes
            if type(nodes) is not tuple:
                structural_reasons.append("malformed_verb_group_nodes")
            if isinstance(nodes, (tuple, list)):
                for node in nodes:
                    _visit(node, governing_verb=governing_verb)
    else:
        structural_reasons.append("unwalkable_verb_group_population")

    if rejected or structural_reasons:
        reason_codes = tuple(
            sorted(
                {
                    *(row.reason_code for row in rejected),
                    *structural_reasons,
                }
            )
        )
        return _rejection(
            "fi_pilot_clause_ast_population_rejected",
            (
                "ClauseAST leaf inventory contains rejected or malformed units; "
                f"accepted={len(candidates)} rejected={len(rejected)} "
                f"structural={len(structural_reasons)} "
                f"reasons={','.join(reason_codes)}"
            ),
            occurrence.extraction.raw_xml_root,
            parser_text,
            supplied_clause_ast=ast,
            rejected_ast_leaves=tuple(rejected),
            ast_structural_reasons=tuple(structural_reasons),
        )

    identity_counts: dict[str, int] = {}
    for candidate in candidates:
        identity_counts[candidate.precursor_id] = (
            identity_counts.get(candidate.precursor_id, 0) + 1
        )
    duplicate_row_count = sum(
        count for count in identity_counts.values() if count > 1
    )
    coverage = CoverageCertificate(
        unit="clause_ast_leaf_nodes",
        total=len(candidates),
        owned=len(candidates) - duplicate_row_count,
        violation=duplicate_row_count,
        totality_claimed=True,
    )
    return FiPilotPreloweringPopulation(
        occurrence_account_root=occurrence_root,
        occurrence_text_hash=occurrence.extraction.canonical_text_hash,
        parser_input_text_hash=parser_text_hash,
        candidates=tuple(candidates),
        coverage=coverage,
        verb_group_count=len(verb_groups),
        scoped_block_count=scoped_block_count,
    )

def _parser_output_root(
    occurrence: FiPilotOccurrenceScope,
    parse_result: ClauseParseResult,
    prelowering_population: FiPilotPreloweringPopulation,
) -> tuple[str, LegalOperation]:
    if type(parse_result) is not ClauseParseResult:
        raise FiPilotCandidateAccountError("parse_result must be exactly ClauseParseResult")
    parser_text = occurrence.extraction.canonical_text.strip()
    if parse_result.clause_ast.source_text != parser_text:
        raise FiPilotCandidateAccountError("parse result source text differs from the pinned occurrence")
    if parse_result.parser_lane != "grammar_owned" or parse_result.used_legacy_fallback:
        raise FiPilotCandidateAccountError("pilot candidate account requires the grammar-owned lane")
    if parse_result.parse_error is not None:
        raise FiPilotCandidateAccountError("pilot parse result contains an internal parse error")
    totality = _validate_parse_totality_account(parse_result, parser_text)
    if parse_result.residuals:
        raise FiPilotCandidateAccountError(
            "pilot parse result contains unowned parser residuals"
        )
    if parse_result.parse_totality_residuals:
        raise FiPilotParseTotalityIncomplete(
            "pilot parse result contains parse-totality residuals"
        )

    from lawvm.finland.johtolause import extract_legal_ops_from_parse_result

    operations = tuple(extract_legal_ops_from_parse_result(parse_result))
    if len(operations) != 1 or type(operations[0]) is not LegalOperation:
        raise FiPilotCandidateAccountError("pilot parser must emit exactly one LegalOperation")
    operation = operations[0]
    if operation.action is not StructuralAction.REPLACE or operation.target.path != (("section", "2"),):
        raise FiPilotCandidateAccountError("pilot parser output is not REPLACE section:2")
    operation_projection = fi_composite_operation_projection(
        _source_semantic_operation(operation)
    ).selected_projection
    return (
        content_address(
            _PARSER_OUTPUT_DOMAIN,
            {
                "occurrence_account_root": occurrence.recompute_account_root(),
                "occurrence_text_hash": occurrence.extraction.canonical_text_hash,
                "parser_input_rule_id": "fi_pilot_substitutions_strip_outer_whitespace_v1",
                "parser_input_text_hash": _parser_input_text_hash(parser_text),
                "prelowering_population_root": (
                    prelowering_population.recompute_population_root()
                ),
                "parser_lane": parse_result.parser_lane,
                "operation_population": [operation_projection],
                "parse_totality": totality.to_detail(),
            },
        ),
        operation,
    )


def _validate_parse_totality_account(
    parse_result: ClauseParseResult,
    parser_text: str,
) -> ParseTotalityCoverageRow:
    """Bind the totality row to this parse's exact policy, text, and residual set."""

    policy = parse_result.parse_totality_policy
    if type(policy) is not ParseTotalityPolicy:
        raise FiPilotParseTotalityIncomplete(
            "parse totality policy must be exactly ParseTotalityPolicy"
        )
    if policy != PARSE_TOTALITY_FULL:
        raise FiPilotParseTotalityIncomplete(
            "bounded candidate completeness requires PARSE_TOTALITY_FULL"
        )
    if (
        type(policy.mode) is not ParseTotalityMode
        or type(policy.sample_rate) is not int
        or policy.sample_rate <= 0
        or (
            policy.mode is not ParseTotalityMode.SAMPLED
            and policy.sample_rate != 1
        )
    ):
        raise FiPilotParseTotalityIncomplete(
            "parse totality policy fields are malformed"
        )
    coverage = parse_result.parse_totality_coverage
    if type(coverage) is not ParseTotalityCoverageRow:
        raise FiPilotParseTotalityIncomplete(
            "pilot parse result has no exact typed totality coverage"
        )
    residuals = parse_result.parse_totality_residuals
    if type(residuals) is not tuple or any(
        type(residual) is not ParseTotalityResidualRow for residual in residuals
    ):
        raise FiPilotParseTotalityIncomplete(
            "parse totality residual population is malformed"
        )

    selection = policy.selection(parser_text)
    expected_scalar_fields = {
        "policy_key": policy.cache_key_fragment(),
        "mode": policy.mode,
        "source_hash": selection.source_hash,
        "selected": selection.selected,
        "sample_rate": policy.sample_rate,
        "sample_bucket": selection.sample_bucket,
        "residual_count": len(residuals),
    }
    for field_name, expected in expected_scalar_fields.items():
        if getattr(coverage, field_name) != expected:
            raise FiPilotParseTotalityIncomplete(
                f"parse totality coverage {field_name} does not bind its policy/text/residuals"
            )
    if (
        type(coverage.mode) is not ParseTotalityMode
        or type(coverage.coverage_status) is not ParseTotalityCoverageStatus
        or type(coverage.policy_key) is not str
        or type(coverage.source_hash) is not str
        or type(coverage.selected) is not bool
        or type(coverage.checked) is not bool
        or type(coverage.sample_rate) is not int
        or type(coverage.sample_bucket) is not int
        or type(coverage.predicate_op_count) is not int
        or coverage.predicate_op_count < 0
        or type(coverage.residual_count) is not int
        or coverage.residual_count < 0
    ):
        raise FiPilotParseTotalityIncomplete(
            "parse totality coverage fields are malformed"
        )

    for residual in residuals:
        if (
            type(residual.residual_kind) is not ParseTotalityResidualKind
            or type(residual.reason_code) is not str
            or not residual.reason_code
            or type(residual.source_hash) is not str
            or residual.source_hash != selection.source_hash
            or type(residual.source_text) is not str
            or type(residual.position_start) is not int
            or type(residual.position_end) is not int
            or type(residual.unmatched_labels) is not tuple
            or any(type(label) is not str for label in residual.unmatched_labels)
            or type(residual.error) is not str
        ):
            raise FiPilotParseTotalityIncomplete(
                "parse totality residual does not bind the selected source"
            )

    if not selection.selected:
        expected_status = (
            ParseTotalityCoverageStatus.OFF
            if policy.mode is ParseTotalityMode.OFF
            else ParseTotalityCoverageStatus.SAMPLED_OUT
        )
        if (
            coverage.checked
            or coverage.coverage_status is not expected_status
            or residuals
            or coverage.predicate_op_count != 0
        ):
            raise FiPilotParseTotalityIncomplete(
                "unselected parse totality coverage carries checked evidence"
            )
    else:
        if not coverage.checked:
            raise FiPilotParseTotalityIncomplete(
                "selected parse totality coverage is marked unchecked"
            )
        if not residuals:
            expected_status = ParseTotalityCoverageStatus.CHECKED_CLEAN
        elif all(
            residual.residual_kind is ParseTotalityResidualKind.CHECK_ERROR
            for residual in residuals
        ):
            expected_status = ParseTotalityCoverageStatus.CHECK_ERROR
        else:
            expected_status = ParseTotalityCoverageStatus.CHECKED_RESIDUALS
        if coverage.coverage_status is not expected_status:
            raise FiPilotParseTotalityIncomplete(
                "parse totality coverage status disagrees with its residual population"
            )
    return coverage


def _stage_output(
    stages: tuple[StageResult[list[ResolvedOp]], ...],
) -> tuple[str, ResolvedOp, dict[str, JsonValue], LegalOperation]:
    if len(stages) != 1:
        raise FiPilotCandidateAccountError(
            f"pilot canonical stage population must contain exactly one stage, got {len(stages)}"
        )
    stage = stages[0]
    if type(stage) is not StageResult or type(stage.value) is not list:
        raise FiPilotCandidateAccountError("canonical stage must be an exact StageResult[list]")
    if len(stage.value) != 1 or type(stage.value[0]) is not ResolvedOp:
        raise FiPilotCandidateAccountError("pilot canonical stage must own exactly one ResolvedOp")
    if stage.residuals or stage.has_blocking_residual:
        raise FiPilotCandidateAccountError("pilot canonical stage contains blocking residuals")
    if not stage.coverage.is_partition() or not stage.coverage.is_clean:
        raise FiPilotCandidateAccountError("pilot canonical stage coverage is not clean and total")
    if stage.coverage.total != 1 or stage.coverage.owned != 1:
        raise FiPilotCandidateAccountError("pilot canonical stage does not own its single operation")

    rop = stage.value[0]
    address = rop.resolved_target_address
    if rop.resolved_action_type.value != "REPLACE" or address is None:
        raise FiPilotCandidateAccountError("pilot resolved operation is not a resolved REPLACE")
    if address.path != (("section", "2"),):
        raise FiPilotCandidateAccountError("pilot resolved operation does not target section:2")
    semantic_rop = _source_semantic_resolved_op(rop)
    operation = semantic_rop.op.lo
    if type(operation) is not LegalOperation:
        raise FiPilotCandidateAccountError("pilot ResolvedOp lost its exact LegalOperation")
    elaboration_bundle = project_closed_elaboration_bundle(semantic_rop)
    operation_projection = fi_composite_operation_projection(operation).selected_projection
    finding_commitments = tuple(
        content_address(
            _STAGE_OUTPUT_DOMAIN,
            {
                "kind": finding.kind,
                "role": finding.role,
                "stage": finding.stage,
                "blocking": finding.blocking,
                "source_statute": finding.source_statute,
                "detail": detail_commitment(
                    _STAGE_OUTPUT_DOMAIN,
                    cast("dict[str, object]", finding.detail),
                ),
            },
        )
        for finding in stage.findings
    )
    root = content_address(
        _STAGE_OUTPUT_DOMAIN,
        {
            "resolved_action": rop.resolved_action_type.value,
            "resolved_target": [[kind, label] for kind, label in address.path],
            "resolved_source_statute": rop.resolved_source_statute,
            "resolved_operation_id": rop.op_id,
            "legal_operation": operation_projection,
            "elaboration_bundle": elaboration_bundle,
            "coverage": {
                "unit": stage.coverage.unit,
                "total": stage.coverage.total,
                "owned": stage.coverage.owned,
                "benign": stage.coverage.benign,
                "residual": stage.coverage.residual,
                "violation": stage.coverage.violation,
                "totality_claimed": stage.coverage.totality_claimed,
            },
            "finding_commitments": list(finding_commitments),
        },
    )
    return root, rop, elaboration_bundle, operation


def _parser_owned_operation_projection(operation: LegalOperation) -> LegalOperation:
    """Project only fields the canonical clause parser owns before elaboration.

    The parser does not own the stable amendment-op id, extracted payload, or
    source stamp.  Those are added by lowering and are committed separately by
    the canonical stage root and closed elaboration bundle.  Comparing the full
    lowered operation to the parser precursor made any honest payload/id
    enrichment look like parser-semantic drift.
    """

    return replace(
        operation,
        op_id="",
        payload=None,
        source=None,
    )


def _effective_scope(
    temporal: AmendmentTemporalAuthority,
    source: OperationSource,
) -> tuple[EffectiveTimeScope, dict[str, JsonValue]]:
    if type(temporal) is not AmendmentTemporalAuthority:
        raise FiPilotCandidateAccountError(
            "candidate account requires exact AmendmentTemporalAuthority"
        )
    if temporal.typed_contingent or temporal.effective_date is None:
        raise FiPilotTemporalAuthorityIncomplete(
            "pilot effective time is unresolved or contingent"
        )
    valid_from = temporal.effective_date.isoformat()
    valid_to = temporal.expiry_date.isoformat() if temporal.expiry_date is not None else ""
    if source.effective and source.effective != valid_from:
        raise FiPilotTemporalAuthorityIncomplete(
            "operation source effective date disagrees with authority"
        )
    if source.expires and source.expires != valid_to:
        raise FiPilotTemporalAuthorityIncomplete(
            "operation source expiry date disagrees with authority"
        )
    if temporal.issue_date is not None and source.enacted:
        if source.enacted != temporal.issue_date.isoformat():
            raise FiPilotTemporalAuthorityIncomplete(
                "operation source enactment date disagrees with authority"
            )
    fixed_authority = temporal.fixed_entry_into_force_authority
    if (
        temporal.effective_step == FI_TYPED_ENTRY_INTO_FORCE_STEP
        and fixed_authority is None
    ):
        raise FiPilotTemporalAuthorityIncomplete(
            "typed effective-date step lost its source authority carrier"
        )
    if (
        fixed_authority is not None
        and temporal.effective_step != FI_TYPED_ENTRY_INTO_FORCE_STEP
    ):
        raise FiPilotTemporalAuthorityIncomplete(
            "typed source authority carrier has a non-typed effective-date step"
        )
    if fixed_authority is not None:
        if fixed_authority.source_ref != source.statute_id:
            raise FiPilotTemporalAuthorityIncomplete(
                "typed effective-date authority source disagrees with operation source"
            )
        if fixed_authority.effective_date != temporal.effective_date:
            raise FiPilotTemporalAuthorityIncomplete(
                "typed source authority date disagrees with temporal authority"
            )
        if fixed_authority.activation_rule != temporal.primary_activation_rule:
            raise FiPilotTemporalAuthorityIncomplete(
                "typed source activation rule disagrees with temporal authority"
            )
    temporal_projection = _temporal_authority_projection(temporal)
    return EffectiveTimeScope(valid_from=valid_from, valid_to=valid_to), temporal_projection


def _temporal_authority_projection(
    temporal: AmendmentTemporalAuthority,
) -> dict[str, JsonValue]:
    activation = temporal.primary_activation_rule
    valid_to = temporal.expiry_date.isoformat() if temporal.expiry_date is not None else ""
    return {
        "effective_step": temporal.effective_step,
        "effective_date": temporal.effective_date.isoformat() if temporal.effective_date else "",
        "expiry_date": valid_to,
        "issue_date": temporal.issue_date.isoformat() if temporal.issue_date else "",
        "typed_contingent": temporal.typed_contingent,
        "activation_rule": {
            "kind": activation.kind,
            "effective_date": activation.effective_date,
            "condition_ref": activation.condition_ref,
            "raw_text": activation.raw_text,
        },
        "fixed_entry_into_force_authority": _fixed_authority_projection(
            temporal.fixed_entry_into_force_authority
        ),
    }


def _fixed_authority_projection(
    authority: FixedEntryIntoForceAuthority | None,
) -> JsonValue:
    return cast(JsonValue, project_fixed_entry_into_force_authority(authority))


def _promotion_branch_id(source: OperationSource) -> str:
    if source.branch_id:
        return source.branch_id
    if (
        source.authority_layer == "enacted"
        and source.legal_status == "commenced"
        and not source.scenario_id
    ):
        # Promotion/substrate vocabulary names core's empty default-enacted branch
        # ``actual``.  This is an explicit representation crosswalk, not a fallback.
        return "actual"
    raise FiPilotCandidateAccountError(
        "operation source has no representable promotion branch identity"
    )


def _source_witness_set(occurrence: FiPilotOccurrenceScope) -> SourceWitnessSet:
    return SourceWitnessSet(
        records=(occurrence.source_witness_record,),
        source_policy_fingerprint=content_address(
            _SOURCE_POLICY_DOMAIN,
            {
                "policy_id": "fi.pilot.enacted_amendment_source.v1",
                "required_source_role": "amendment",
                "required_source_lane": FI_PILOT_SOURCE_LANE,
                "target_work_id": FI_PILOT_TARGET_WORK_ID,
            },
        ),
    )


def _derive_candidate_record(
    *,
    occurrence: FiPilotOccurrenceScope,
    prelowering_population: FiPilotPreloweringPopulation,
    parsed_operation: LegalOperation,
    rop: ResolvedOp,
    elaboration_bundle: dict[str, JsonValue],
    resolved_operation: LegalOperation,
    temporal_authority: AmendmentTemporalAuthority,
) -> tuple[CandidateRecord, FiPilotCandidateIdentityV3ToV4Crosswalk]:
    """Rebuild the sole bounded candidate from its live typed owners."""

    if parsed_operation != _parser_owned_operation_projection(
        resolved_operation
    ):
        raise FiPilotCandidateAccountError(
            "canonical resolved operation changes parser-owned fields beyond "
            "the declared id/payload/source elaboration"
        )
    if rop.resolved_source_statute != FI_PILOT_AMENDING_WORK_ID:
        raise FiPilotCandidateAccountError(
            "resolved operation has the wrong source statute"
        )
    source = resolved_operation.source
    if type(source) is not OperationSource:
        raise FiPilotCandidateAccountError(
            "resolved LegalOperation has no exact OperationSource"
        )
    scope, temporal_projection = _effective_scope(
        temporal_authority,
        source,
    )
    payload_commitment = elaborated_payload_commitment(elaboration_bundle)
    payload_kind_value = elaboration_bundle["payload_materiality_kind"]
    if payload_kind_value != PayloadMaterialityKind.PAYLOAD.value:
        raise FiPilotCandidateAccountError(
            "pinned whole-section replacement does not carry payload materiality"
        )
    payload_kind = PayloadMaterialityKind(payload_kind_value)
    extent_commitment = applicability_extent_commitment(
        closed_scope_predicate_projection(resolved_operation.applicability)
    )
    identity_body: dict[str, JsonValue] = {
        "occurrence_account_root": occurrence.recompute_account_root(),
        "clause_ast_precursor_id": (
            prelowering_population.candidates[0].recompute_precursor_id()
        ),
        "prelowering_population_root": (
            prelowering_population.recompute_population_root()
        ),
        "legal_operation": fi_composite_operation_projection(
            _source_semantic_operation(resolved_operation)
        ).selected_projection,
        "elaboration_bundle": elaboration_bundle,
        "effective_time_scope": scope.to_canonical_dict(),
        "temporal_authority": temporal_projection,
    }
    candidate_id, identity_crosswalk = _candidate_identity_v3_to_v4(identity_body)
    if candidate_id != FI_PILOT_V4_CANDIDATE_ID:
        raise FiPilotCandidateAccountError(
            "live candidate identity differs from the pinned v4 semantic identity"
        )
    return (
        CandidateRecord(
            candidate_id=candidate_id,
            action_family=FiClaimActionFamily.REPLACE.value,
            target_address=(("section", "2"),),
            target_region=("section:2",),
            payload_materiality_kind=payload_kind,
            payload_materiality_commitment=payload_commitment,
            effective_time_scope=scope,
            extent_commitment=extent_commitment,
            branch_id=_promotion_branch_id(source),
            authority_regime=source.authority_layer,
            jurisdiction="fi",
        ),
        identity_crosswalk,
    )


def _candidate_identity_v3_to_v4(
    current_body: dict[str, JsonValue],
) -> tuple[str, FiPilotCandidateIdentityV3ToV4Crosswalk]:
    """Prove and bind the three-field v3→v4 projection delta from one live preimage."""

    legal_operation = current_body.get("legal_operation")
    if type(legal_operation) is not dict:
        raise FiPilotCandidateAccountError(
            "candidate identity requires an exact closed LegalOperation projection"
        )
    legal_operation_dict = cast(dict[str, JsonValue], legal_operation)
    required_null_fields = (
        "target_version_dependency",
        "text_split",
        "parameter_update",
    )
    if any(
        field_name not in legal_operation_dict
        or legal_operation_dict[field_name] is not None
        for field_name in required_null_fields
    ):
        raise FiPilotCandidateAccountError(
            "v3→v4 identity migration applies only to exact null "
            "target_version_dependency, text_split, and parameter_update"
        )
    legacy_operation = dict(legal_operation_dict)
    removed = tuple(
        legacy_operation.pop(field_name) for field_name in required_null_fields
    )
    if (
        any(item is not None for item in removed)
        or len(legal_operation_dict) != len(legacy_operation) + len(required_null_fields)
    ):
        raise FiPilotCandidateAccountError(
            "candidate identity migration must remove exactly three null fields"
        )
    legacy_body = dict(current_body)
    legacy_body["legal_operation"] = legacy_operation
    reconstructed_body = dict(legacy_body)
    reconstructed_operation = dict(legacy_operation)
    for field_name in required_null_fields:
        reconstructed_operation[field_name] = None
    reconstructed_body["legal_operation"] = reconstructed_operation
    if canonical_json_bytes(reconstructed_body) != canonical_json_bytes(current_body):
        raise FiPilotCandidateAccountError(
            "candidate identity preimages differ beyond the declared absent→null field"
        )
    prior_id = content_address(_CANDIDATE_ID_V3_DOMAIN, legacy_body)
    current_id = content_address(_CANDIDATE_ID_DOMAIN, current_body)
    if prior_id != FI_PILOT_V3_CANDIDATE_ID:
        raise FiPilotCandidateAccountError(
            "live candidate identity differs from the pinned v3 semantic identity"
        )
    if current_id != FI_PILOT_V4_CANDIDATE_ID:
        raise FiPilotCandidateAccountError(
            "live candidate identity differs from the pinned v4 semantic identity"
        )
    crosswalk = FiPilotCandidateIdentityV3ToV4Crosswalk(
        candidate_id_before=prior_id,
        candidate_id_after=current_id,
    )
    return current_id, crosswalk


def _residual(code: str, occurrence_root: str, reason: str) -> PromotionResidual:
    return PromotionResidual(
        code=code,
        blocking=True,
        open=True,
        subject_id=occurrence_root,
        detail_hash=detail_commitment(
            _RESIDUAL_DETAIL_DOMAIN,
            {"reason": reason, "source_statute": FI_PILOT_AMENDING_WORK_ID},
        ),
    )


def _frontier_residuals(
    occurrence_root: str,
    rop: ResolvedOp,
) -> tuple[FiPilotOwnedFrontierResidual, ...]:
    compatibility_reason = "execution-subject compatibility has not been evaluated"
    try:
        extract_closed_executable_operation(rop)
    except UnrepresentableSubjectError as exc:
        compatibility_reason = f"{exc.code.value}: {str(exc)[:240]}"
    else:
        compatibility_reason = (
            "closed projection exists, but claim/member reconciliation is not yet proved"
        )
    return (
        FiPilotOwnedFrontierResidual(
            residual=_residual(
                FI_PILOT_SOURCE_COORDINATE_TRACE_INCOMPLETE,
                occurrence_root,
                "ParseWitness carries filtered-token coordinates, not an exact occurrence crosswalk",
            ),
            owner_phase=FiPilotResidualOwnerPhase.SOURCE_QUALIFICATION,
        ),
        FiPilotOwnedFrontierResidual(
            residual=_residual(
                FI_PILOT_EXECUTION_SUBJECT_COMPATIBILITY_UNPROVED,
                occurrence_root,
                compatibility_reason,
            ),
            owner_phase=(
                FiPilotResidualOwnerPhase.EXECUTION_SUBJECT_PREPARATION
            ),
        ),
    )


def build_fi_2000_1021_candidate_account(
    occurrence_result: FiPilotOccurrenceResult | None,
    parse_result: ClauseParseResult | None,
    canonical_stages: tuple[StageResult[list[ResolvedOp]], ...],
    temporal_authority: AmendmentTemporalAuthority | None,
) -> FiPilotCandidateAccountResult:
    """Join the real source/parser/compiler seam into the existing first link."""

    source_root = (
        occurrence_result.extraction.raw_xml_root
        if type(occurrence_result) is FiPilotOccurrenceScope
        else "source_unavailable"
    )
    if type(occurrence_result) is not FiPilotOccurrenceScope:
        return _rejection(
            "fi_pilot_candidate_occurrence_unavailable",
            "candidate account requires the reconciled pinned source occurrence",
            source_root,
        )
    occurrence = occurrence_result
    if not occurrence.supplied_occurrence_account_reconciled:
        return _rejection(
            "fi_pilot_candidate_occurrence_unreconciled",
            "candidate account source occurrence failed live reconciliation",
            source_root,
            occurrence.extraction.canonical_text,
        )
    prelowering_evidence_root = ""
    prelowering_population_for_rejection: FiPilotPreloweringPopulation | None = None
    try:
        if not isinstance(canonical_stages, tuple):
            raise FiPilotCandidateAccountError("canonical_stages must be an exact tuple")
        if type(parse_result) is not ClauseParseResult:
            raise FiPilotCandidateAccountError(
                "parse_result must be exactly ClauseParseResult"
            )
        prelowering_result = _prelowering_population(
            occurrence,
            parse_result,
        )
        if type(prelowering_result) is FiPilotCandidateAccountRejection:
            return prelowering_result
        prelowering_population = cast(
            FiPilotPreloweringPopulation,
            prelowering_result,
        )
        prelowering_evidence_root = (
            prelowering_population.recompute_population_root()
        )
        prelowering_population_for_rejection = prelowering_population
        if (
            len(prelowering_population.candidates) != 1
            or not prelowering_population.coverage.is_clean
        ):
            return _rejection(
                "fi_pilot_clause_ast_population_rejected",
                (
                    "the exact pilot requires one unique owned ClauseAST leaf; "
                    f"observed {len(prelowering_population.candidates)} leaves and "
                    f"{prelowering_population.coverage.violation} violations"
                ),
                source_root,
                occurrence.extraction.canonical_text,
                prelowering_population.recompute_population_root(),
                prelowering_population=prelowering_population,
            )
        parser_root, parsed_operation = _parser_output_root(
            occurrence,
            parse_result,
            prelowering_population,
        )
        stage_root, rop, elaboration_bundle, resolved_operation = _stage_output(
            canonical_stages
        )
        source = resolved_operation.source
        if type(source) is not OperationSource:
            raise FiPilotCandidateAccountError("resolved LegalOperation has no exact OperationSource")

        if cast(AmendmentTemporalAuthority, temporal_authority).effective_step not in {
            "metadata",
            "separate_commencement_law",
            FI_TYPED_ENTRY_INTO_FORCE_STEP,
        }:
            raise FiPilotTemporalAuthorityIncomplete(
                "effective time uses an unqualified derivation step: "
                f"{cast(AmendmentTemporalAuthority, temporal_authority).effective_step}"
            )
        _scope, temporal_projection = _effective_scope(
            cast(AmendmentTemporalAuthority, temporal_authority),
            source,
        )
        occurrence_root = occurrence.recompute_account_root()
        primary, identity_crosswalk = _derive_candidate_record(
            occurrence=occurrence,
            prelowering_population=prelowering_population,
            parsed_operation=parsed_operation,
            rop=rop,
            elaboration_bundle=elaboration_bundle,
            resolved_operation=resolved_operation,
            temporal_authority=cast(
                AmendmentTemporalAuthority,
                temporal_authority,
            ),
        )

        frontier_residuals = _frontier_residuals(occurrence_root, rop)
        totality = parse_result.parse_totality_coverage
        if totality is None:
            raise FiPilotCandidateAccountError("parse totality carrier disappeared")
        if (
            totality.coverage_status is not ParseTotalityCoverageStatus.CHECKED_CLEAN
            or not totality.checked
        ):
            raise FiPilotParseTotalityIncomplete(
                "production parse totality policy did not independently check "
                "this occurrence"
            )

        source_set = _source_witness_set(occurrence)
        generator_fingerprint = content_address(
            _GENERATOR_DOMAIN,
            {
                "rule_id": FI_PILOT_CANDIDATE_GENERATOR_RULE_ID,
                "occurrence_account_root": occurrence_root,
                "prelowering_population_root": (
                    prelowering_population.recompute_population_root()
                ),
                "parser_output_root": parser_root,
                "canonical_stage_root": stage_root,
                "captured_candidate_id": primary.candidate_id,
                "branch_crosswalk_rule_id": FI_PILOT_DEFAULT_ENACTED_BRANCH_RULE_ID,
                "source_stamp_join_rule_id": FI_PILOT_SOURCE_STAMP_JOIN_RULE_ID,
                "temporal_authority": temporal_projection,
            },
        )
        coverage = CandidateSetCoverage(
            scope_id=occurrence.binding.occurrence.occurrence_id,
            candidate_set_kind="compiler_emitted_interpretations",
            phase="elaborate",
            rule_id=FI_PILOT_CANDIDATE_GENERATOR_RULE_ID,
            reason=_CANDIDATE_COVERAGE_REASON,
            completeness_status=CANDIDATE_SET_COMPLETE,
            candidate_count=1,
            candidate_ids=(primary.candidate_id,),
            missing_candidate_count=0,
            selected_candidate_ids=(primary.candidate_id,),
            blocker_counts={},
            blocker_families=(),
            next_promotion_allowed=True,
            next_promotion_requires=(),
        )
        candidate_set = CandidateSet(
            construction_family="fi_whole_section_replace_interpretation",
            scope_id=occurrence.binding.occurrence.occurrence_id,
            candidates=FilterResult(accepted_items=(primary,)),
            coverage=coverage,
            generator_fingerprint=generator_fingerprint,
            residuals=(),
        )
        claim = CandidateClaim(
            source_witness_set_id=source_set.source_witness_set_id,
            candidate_set_hash=candidate_set.candidate_set_hash,
            candidate_id=primary.candidate_id,
            action_family=primary.action_family,
            target_address=primary.target_address,
            target_region=primary.target_region,
            payload_materiality_kind=primary.payload_materiality_kind,
            payload_materiality_commitment=primary.payload_materiality_commitment,
            effective_time_scope=primary.effective_time_scope,
            extent_commitment=primary.extent_commitment,
            branch_id=primary.branch_id,
            authority_regime=primary.authority_regime,
            jurisdiction=primary.jurisdiction,
            parser_lineage_id="finland.johtolause.parse_clause:grammar_owned",
            elaborator_lineage_id="finland.compile_group.elaborate_group",
            lowerer_lineage_id="finland.compile_group.lower_group",
            residual_ids=tuple(
                sorted(
                    item.residual.residual_id
                    for item in frontier_residuals
                )
            ),
            forbidden_shortcuts=_CANDIDATE_FORBIDDEN_SHORTCUTS,
        )
        return FiPilotCandidateAccount(
            occurrence=occurrence,
            parse_result=parse_result,
            canonical_stages=canonical_stages,
            occurrence_account_root=occurrence_root,
            prelowering_population=prelowering_population,
            parser_output_root=parser_root,
            canonical_stage_root=stage_root,
            source_witness_set=source_set,
            candidate_set=candidate_set,
            selected_claim=claim,
            temporal_authority=cast(
                AmendmentTemporalAuthority,
                temporal_authority,
            ),
            frontier_residuals=tuple(frontier_residuals),
            identity_migration=FiPilotAccountV5ZeroPopulationMigration(
                candidate_identity_crosswalk=identity_crosswalk,
            ),
        )
    except FiPilotParseTotalityIncomplete as exc:
        return _rejection(
            FI_PILOT_PARSE_TOTALITY_UNCHECKED,
            f"source/parser/compiler candidate join rejected: {str(exc)[:240]}",
            source_root,
            occurrence.extraction.canonical_text,
            prelowering_evidence_root,
            prelowering_population=prelowering_population_for_rejection,
        )
    except FiPilotTemporalAuthorityIncomplete as exc:
        return _rejection(
            FI_PILOT_TEMPORAL_AUTHORITY_ESTIMATED,
            f"source/parser/compiler candidate join rejected: {str(exc)[:240]}",
            source_root,
            occurrence.extraction.canonical_text,
            prelowering_evidence_root,
            prelowering_population=prelowering_population_for_rejection,
        )
    except (FiPilotCandidateAccountError, TypeError, ValueError) as exc:
        return _rejection(
            "fi_pilot_candidate_join_rejected",
            f"source/parser/compiler candidate join rejected: {str(exc)[:240]}",
            source_root,
            occurrence.extraction.canonical_text,
            prelowering_evidence_root,
            prelowering_population=prelowering_population_for_rejection,
        )


__all__ = [
    "FI_PILOT_CANDIDATE_GENERATOR_RULE_ID",
    "FI_PILOT_CANDIDATE_IDENTITY_SCHEMA_VERSION",
    "FI_PILOT_CANDIDATE_V3_IDENTITY_MIGRATION_POLICY",
    "FI_PILOT_V3_CANDIDATE_ID",
    "FI_PILOT_V4_CANDIDATE_ID",
    "FI_PILOT_CANDIDATE_V4_IDENTITY_MIGRATION_RULE_ID",
    "FI_PILOT_ACCOUNT_V5_IDENTITY_MIGRATION_POLICY",
    "FI_PILOT_DEFAULT_ENACTED_BRANCH_RULE_ID",
    "FI_PILOT_EXECUTION_SUBJECT_COMPATIBILITY_UNPROVED",
    "FI_PILOT_PARSE_TOTALITY_UNCHECKED",
    "FI_PILOT_SOURCE_COORDINATE_TRACE_INCOMPLETE",
    "FI_PILOT_SOURCE_STAMP_JOIN_RULE_ID",
    "FI_PILOT_TEMPORAL_AUTHORITY_ESTIMATED",
    "FiPilotCandidateAccount",
    "FiPilotCandidateAccountError",
    "FiPilotCandidateAccountRejection",
    "FiPilotCandidateAccountResult",
    "FiPilotCandidateIdentityV3ToV4Crosswalk",
    "FiPilotAccountV5ZeroPopulationMigration",
    "FiPilotClauseAstCandidate",
    "FiPilotOwnedFrontierResidual",
    "FiPilotPreloweringPopulation",
    "FiPilotParseTotalityIncomplete",
    "FiPilotResidualOwnerPhase",
    "FiPilotTemporalAuthorityIncomplete",
    "build_fi_2000_1021_candidate_account",
]
