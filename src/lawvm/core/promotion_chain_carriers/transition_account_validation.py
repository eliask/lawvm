"""Fail-closed preflight for the v2 transition-account input seam.

This module cannot emit replay authority.  Its clean process-local receipt
passes the detached typed content from the second stable capture to the
canonical account owner, which emits a private RC compact commitment with a
bounded codec. The commitment is not a self-contained proof and contains no
validation provenance; the receipt remains process-local. This seam closes the
checkpoint/context/state
selection join first; later account-local checks extend the same fail-closed
result.
"""

from datetime import date
from collections import Counter
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING, ClassVar

from lawvm.substrate.canonical_json import JsonValue

from lawvm.core.filter_result import FilterResult, PendingItem, RejectedItem
from lawvm.core.canonical_intent import ExecutionContract
from lawvm.core.ir import (
    IRNode,
    LegalAddress,
    LegalOperation,
    ParameterUpdateSpec,
    ScopePredicate,
    TargetVersionDependency,
    TextPatchSpec,
    TextSelector,
    TextSplitChildSpec,
    TextSplitSpec,
)
from lawvm.core.mutation_boundary import (
    TreePath,
    tree_path_to_diagnostic_string,
    validate_tree_path,
)
from lawvm.core.mutation_boundary_proof import (
    MutationBoundaryProof,
    build_per_op_transition_boundary_proof,
)
from lawvm.core.observed_write_audit import build_observed_write_audit
from lawvm.core.occupancy import (
    OccupancyPolicy,
    OccupancyTransition,
    SlotIdentity,
    SlotState,
)
from lawvm.core.parse_witness import ParseWitness, ResolutionWitness
from lawvm.core.phase_result import Finding
from lawvm.core.provenance import ExpiryOverride, OperationSource, SourceAnchor
from lawvm.core.provenance_graph import ArtifactRef
from lawvm.core.range_migration import RangeMigrationSpec, RangeMigrationStep
from lawvm.core.scope_confidence import (
    ScopeConfidence,
    UnregisteredScopeConfidence,
)
from lawvm.core.stage_result import CoverageCertificate
from lawvm.substrate.canonical_json import canonical_json_bytes, nfc
from lawvm.substrate.roots import leaf_hash
from lawvm.substrate.selection import SelectionProfile

from .commitments import (
    PinnedStateCheckpointV2,
    SemanticRegistrySnapshot,
    StableCaptureBoundary,
    StableCaptureGenerationChanged,
    TransitionContextDescriptorV2,
)
from .candidate import CandidateClaim
from .candidate_set import CandidateRecord
from .execution_subject import (
    ExecutionSubjectDescriptor,
    ExecutionSubjectMember,
    SubjectKind,
    _as_list,
    _as_mapping,
    _require_str,
    closed_legal_operation_projection,
)
from .hashing import (
        _DOMAIN_TRANSITION_OCCURRENCE_PENDING_DETAIL,
    _DOMAIN_TRANSITION_SELECTION_COORDINATES,
    canonical_json_hash,
    is_content_hash,
)
from .state_snapshot import (
    IRStateSnapshotError,
    ImmutableIRStateSnapshot,
    SCHEMA_IR_STATE_SNAPSHOT,
)
from .transition_account import (
    AcceptedAccountItem,
    AuthorizedNoOpDisposition,
    ClosedOperationSubjectRecord,
    FindingAccountProjection,
    LandedWriteAccountRecordIdentityStale,
    MigrationAccountRecord,
    MutationBoundaryProofAccountRecord,
    ObservedWriteAuditAccountRecord,
    OccupancyProofRecord,
    ResolverBindingAccountRecord,
    ResolverBindingAccountRecordIdentityStale,
    _TransitionAccountContentRC0,
    _TransitionAccountRC0,
    WriteReceiptAccountRecord,
    capture_observed_write_audit_account_record,
    capture_finding_account_projection,
    capture_resolver_binding_account_record,
    capture_write_receipt_account_record,
)
from .types import (
    DependencyHead,
    EffectiveTimeScope,
    PayloadMaterialityKind,
    ProofCheckStatus,
    PromotionResidual,
)
from lawvm.core.totalization import NoopIdempotent

if TYPE_CHECKING:
    from lawvm.core.execution_authorization import ExecutionAuthorization

_DOMAIN_TRANSITION_ACCOUNT_PREFLIGHT_REJECTION = (
    "promotion_transition_account_preflight_rejection.v1"
)
_DOMAIN_TRANSITION_ACCOUNT_VALIDATION_RESULT_RC0 = (
    "promotion_transition_account_validation_result.rc0"
)
_SCHEMA_TRANSITION_ACCOUNT_VALIDATION_RESULT_RC0 = (
    "lawvm.transition_account_validation_result.rc0"
)
TRANSITION_ACCOUNT_VALIDATOR_PROTOCOL_RC0 = (
    "lawvm.transition_account_validator.rc0"
)
_TRANSITION_SELECTION_RECIPE = "promotion_transition_selection_coordinates.v1"
_MAX_DIAGNOSTIC_LENGTH = 400
_ACCOUNT_LOCAL_SUBJECT_COVERAGE_UNIT = "account_local_execution_subject_members"
_TRANSITION_OCCURRENCE_PENDING_CODE = "transition_occurrence_pending"
_MAX_ACCOUNT_LOCAL_SUBJECT_MEMBERS = 100_000
_MAX_ACCOUNT_LOCAL_PENDING_MIRRORS = 100_000
_MAX_OCCURRENCE_METADATA_LENGTH = 400
_MAX_COVERAGE_UNIT_LENGTH = 100
_MAX_ACCOUNT_LOCAL_LANDED_WRITES = 100_000
_MAX_ACCOUNT_LOCAL_LANDED_STATE_NODES = 1_000_000
_MAX_ACCOUNT_LOCAL_FINDINGS = 100_000
TRANSITION_ACCOUNT_PREFLIGHT_PROFILE_ID = (
    "lawvm.transition_account_preflight.closed_structural_no_migration.rc0"
)
TRANSITION_ACCOUNT_VALIDATION_PROFILE_RC0 = (
    "lawvm.transition_account_validation.singleton_all_write.rc0"
)
TRANSITION_ACCOUNT_VALIDATION_ORDERED_MULTI_MEMBER_ALL_WRITE_PROFILE_RC0 = (
    "lawvm.transition_account_validation.ordered_multi_member_all_write.rc0"
)
TRANSITION_ACCOUNT_VALIDATION_ORDERED_MULTI_MEMBER_ONE_AUTHORIZED_NOOP_PROFILE_RC0 = (
    "lawvm.transition_account_validation.ordered_multi_member_one_authorized_noop.rc0"
)

def occupancy_slot_identity_for_resolver_path(target_path: TreePath) -> SlotIdentity:
    """Project one exact resolver path into the account's occupancy slot identity."""

    issues = validate_tree_path(
        target_path,
        field_name="occupancy resolver target path",
        allow_root=False,
    )
    if issues:
        raise ValueError("; ".join(issues))
    parent_path = tuple(
        canonical_json_bytes([step[0], step[1]]).decode("utf-8")
        for step in target_path[:-1]
    )
    kind, label = target_path[-1]
    return SlotIdentity(parent_path=parent_path, kind=kind, label=label)


def _bounded_diagnostic(value: JsonValue) -> str:
    if type(value) is not str:
        return f"<type:{type(value).__name__}>"
    if (
        not value
        or len(value) > _MAX_DIAGNOSTIC_LENGTH
        or value != value.strip()
        or value != nfc(value)
    ):
        return "<noncanonical-or-oversized>"
    return value


def _canonical_required(value: JsonValue, field_name: str) -> str:
    if type(value) is not str:
        raise TypeError(f"{field_name} must be exactly str")
    if not value or value != value.strip() or value != nfc(value):
        raise ValueError(f"{field_name} must be non-empty canonical NFC text")
    return value


def _canonical_optional(value: JsonValue, field_name: str) -> str:
    if type(value) is not str:
        raise TypeError(f"{field_name} must be exactly str")
    if value != value.strip() or value != nfc(value):
        raise ValueError(f"{field_name} must be canonical NFC text")
    return value


def _bounded_occurrence_text(value: JsonValue, field_name: str, *, required: bool) -> str:
    text = (
        _canonical_required(value, field_name)
        if required
        else _canonical_optional(value, field_name)
    )
    if len(text) > _MAX_OCCURRENCE_METADATA_LENGTH:
        raise ValueError(
            f"{field_name} exceeds {_MAX_OCCURRENCE_METADATA_LENGTH} characters"
        )
    return text


def _owned_ref(value: JsonValue, field_name: str, artifact_type: str) -> ArtifactRef:
    if type(value) is not ArtifactRef:
        raise TypeError(f"{field_name} must be exactly ArtifactRef")
    if value.artifact_type != artifact_type:
        raise ValueError(f"{field_name}.artifact_type must be {artifact_type!r}")
    artifact_id = _canonical_required(value.artifact_id, f"{field_name}.artifact_id")
    content_hash = _canonical_required(value.content_hash, f"{field_name}.content_hash")
    if not is_content_hash(content_hash):
        raise ValueError(f"{field_name}.content_hash must be a canonical content hash")
    return ArtifactRef(
        artifact_type=artifact_type,
        artifact_id=artifact_id,
        content_hash=content_hash,
    )


def _owned_untyped_ref(value: JsonValue, field_name: str) -> ArtifactRef:
    if type(value) is not ArtifactRef:
        raise TypeError(f"{field_name} must be exactly ArtifactRef")
    artifact_type = _canonical_required(
        value.artifact_type, f"{field_name}.artifact_type"
    )
    return _owned_ref(value, field_name, artifact_type)


def _owned_profile(value: JsonValue, field_name: str) -> SelectionProfile:
    if type(value) is not SelectionProfile:
        raise TypeError(f"{field_name} must be exactly SelectionProfile")
    return SelectionProfile(
        profile_id=_canonical_required(value.profile_id, f"{field_name}.profile_id"),
        effect_date_axis=_canonical_required(
            value.effect_date_axis, f"{field_name}.effect_date_axis"
        ),
        account_axis=_canonical_required(
            value.account_axis, f"{field_name}.account_axis"
        ),
        branch_axis=_canonical_required(
            value.branch_axis, f"{field_name}.branch_axis"
        ),
        scope_policy=_canonical_required(
            value.scope_policy, f"{field_name}.scope_policy"
        ),
        contingency_policy=_canonical_required(
            value.contingency_policy, f"{field_name}.contingency_policy"
        ),
        retroactivity_policy=_canonical_required(
            value.retroactivity_policy, f"{field_name}.retroactivity_policy"
        ),
        ultra_activity_policy=_canonical_required(
            value.ultra_activity_policy, f"{field_name}.ultra_activity_policy"
        ),
        description=_canonical_optional(
            value.description, f"{field_name}.description"
        ),
    )


def _owned_dependency_head(value: JsonValue, field_name: str) -> DependencyHead:
    if type(value) is not DependencyHead:
        raise TypeError(f"{field_name} must be exactly DependencyHead")
    return DependencyHead(
        dependency_id=_canonical_required(
            value.dependency_id, f"{field_name}.dependency_id"
        ),
        head_hash=_canonical_required(value.head_hash, f"{field_name}.head_hash"),
        dependency_status=value.dependency_status,
        superseded_by_head=_canonical_optional(
            value.superseded_by_head, f"{field_name}.superseded_by_head"
        ),
    )


def _ref_body(value: ArtifactRef) -> dict[str, JsonValue]:
    return {
        "artifact_type": value.artifact_type,
        "artifact_id": value.artifact_id,
        "content_hash": value.content_hash,
    }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TransitionSelectionCoordinates:
    """Claimed producer coordinates independently joined to checkpoint v2.

    Equality here does not prove which runner materialized the snapshot.  That
    provenance belongs to independent dry-run verification.
    """

    work_id: str
    branch_id: str
    as_of: str
    account_version_ref: ArtifactRef
    scope_query_ref: ArtifactRef
    selection_id: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "work_id", _canonical_required(self.work_id, "work_id"))
        object.__setattr__(
            self, "branch_id", _canonical_required(self.branch_id, "branch_id")
        )
        as_of = _canonical_required(self.as_of, "as_of")
        try:
            parsed_as_of = date.fromisoformat(as_of)
        except ValueError as exc:
            raise ValueError("as_of must be canonical YYYY-MM-DD text") from exc
        if parsed_as_of.isoformat() != as_of:
            raise ValueError("as_of must be canonical YYYY-MM-DD text")
        object.__setattr__(self, "as_of", as_of)
        object.__setattr__(
            self,
            "account_version_ref",
            _owned_ref(self.account_version_ref, "account_version_ref", "account_version"),
        )
        object.__setattr__(
            self,
            "scope_query_ref",
            _owned_ref(self.scope_query_ref, "scope_query_ref", "scope_query"),
        )
        object.__setattr__(
            self,
            "selection_id",
            leaf_hash(
                _DOMAIN_TRANSITION_SELECTION_COORDINATES,
                self._validated_identity_body(),
            ),
        )

    def _validated_identity_body(self) -> dict[str, JsonValue]:
        work_id = _canonical_required(self.work_id, "work_id")
        branch_id = _canonical_required(self.branch_id, "branch_id")
        as_of = _canonical_required(self.as_of, "as_of")
        try:
            parsed_as_of = date.fromisoformat(as_of)
        except ValueError as exc:
            raise ValueError("as_of must be canonical YYYY-MM-DD text") from exc
        if parsed_as_of.isoformat() != as_of:
            raise ValueError("as_of must be canonical YYYY-MM-DD text")
        account_version_ref = _owned_ref(
            self.account_version_ref, "account_version_ref", "account_version"
        )
        scope_query_ref = _owned_ref(
            self.scope_query_ref, "scope_query_ref", "scope_query"
        )
        return {
            "recipe": _TRANSITION_SELECTION_RECIPE,
            "authority_plane": "evidence",
            "authorizes_mutation": False,
            "work_id": work_id,
            "branch_id": branch_id,
            "as_of": as_of,
            "account_version_ref": _ref_body(account_version_ref),
            "scope_query_ref": _ref_body(scope_query_ref),
        }

    def recompute_id(self) -> str:
        return leaf_hash(
            _DOMAIN_TRANSITION_SELECTION_COORDINATES,
            self._validated_identity_body(),
        )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AccountLocalSubjectPopulation:
    """Sole owner of the supplied execution subject's member partition.

    This evidence-plane carrier has no public schema or authority-bearing root.
    The preflight independently reconstructs every nested value before using it.
    Its coverage denominator is ONLY the already-supplied execution subject. It
    does not prove source-occurrence, CandidateSet, or corpus completeness.
    """

    dispositions: FilterResult[ClosedOperationSubjectRecord]
    pending_residual_mirrors: tuple[PromotionResidual, ...]
    coverage: CoverageCertificate

    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.dispositions) is not FilterResult:
            raise TypeError("dispositions must be exactly FilterResult")
        if type(self.pending_residual_mirrors) is not tuple:
            raise TypeError("pending_residual_mirrors must be exactly tuple")
        if type(self.coverage) is not CoverageCertificate:
            raise TypeError("coverage must be exactly CoverageCertificate")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AccountLocalResolverEvidence:
    """One inert resolver envelope for every supplied execution-subject member.

    This proves only account-local shape and identity alignment. It does not
    prove that replay used the binding or that the selected target was lawful.
    """

    resolver_bindings: tuple[ResolverBindingAccountRecord, ...]

    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.resolver_bindings) is not tuple:
            raise TypeError("resolver_bindings must be exactly tuple")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class LandedWriteValidationFrame:
    """One inert receipt/audit pair with its exact validation state frame.

    The states let the preflight recompute the audit without trusting its
    producer. They do not prove which runner produced either state; that is a
    later dry-run-verifier obligation.
    """

    receipt: WriteReceiptAccountRecord
    audit: ObservedWriteAuditAccountRecord
    before_state: ImmutableIRStateSnapshot
    after_state: ImmutableIRStateSnapshot

    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        exact_types = (
            (self.receipt, WriteReceiptAccountRecord, "receipt"),
            (self.audit, ObservedWriteAuditAccountRecord, "audit"),
            (self.before_state, ImmutableIRStateSnapshot, "before_state"),
            (self.after_state, ImmutableIRStateSnapshot, "after_state"),
        )
        for value, expected, field_name in exact_types:
            if type(value) is not expected:
                raise TypeError(f"{field_name} must be exactly {expected.__name__}")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AccountLocalLandedEvidence:
    """Ordered, process-local landed-write frames for one transition attempt."""

    frames: tuple[LandedWriteValidationFrame, ...]

    authorizes_mutation: ClassVar[bool] = False
    proves_runner_provenance: ClassVar[bool] = False
    proves_mutation_boundary: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.frames) is not tuple:
            raise TypeError("frames must be exactly tuple")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class MutationBoundaryValidationFrame:
    """Detached per-member inputs for a later independent boundary verifier."""

    member_ordinal: int
    apply_sequence_ordinal: int
    subject_leaf_hash: str
    subject_operation_commitment: str
    operation: LegalOperation
    operation_projection_hash: str
    before_state: ImmutableIRStateSnapshot
    after_state: ImmutableIRStateSnapshot
    strip_root_prefix: TreePath = ()

    authorizes_mutation: ClassVar[bool] = False
    proves_mutation_boundary: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.member_ordinal) is not int or self.member_ordinal < 0:
            raise TypeError("member_ordinal must be an exact non-negative int")
        if (
            type(self.apply_sequence_ordinal) is not int
            or self.apply_sequence_ordinal < 0
        ):
            raise TypeError(
                "apply_sequence_ordinal must be an exact non-negative int"
            )
        for field_name, value in (
            ("subject_leaf_hash", self.subject_leaf_hash),
            ("subject_operation_commitment", self.subject_operation_commitment),
            ("operation_projection_hash", self.operation_projection_hash),
        ):
            if type(value) is not str or not is_content_hash(value):
                raise ValueError(f"{field_name} must be a canonical content hash")
        if type(self.operation) is not LegalOperation:
            raise TypeError("operation must be exactly LegalOperation")
        if type(self.before_state) is not ImmutableIRStateSnapshot:
            raise TypeError("before_state must be exactly ImmutableIRStateSnapshot")
        if type(self.after_state) is not ImmutableIRStateSnapshot:
            raise TypeError("after_state must be exactly ImmutableIRStateSnapshot")
        if type(self.strip_root_prefix) is not tuple or any(
            type(step) is not tuple
            or len(step) != 2
            or type(step[0]) is not str
            or type(step[1]) is not str
            for step in self.strip_root_prefix
        ):
            raise TypeError("strip_root_prefix must be an exact tuple of string pairs")
        path_issues = validate_tree_path(
            self.strip_root_prefix,
            field_name="strip_root_prefix",
        )
        if path_issues:
            raise ValueError("; ".join(path_issues))
        for field_name, snapshot in (
            ("before_state", self.before_state),
            ("after_state", self.after_state),
        ):
            if snapshot.recompute_root() != snapshot.snapshot_root:
                raise ValueError(f"{field_name} cached identity is stale")
        if (
            canonical_json_hash(closed_legal_operation_projection(self.operation))
            != self.operation_projection_hash
        ):
            raise ValueError("operation_projection_hash is stale")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AccountLocalMutationBoundaryEvidence:
    """Ordered process-local boundary inputs for one transition attempt."""

    frames: tuple[MutationBoundaryValidationFrame, ...]

    authorizes_mutation: ClassVar[bool] = False
    proves_mutation_boundary: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.frames) is not tuple:
            raise TypeError("frames must be exactly tuple")
        if any(type(frame) is not MutationBoundaryValidationFrame for frame in self.frames):
            raise TypeError(
                "frames values must be exactly MutationBoundaryValidationFrame"
            )


def transition_occurrence_pending_detail_hash(
    pending: PendingItem[ClosedOperationSubjectRecord],
) -> str:
    """Commit the exact pending disposition fields mirrored by its residual."""

    if type(pending) is not PendingItem:
        raise TypeError("pending must be exactly PendingItem")
    if type(pending.item) is not ClosedOperationSubjectRecord:
        raise TypeError("pending.item must be exactly ClosedOperationSubjectRecord")
    live_subject_leaf = pending.item.recompute_leaf_hash()
    if (
        type(pending.item.closed_operation_subject_leaf_hash) is not str
        or pending.item.closed_operation_subject_leaf_hash != live_subject_leaf
    ):
        raise ValueError("pending.item cached identity is stale")
    return leaf_hash(
        _DOMAIN_TRANSITION_OCCURRENCE_PENDING_DETAIL,
        {
            "member_ordinal": pending.item.member_ordinal,
            "member_leaf_hash": pending.item.member_leaf_hash,
            "condition": _bounded_occurrence_text(
                pending.condition, "pending.condition", required=True
            ),
            "reason_code": _bounded_occurrence_text(
                pending.reason_code, "pending.reason_code", required=False
            ),
            "reason": _bounded_occurrence_text(
                pending.reason, "pending.reason", required=True
            ),
        },
    )


class TransitionAccountPreflightRejectionCode(StrEnum):
    INPUT_SHAPE_INVALID = "input_shape_invalid"
    SELECTION_ID_STALE = "selection_id_stale"
    SUBJECT_ROOT_STALE = "subject_root_stale"
    SUBJECT_MEMBER_IDENTITY_STALE = "subject_member_identity_stale"
    SUBJECT_MEMBER_ROOT_STALE = "subject_member_root_stale"
    CONTEXT_ROOT_INVALID = "context_root_invalid"
    SNAPSHOT_ROOT_STALE = "snapshot_root_stale"
    BEFORE_CHECKPOINT_SCHEMA_MISMATCH = "before_checkpoint_schema_mismatch"
    BEFORE_CHECKPOINT_ROOT_MISMATCH = "before_checkpoint_root_mismatch"
    BEFORE_CHECKPOINT_NODE_COUNT_MISMATCH = "before_checkpoint_node_count_mismatch"
    SELECTION_CHECKPOINT_MISMATCH = "selection_checkpoint_mismatch"
    MEMBER_BRANCH_MISMATCH = "member_branch_mismatch"
    OCCURRENCE_POPULATION_SHAPE_INVALID = "occurrence_population_shape_invalid"
    OCCURRENCE_RECORD_IDENTITY_STALE = "occurrence_record_identity_stale"
    OCCURRENCE_DUPLICATE_WITHIN_LANE = "occurrence_duplicate_within_lane"
    OCCURRENCE_CROSS_LANE_OVERLAP = "occurrence_cross_lane_overlap"
    OCCURRENCE_SUBJECT_SHORTFALL = "occurrence_subject_shortfall"
    OCCURRENCE_SUBJECT_SURPLUS = "occurrence_subject_surplus"
    OCCURRENCE_SUBJECT_ORDER_MISMATCH = "occurrence_subject_order_mismatch"
    OCCURRENCE_SUBJECT_BINDING_MISMATCH = "occurrence_subject_binding_mismatch"
    OCCURRENCE_COVERAGE_MISMATCH = "occurrence_coverage_mismatch"
    OCCURRENCE_PENDING_RESIDUAL_MISSING = "occurrence_pending_residual_missing"
    OCCURRENCE_PENDING_RESIDUAL_SURPLUS = "occurrence_pending_residual_surplus"
    OCCURRENCE_PENDING_RESIDUAL_DUPLICATE = "occurrence_pending_residual_duplicate"
    OCCURRENCE_RESIDUAL_IDENTITY_STALE = "occurrence_residual_identity_stale"
    OCCURRENCE_REJECTED_PRESENT = "occurrence_rejected_present"
    OCCURRENCE_PENDING_PRESENT = "occurrence_pending_present"
    RESOLVER_EVIDENCE_SHAPE_INVALID = "resolver_evidence_shape_invalid"
    RESOLVER_EVIDENCE_IDENTITY_STALE = "resolver_evidence_identity_stale"
    RESOLVER_EVIDENCE_DUPLICATE = "resolver_evidence_duplicate"
    RESOLVER_EVIDENCE_SHORTFALL = "resolver_evidence_shortfall"
    RESOLVER_EVIDENCE_SURPLUS = "resolver_evidence_surplus"
    RESOLVER_EVIDENCE_MEMBER_MISMATCH = "resolver_evidence_member_mismatch"
    RESOLVER_EVIDENCE_BINDING_ID_MISMATCH = "resolver_evidence_binding_id_mismatch"
    RESOLVER_EVIDENCE_ORDER_MISMATCH = "resolver_evidence_order_mismatch"
    LANDED_EVIDENCE_SHAPE_INVALID = "landed_evidence_shape_invalid"
    LANDED_EVIDENCE_IDENTITY_STALE = "landed_evidence_identity_stale"
    LANDED_EVIDENCE_RECEIPT_ORDER_INVALID = "landed_evidence_receipt_order_invalid"
    LANDED_EVIDENCE_MEMBER_MISMATCH = "landed_evidence_member_mismatch"
    LANDED_EVIDENCE_OPERATION_MISMATCH = "landed_evidence_operation_mismatch"
    LANDED_EVIDENCE_FRAME_CHAIN_MISMATCH = "landed_evidence_frame_chain_mismatch"
    LANDED_EVIDENCE_ENDPOINT_MISMATCH = "landed_evidence_endpoint_mismatch"
    LANDED_BOUNDARY_FRAME_MISMATCH = "landed_boundary_frame_mismatch"
    LANDED_EVIDENCE_AUDIT_RECOMPUTATION_MISMATCH = (
        "landed_evidence_audit_recomputation_mismatch"
    )
    LANDED_EVIDENCE_AUDIT_VIOLATION = "landed_evidence_audit_violation"
    WRITE_RECEIPT_LANE_SHAPE_INVALID = "write_receipt_lane_shape_invalid"
    WRITE_RECEIPT_LANE_IDENTITY_STALE = "write_receipt_lane_identity_stale"
    WRITE_AUDIT_LANE_SHAPE_INVALID = "write_audit_lane_shape_invalid"
    WRITE_AUDIT_LANE_IDENTITY_STALE = "write_audit_lane_identity_stale"
    WRITE_ACCOUNT_LANES_MISMATCH = "write_account_lanes_mismatch"
    MUTATION_BOUNDARY_PROOF_LANE_SHAPE_INVALID = (
        "mutation_boundary_proof_lane_shape_invalid"
    )
    MUTATION_BOUNDARY_PROOF_LANE_IDENTITY_STALE = (
        "mutation_boundary_proof_lane_identity_stale"
    )
    MUTATION_BOUNDARY_PROOF_LANE_MISMATCH = (
        "mutation_boundary_proof_lane_mismatch"
    )
    FINDING_LANE_SHAPE_INVALID = "finding_lane_shape_invalid"
    FINDING_LANE_DUPLICATE = "finding_lane_duplicate"
    FINDING_LANE_ORDER_MISMATCH = "finding_lane_order_mismatch"
    FINDING_BLOCKING_PRESENT = "finding_blocking_present"
    MIGRATION_ACCOUNT_LANE_SHAPE_INVALID = (
        "migration_account_lane_shape_invalid"
    )
    MIGRATION_ACCOUNT_RECORD_SHAPE_INVALID = (
        "migration_account_record_shape_invalid"
    )
    MIGRATION_ACCOUNT_LANE_NOT_ADMITTED = (
        "migration_account_lane_not_admitted"
    )
    MIGRATION_ACCOUNT_SOURCE_WITNESS_UNAVAILABLE = (
        "migration_account_source_witness_unavailable"
    )
    AUTHORIZED_NOOP_LANE_SHAPE_INVALID = (
        "authorized_noop_lane_shape_invalid"
    )
    AUTHORIZED_NOOP_RECORD_SHAPE_INVALID = (
        "authorized_noop_record_shape_invalid"
    )
    AUTHORIZED_NOOP_IDENTITY_STALE = "authorized_noop_identity_stale"
    AUTHORIZED_NOOP_MEMBER_MISMATCH = "authorized_noop_member_mismatch"
    AUTHORIZED_NOOP_RESOLVER_MISMATCH = "authorized_noop_resolver_mismatch"
    AUTHORIZED_NOOP_PROOF_MISMATCH = "authorized_noop_proof_mismatch"
    AUTHORIZED_NOOP_LANE_NOT_ADMITTED = (
        "authorized_noop_lane_not_admitted"
    )
    AUTHORIZED_NOOP_CLASSIFICATION_UNAVAILABLE = (
        "authorized_noop_classification_unavailable"
    )
    MUTATION_BOUNDARY_EVIDENCE_SHAPE_INVALID = (
        "mutation_boundary_evidence_shape_invalid"
    )
    MUTATION_BOUNDARY_EVIDENCE_IDENTITY_STALE = (
        "mutation_boundary_evidence_identity_stale"
    )
    MUTATION_BOUNDARY_EVIDENCE_MEMBER_MISMATCH = (
        "mutation_boundary_evidence_member_mismatch"
    )
    MUTATION_BOUNDARY_EVIDENCE_OPERATION_MISMATCH = (
        "mutation_boundary_evidence_operation_mismatch"
    )
    MUTATION_BOUNDARY_EVIDENCE_ORDER_MISMATCH = (
        "mutation_boundary_evidence_order_mismatch"
    )
    MUTATION_BOUNDARY_EVIDENCE_POPULATION_MISMATCH = (
        "mutation_boundary_evidence_population_mismatch"
    )
    MUTATION_BOUNDARY_EVIDENCE_FRAME_CHAIN_MISMATCH = (
        "mutation_boundary_evidence_frame_chain_mismatch"
    )
    MUTATION_BOUNDARY_EVIDENCE_RECIPE_MISMATCH = (
        "mutation_boundary_evidence_recipe_mismatch"
    )
    MUTATION_BOUNDARY_VIOLATION = "mutation_boundary_violation"
    MUTATION_BOUNDARY_DECLARED_PATHS_UNTYPED = (
        "mutation_boundary_declared_paths_untyped"
    )
    OCCUPANCY_PROOF_SHAPE_INVALID = "occupancy_proof_shape_invalid"
    OCCUPANCY_PROOF_IDENTITY_STALE = "occupancy_proof_identity_stale"
    OCCUPANCY_PROOF_POPULATION_MISMATCH = "occupancy_proof_population_mismatch"
    OCCUPANCY_PROOF_MEMBER_MISMATCH = "occupancy_proof_member_mismatch"
    OCCUPANCY_PROOF_SLOT_MISMATCH = "occupancy_proof_slot_mismatch"
    OCCUPANCY_PROOF_NOT_CLEAN = "occupancy_proof_not_clean"
    ACCEPTED_ITEM_SHAPE_INVALID = "accepted_item_shape_invalid"
    ACCEPTED_ITEM_IDENTITY_STALE = "accepted_item_identity_stale"
    ACCEPTED_ITEM_POPULATION_MISMATCH = "accepted_item_population_mismatch"
    ACCEPTED_ITEM_MEMBER_MISMATCH = "accepted_item_member_mismatch"
    ACCEPTED_MEMBER_OUTCOME_UNOWNED = "accepted_member_outcome_unowned"
    COVERAGE_SHAPE_INVALID = "coverage_shape_invalid"
    COVERAGE_POPULATION_MISMATCH = "coverage_population_mismatch"
    FRONTEND_TARGET_WORK_MISMATCH = "frontend_target_work_mismatch"
    FRONTEND_EFFECTIVE_TIME_MISMATCH = "frontend_effective_time_mismatch"
    FRONTEND_EXECUTION_PROFILE_MISMATCH = "frontend_execution_profile_mismatch"
    FRONTEND_CHECKED_CONTENT_REPEATABILITY_UNPROVEN = (
        "frontend_checked_content_repeatability_unproven"
    )
    EXECUTION_SUBJECT_ADAPTER_RECONSTRUCTION_UNPROVEN = (
        "execution_subject_adapter_reconstruction_unproven"
    )
    MIXED_ERA_INPUT = "mixed_era_input"
    ACCOUNT_VALUE_EMISSION_DISABLED = "account_value_emission_disabled"


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TransitionAccountPreflightRejection:
    code: TransitionAccountPreflightRejectionCode
    message: str
    carrier_path: str = ""
    expected_commitment: str = ""
    actual_commitment: str = ""
    rejection_id: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.code) is not TransitionAccountPreflightRejectionCode:
            raise TypeError("code must be exactly TransitionAccountPreflightRejectionCode")
        message = _canonical_required(self.message, "message")
        if len(message) > _MAX_DIAGNOSTIC_LENGTH:
            raise ValueError("message exceeds the bounded diagnostic length")
        object.__setattr__(self, "message", message)
        for field_name, value in (
            ("carrier_path", self.carrier_path),
            ("expected_commitment", self.expected_commitment),
            ("actual_commitment", self.actual_commitment),
        ):
            if type(value) is not str or value != value.strip() or value != nfc(value):
                raise ValueError(f"{field_name} must be canonical NFC text")
            if len(value) > _MAX_DIAGNOSTIC_LENGTH:
                raise ValueError(f"{field_name} exceeds the bounded diagnostic length")
        object.__setattr__(
            self,
            "rejection_id",
            leaf_hash(
                _DOMAIN_TRANSITION_ACCOUNT_PREFLIGHT_REJECTION,
                {
                    "code": self.code.value,
                    "message": self.message,
                    "carrier_path": self.carrier_path,
                    "expected_commitment": self.expected_commitment,
                    "actual_commitment": self.actual_commitment,
                },
            ),
        )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TransitionAccountPreflightResult:
    """One typed rejection from the neutral transition-account preflight."""

    rejection: TransitionAccountPreflightRejection
    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.rejection) is not TransitionAccountPreflightRejection:
            raise TypeError("rejection must be exactly TransitionAccountPreflightRejection")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CoreTransitionAccountChecksPassed:
    """Process-local proof that the current narrow core profile passed.

    Validation provenance stays process-local.  Its detached content owns one
    compact provisional commitment value, but that value carries no BUILT
    bit, validation claim, adapter/runner provenance, or mutation authority.
    """

    validation_profile_id: str
    execution_subject_root: str
    transition_context_root: str
    before_state_root: str
    after_state_root: str
    _captured_content: _TransitionAccountContentRC0 = field(repr=False)

    authorizes_mutation: ClassVar[bool] = False
    proves_runner_provenance: ClassVar[bool] = False
    proves_adapter_reconstruction: ClassVar[bool] = False
    proves_target_work_selection: ClassVar[bool] = False
    proves_temporal_selection: ClassVar[bool] = False
    emits_transition_account: ClassVar[bool] = False
    emits_provisional_account_commitment: ClassVar[bool] = True

    def __post_init__(self) -> None:
        if self.validation_profile_id != TRANSITION_ACCOUNT_PREFLIGHT_PROFILE_ID:
            raise ValueError("validation_profile_id is not the current closed profile")
        for field_name, value in (
            ("execution_subject_root", self.execution_subject_root),
            ("transition_context_root", self.transition_context_root),
            ("before_state_root", self.before_state_root),
            ("after_state_root", self.after_state_root),
        ):
            if not is_content_hash(value):
                raise ValueError(f"{field_name} must be a canonical content hash")
        if type(self._captured_content) is not _TransitionAccountContentRC0:
            raise TypeError(
                "_captured_content must be exactly _TransitionAccountContentRC0"
            )
        if (
            self.execution_subject_root
            != self._captured_content.execution_subject_root
            or self.transition_context_root
            != self._captured_content.transition_context_root
            or self.before_state_root != self._captured_content.before_state_root
            or self.after_state_root != self._captured_content.after_state_root
        ):
            raise ValueError("checked roots disagree with captured transition content")
        if (
            self._captured_content.account_value
            != self._captured_content.recompute_value()
        ):
            raise ValueError(
                "provisional account value disagrees with retained checked content"
            )

    @property
    def provisional_account_value(self) -> _TransitionAccountRC0:
        """Return the inert RC value after a live retained-content cross-check."""

        live = self._captured_content.recompute_value()
        if live != self._captured_content.account_value:
            raise ValueError(
                "provisional account value disagrees with retained checked content"
            )
        return self._captured_content.account_value

    @property
    def retained_authorized_noops(
        self,
    ) -> tuple[AuthorizedNoOpDisposition, ...]:
        """Expose the checked structural lane without claiming its semantics."""

        return self._captured_content.authorized_noops

    @property
    def retained_resolver_bindings(
        self,
    ) -> tuple[ResolverBindingAccountRecord, ...]:
        """Expose the exact checked resolver denominator to frontend adapters."""

        return self._captured_content.resolver_bindings


CoreTransitionAccountPreflightOutcome = (
    TransitionAccountPreflightResult | CoreTransitionAccountChecksPassed
)


def _validated_rc0_validation_profile_id(value: JsonValue) -> str:
    if type(value) is not str:
        raise TypeError("validation_profile_id must be exactly str")
    if (
        not value
        or value != value.strip()
        or value != nfc(value)
        or len(value) > _MAX_DIAGNOSTIC_LENGTH
    ):
        raise ValueError(
            "validation_profile_id must be bounded canonical NFC text"
        )
    return value


def _is_supported_rc0_validation_profile(validation_profile_id: str) -> bool:
    return (
        validation_profile_id == TRANSITION_ACCOUNT_VALIDATION_PROFILE_RC0
        or validation_profile_id
        == TRANSITION_ACCOUNT_VALIDATION_ORDERED_MULTI_MEMBER_ALL_WRITE_PROFILE_RC0
        or validation_profile_id
        == TRANSITION_ACCOUNT_VALIDATION_ORDERED_MULTI_MEMBER_ONE_AUTHORIZED_NOOP_PROFILE_RC0
    )


def _empty_all_write_profile_lane_mismatch(
    content: _TransitionAccountContentRC0,
    *,
    allow_authorized_noops: bool = False,
) -> tuple[str, str] | None:
    empty_lanes = (
        ("migrations", content.migrations),
        ("rejected_items", content.rejected_items),
        ("residuals", content.residuals),
    )
    for carrier_path, lane in empty_lanes:
        if lane:
            return (
                carrier_path,
                f"RC0 requires an empty {carrier_path} lane",
            )
    if not allow_authorized_noops and content.authorized_noops:
        return (
            "authorized_noops",
            "RC0 requires an empty authorized_noops lane",
        )
    return None


def _rc0_profile_mismatch(
    content: _TransitionAccountContentRC0,
    validation_profile_id: str,
) -> tuple[str, str] | None:
    """Return the first mismatch with exactly the caller-selected RC0 profile."""

    profile_id = _validated_rc0_validation_profile_id(validation_profile_id)
    correlated_lanes = (
        ("closed_operation_subjects", content.closed_operation_subjects),
        ("resolver_bindings", content.resolver_bindings),
        ("write_receipts", content.write_receipts),
        ("observed_write_audits", content.observed_write_audits),
        ("mutation_boundary_proofs", content.mutation_boundary_proofs),
        ("occupancy_proofs", content.occupancy_proofs),
        ("accepted_items", content.accepted_items),
    )
    if profile_id == TRANSITION_ACCOUNT_VALIDATION_PROFILE_RC0:
        singleton_lanes = (
            ("execution_subject.members", content.execution_subject.members),
            *correlated_lanes,
        )
        for carrier_path, lane in singleton_lanes:
            if len(lane) != 1:
                return (
                    carrier_path,
                    f"RC0 requires exactly one {carrier_path} entry",
                )
    elif (
        profile_id
        == TRANSITION_ACCOUNT_VALIDATION_ORDERED_MULTI_MEMBER_ALL_WRITE_PROFILE_RC0
    ):
        if content.execution_subject.kind is not SubjectKind.ATOMIC_GROUP:
            return (
                "execution_subject.kind",
                "ordered-multi-member RC0 requires an ATOMIC_GROUP subject",
            )
        member_count = len(content.execution_subject.members)
        if member_count < 2:
            return (
                "execution_subject.members",
                "ordered-multi-member RC0 requires at least two subject members",
            )
        for carrier_path, lane in correlated_lanes:
            if len(lane) != member_count:
                return (
                    carrier_path,
                    "ordered-multi-member RC0 requires exactly one "
                    f"{carrier_path} entry per subject member",
                )
    elif (
        profile_id
        == TRANSITION_ACCOUNT_VALIDATION_ORDERED_MULTI_MEMBER_ONE_AUTHORIZED_NOOP_PROFILE_RC0
    ):
        if content.execution_subject.kind is not SubjectKind.ATOMIC_GROUP:
            return (
                "execution_subject.kind",
                "ordered-multi-member authorized-noop RC0 requires an ATOMIC_GROUP subject",
            )
        member_count = len(content.execution_subject.members)
        if member_count < 2:
            return (
                "execution_subject.members",
                "ordered-multi-member authorized-noop RC0 requires at least two subject members",
            )
        if len(content.authorized_noops) != 1:
            return (
                "authorized_noops",
                "ordered-multi-member authorized-noop RC0 requires exactly one authorized no-op",
            )
        for carrier_path, lane in (
            ("closed_operation_subjects", content.closed_operation_subjects),
            ("resolver_bindings", content.resolver_bindings),
            ("mutation_boundary_proofs", content.mutation_boundary_proofs),
            ("accepted_items", content.accepted_items),
        ):
            if len(lane) != member_count:
                return (
                    carrier_path,
                    "ordered-multi-member authorized-noop RC0 requires exactly one "
                    f"{carrier_path} entry per subject member",
                )
        for carrier_path, lane in (
            ("write_receipts", content.write_receipts),
            ("observed_write_audits", content.observed_write_audits),
            ("occupancy_proofs", content.occupancy_proofs),
        ):
            if len(lane) != member_count - 1:
                return (
                    carrier_path,
                    "ordered-multi-member authorized-noop RC0 requires exactly one "
                    f"{carrier_path} entry per non-no-op subject member",
                )
    else:
        return (
            "validation_profile_id",
            f"unsupported private RC0 validation profile: {profile_id}",
        )
    return _empty_all_write_profile_lane_mismatch(
        content,
        allow_authorized_noops=(
            profile_id
            == TRANSITION_ACCOUNT_VALIDATION_ORDERED_MULTI_MEMBER_ONE_AUTHORIZED_NOOP_PROFILE_RC0
        ),
    )


class TransitionAccountValidationStatusRC0(StrEnum):
    VERIFIED = "VERIFIED"
    REJECTED = "REJECTED"
    UNSUPPORTED = "UNSUPPORTED"
    UNCHECKABLE = "UNCHECKABLE"


class TransitionAccountValidationIssueCodeRC0(StrEnum):
    PREFLIGHT_REJECTED = "PREFLIGHT_REJECTED"
    PROFILE_UNSUPPORTED = "PROFILE_UNSUPPORTED"
    REQUIRED_PRIMITIVE_UNAVAILABLE = "REQUIRED_PRIMITIVE_UNAVAILABLE"


_UNCHECKABLE_PREFLIGHT_CODES_RC0 = frozenset(
    {
        TransitionAccountPreflightRejectionCode.MIGRATION_ACCOUNT_SOURCE_WITNESS_UNAVAILABLE,
        TransitionAccountPreflightRejectionCode.AUTHORIZED_NOOP_CLASSIFICATION_UNAVAILABLE,
    }
)
_UNSUPPORTED_PREFLIGHT_CODES_RC0 = frozenset(
    {
        TransitionAccountPreflightRejectionCode.MIGRATION_ACCOUNT_LANE_NOT_ADMITTED,
        TransitionAccountPreflightRejectionCode.AUTHORIZED_NOOP_LANE_NOT_ADMITTED,
    }
)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TransitionAccountValidationIssueRC0:
    code: TransitionAccountValidationIssueCodeRC0
    carrier_path: str
    detail: str
    preflight_rejection: TransitionAccountPreflightRejection | None = None

    def __post_init__(self) -> None:
        if type(self.code) is not TransitionAccountValidationIssueCodeRC0:
            raise TypeError(
                "validation issue code must be exactly "
                "TransitionAccountValidationIssueCodeRC0"
            )
        for field_name, value in (
            ("carrier_path", self.carrier_path),
            ("detail", self.detail),
        ):
            if (
                type(value) is not str
                or value != value.strip()
                or value != nfc(value)
                or len(value) > _MAX_DIAGNOSTIC_LENGTH
            ):
                raise ValueError(
                    f"{field_name} must be bounded canonical NFC text"
                )
        if not self.carrier_path:
            raise ValueError("validation issue carrier_path must be non-empty")
        if not self.detail:
            raise ValueError("validation issue detail must be non-empty")
        if self.preflight_rejection is not None:
            if type(self.preflight_rejection) is not TransitionAccountPreflightRejection:
                raise TypeError(
                    "preflight_rejection must be exactly "
                    "TransitionAccountPreflightRejection or None"
                )
            rejection = self.preflight_rejection
            expected_path = nfc(rejection.carrier_path.strip())[
                :_MAX_DIAGNOSTIC_LENGTH
            ]
            expected_detail = nfc(
                f"{rejection.code.value}: {rejection.message}".strip()
            )[:_MAX_DIAGNOSTIC_LENGTH]
            if (
                self.carrier_path != expected_path
                or self.detail != expected_detail
            ):
                raise ValueError(
                    "validation issue projection differs from its typed "
                    "preflight rejection"
                )
            expected_code = (
                TransitionAccountValidationIssueCodeRC0.REQUIRED_PRIMITIVE_UNAVAILABLE
                if rejection.code in _UNCHECKABLE_PREFLIGHT_CODES_RC0
                else (
                    TransitionAccountValidationIssueCodeRC0.PROFILE_UNSUPPORTED
                    if rejection.code in _UNSUPPORTED_PREFLIGHT_CODES_RC0
                    else TransitionAccountValidationIssueCodeRC0.PREFLIGHT_REJECTED
                )
            )
            if self.code is not expected_code:
                raise ValueError(
                    "validation issue code misclassifies its typed preflight rejection"
                )
        if (
            self.code is TransitionAccountValidationIssueCodeRC0.PREFLIGHT_REJECTED
            and self.preflight_rejection is None
        ):
            raise ValueError(
                "PREFLIGHT_REJECTED requires the typed preflight rejection"
            )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TransitionAccountValidationResultRC0:
    """Total private validation status over one neutral RC0 account value.

    This is validation provenance, not account content, replay authority, or
    portable proof.  The account retains the same semantic identity before
    and after validation.
    """

    validation_status: TransitionAccountValidationStatusRC0
    validation_profile_id: str
    account: _TransitionAccountRC0 | None
    _core_checks: CoreTransitionAccountChecksPassed | None = field(
        repr=False,
        compare=False,
    )
    issues: tuple[TransitionAccountValidationIssueRC0, ...]
    validation_result_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    proves_independent_reconstruction: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.validation_status) is not TransitionAccountValidationStatusRC0:
            raise TypeError(
                "status must be exactly TransitionAccountValidationStatusRC0"
            )
        profile_id = _validated_rc0_validation_profile_id(
            self.validation_profile_id
        )
        if type(self.issues) is not tuple or any(
            type(issue) is not TransitionAccountValidationIssueRC0
            for issue in self.issues
        ):
            raise TypeError(
                "issues must be an exact tuple of TransitionAccountValidationIssueRC0"
            )
        issue_keys = tuple((issue.code, issue.carrier_path) for issue in self.issues)
        if len(set(issue_keys)) != len(issue_keys):
            raise ValueError("validation issues must not duplicate code/path pairs")
        if self.validation_status is TransitionAccountValidationStatusRC0.VERIFIED:
            if not _is_supported_rc0_validation_profile(profile_id):
                raise ValueError("VERIFIED names an unsupported RC0 profile")
            if (
                type(self.account) is not _TransitionAccountRC0
                or type(self._core_checks) is not CoreTransitionAccountChecksPassed
                or self.issues
            ):
                raise ValueError(
                    "VERIFIED requires one exact neutral RC0 account, its "
                    "process-local checks, and zero issues"
                )
            account = self.account
            if account.recompute_root() != account.transition_account_root:
                raise ValueError("VERIFIED account carries a stale root")
            if self._core_checks.provisional_account_value != account:
                raise ValueError(
                    "VERIFIED account differs from its process-local checks"
                )
            profile_mismatch = _rc0_profile_mismatch(
                self._core_checks._captured_content,
                profile_id,
            )
            if profile_mismatch is not None:
                carrier_path, _detail = profile_mismatch
                raise ValueError(
                    "VERIFIED content violates the selected private RC0 profile at "
                    f"{carrier_path}"
                )
        elif (
            self.account is not None
            or self._core_checks is not None
            or not self.issues
        ):
            raise ValueError(
                "non-VERIFIED validation requires no account/checks and at least "
                "one issue"
            )
        expected_issue_code = {
            TransitionAccountValidationStatusRC0.REJECTED: (
                TransitionAccountValidationIssueCodeRC0.PREFLIGHT_REJECTED
            ),
            TransitionAccountValidationStatusRC0.UNSUPPORTED: (
                TransitionAccountValidationIssueCodeRC0.PROFILE_UNSUPPORTED
            ),
            TransitionAccountValidationStatusRC0.UNCHECKABLE: (
                TransitionAccountValidationIssueCodeRC0.REQUIRED_PRIMITIVE_UNAVAILABLE
            ),
        }.get(self.validation_status)
        if expected_issue_code is not None and any(
            issue.code is not expected_issue_code for issue in self.issues
        ):
            raise ValueError("validation status and issue codes disagree")
        if not _is_supported_rc0_validation_profile(profile_id) and not (
            self.validation_status
            is TransitionAccountValidationStatusRC0.UNSUPPORTED
            and all(
                issue.code
                is TransitionAccountValidationIssueCodeRC0.PROFILE_UNSUPPORTED
                and issue.carrier_path == "validation_profile_id"
                for issue in self.issues
            )
        ):
            raise ValueError(
                "an unknown RC0 profile is valid only as its explicit "
                "PROFILE_UNSUPPORTED result"
            )
        object.__setattr__(
            self,
            "validation_result_root",
            self.recompute_validation_result_root(),
        )

    def _identity_body(self) -> dict[str, JsonValue]:
        account = self.account
        account_root = (
            account.recompute_root()
            if type(account) is _TransitionAccountRC0
            else None
        )
        issues: list[JsonValue] = []
        for issue in self.issues:
            rejection = issue.preflight_rejection
            rejection_body: JsonValue = None
            if rejection is not None:
                rejection_body = {
                    "code": rejection.code.value,
                    "message": rejection.message,
                    "carrier_path": rejection.carrier_path,
                    "expected_commitment": rejection.expected_commitment,
                    "actual_commitment": rejection.actual_commitment,
                }
            issues.append(
                {
                    "code": issue.code.value,
                    "carrier_path": issue.carrier_path,
                    "detail": issue.detail,
                    "preflight_rejection": rejection_body,
                }
            )
        return {
            "schema": _SCHEMA_TRANSITION_ACCOUNT_VALIDATION_RESULT_RC0,
            "authority_plane": "evidence",
            "authorizes_mutation": False,
            "proves_independent_reconstruction": False,
            "validator_protocol_id": TRANSITION_ACCOUNT_VALIDATOR_PROTOCOL_RC0,
            "validation_status": self.validation_status.value,
            "validation_profile_id": self.validation_profile_id,
            "transition_account_root": account_root,
            "issues": issues,
        }

    def recompute_validation_result_root(self) -> str:
        """Recompute this result's identity without claiming portable proof."""

        return leaf_hash(
            _DOMAIN_TRANSITION_ACCOUNT_VALIDATION_RESULT_RC0,
            self._identity_body(),
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            **self._identity_body(),
            "validation_result_root": self.validation_result_root,
        }

    @classmethod
    def uncheckable_required_primitive(
        cls,
        *,
        carrier_path: str,
        detail: str,
    ) -> TransitionAccountValidationResultRC0:
        """Own a genuinely absent primitive without inventing account content."""

        if cls is not TransitionAccountValidationResultRC0:
            raise TypeError(
                "uncheckable_required_primitive requires the exact RC0 result type"
            )
        return _transition_account_validation_issue_result(
            TransitionAccountValidationStatusRC0.UNCHECKABLE,
            TransitionAccountValidationIssueCodeRC0.REQUIRED_PRIMITIVE_UNAVAILABLE,
            carrier_path,
            detail,
        )

    @classmethod
    def verified_from_core_checks(
        cls,
        core_checks: CoreTransitionAccountChecksPassed,
        *,
        validation_profile_id: str = TRANSITION_ACCOUNT_VALIDATION_PROFILE_RC0,
    ) -> TransitionAccountValidationResultRC0:
        """Mint VERIFIED only from the live retained core-check snapshot."""

        if cls is not TransitionAccountValidationResultRC0:
            raise TypeError(
                "verified_from_core_checks requires the exact RC0 result type"
            )
        if type(core_checks) is not CoreTransitionAccountChecksPassed:
            raise TypeError(
                "core_checks must be exactly CoreTransitionAccountChecksPassed"
            )
        profile_id = _validated_rc0_validation_profile_id(
            validation_profile_id
        )
        return cls(
            validation_status=TransitionAccountValidationStatusRC0.VERIFIED,
            validation_profile_id=profile_id,
            account=core_checks.provisional_account_value,
            _core_checks=core_checks,
            issues=(),
        )


def _rejected(
    code: TransitionAccountPreflightRejectionCode,
    message: str,
    *,
    carrier_path: str = "",
    expected: str = "",
    actual: str = "",
) -> TransitionAccountPreflightResult:
    return TransitionAccountPreflightResult(
        rejection=TransitionAccountPreflightRejection(
            code=code,
            message=message,
            carrier_path=_bounded_diagnostic(carrier_path) if carrier_path else "",
            expected_commitment=_bounded_diagnostic(expected) if expected else "",
            actual_commitment=_bounded_diagnostic(actual) if actual else "",
        )
    )


class _CaptureRejected(ValueError):
    """One named, path-local invalid-input boundary during stable capture."""

    def __init__(
        self,
        code: TransitionAccountPreflightRejectionCode,
        message: str,
        *,
        carrier_path: str,
        expected: str = "",
        actual: str = "",
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.carrier_path = carrier_path
        self.expected = expected
        self.actual = actual

    def to_result(self) -> TransitionAccountPreflightResult:
        return _rejected(
            self.code,
            self.message,
            carrier_path=self.carrier_path,
            expected=self.expected,
            actual=self.actual,
        )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _MemberCapture:
    ordinal: int
    live_leaf: str
    branch_id: str
    jurisdiction: str
    candidate_claim_id: str
    candidate_id: str
    resolver_binding_id: str
    operation_id: str
    operation_commitment: str
    mutation_boundary_operation_projection_hash: str
    mutation_boundary_strip_root_prefix: TreePath
    expected_migration_paths: tuple[str, ...]
    expected_recovery_paths: tuple[str, ...]
    expected_editorial_projection_paths: tuple[str, ...]


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _OccurrenceCapture:
    record: ClosedOperationSubjectRecord
    subject_leaf: str


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _PopulationCapture:
    accepted: tuple[_OccurrenceCapture, ...]
    rejected: tuple[_OccurrenceCapture, ...]
    pending: tuple[_OccurrenceCapture, ...]
    rejected_items: tuple[RejectedItem[ClosedOperationSubjectRecord], ...]
    pending_items: tuple[PendingItem[ClosedOperationSubjectRecord], ...]
    pending_residual_mirrors: tuple[PromotionResidual, ...]
    coverage: CoverageCertificate


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _ResolverRecordCapture:
    member_ordinal: int
    member_leaf_hash: str
    binding_id: str
    target_path: TreePath | None
    record_leaf_hash: str
    record: ResolverBindingAccountRecord


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _ResolverEvidenceCapture:
    records: tuple[_ResolverRecordCapture, ...]


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _LandedWriteFrameCapture:
    member_ordinal: int
    receipt_ordinal: int
    subject_leaf_hash: str
    operation_id: str
    receipt_leaf_hash: str
    audit_leaf_hash: str
    before_state_root: str
    after_state_root: str
    receipt: WriteReceiptAccountRecord
    audit: ObservedWriteAuditAccountRecord
    before_state: IRNode
    after_state: IRNode


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _LandedEvidenceCapture:
    frames: tuple[_LandedWriteFrameCapture, ...]


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _WriteReceiptLaneCapture:
    member_ordinal: int
    receipt_ordinal: int
    subject_leaf_hash: str
    operation_id: str
    receipt_leaf_hash: str
    record: WriteReceiptAccountRecord


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _WriteAuditLaneCapture:
    member_ordinal: int
    receipt_ordinal: int
    subject_leaf_hash: str
    operation_id: str
    audit_leaf_hash: str
    record: ObservedWriteAuditAccountRecord


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _MutationBoundaryFrameCapture:
    member_ordinal: int
    apply_sequence_ordinal: int
    subject_leaf_hash: str
    subject_operation_commitment: str
    operation_id: str
    operation_projection_hash: str
    before_state_root: str
    after_state_root: str
    operation: LegalOperation
    before_state: IRNode
    after_state: IRNode
    strip_root_prefix: TreePath


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _MutationBoundaryEvidenceCapture:
    frames: tuple[_MutationBoundaryFrameCapture, ...]


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _MutationBoundaryProofLaneCapture:
    record: MutationBoundaryProofAccountRecord
    record_leaf_hash: str


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _FindingLaneCapture:
    finding: Finding
    finding_leaf_hash: str


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _MigrationAccountLaneCapture:
    records: tuple[MigrationAccountRecord, ...]


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _AuthorizedNoOpLaneCapture:
    records: tuple[AuthorizedNoOpDisposition, ...]


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _OccupancyProofCapture:
    member_ordinal: int
    subject_leaf_hash: str
    slot_identity: SlotIdentity
    occupancy_proof_leaf_hash: str
    record: OccupancyProofRecord


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _AcceptedItemCapture:
    member_ordinal: int
    subject_leaf_hash: str
    accepted_item_leaf_hash: str
    record: AcceptedAccountItem


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _SubjectCapture:
    subject_root: str
    member_root: str
    members: tuple[_MemberCapture, ...]
    subject: ExecutionSubjectDescriptor


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _SnapshotCapture:
    snapshot_root: str
    node_count: int
    snapshot: ImmutableIRStateSnapshot


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _ContextCapture:
    context_root: str
    state_snapshot_schema: str
    before_state_snapshot_root: str
    node_count: int
    work_id: str
    branch_id: str
    as_of: str
    account_version_ref: ArtifactRef
    scope_query_ref: ArtifactRef
    state_namespace_id: str
    head_generation: int
    parent_checkpoint_id: str
    deterministic_runner_ref: ArtifactRef
    apply_code_ref: ArtifactRef
    schema_refs: tuple[ArtifactRef, ...]
    policy_ref: ArtifactRef
    checker_ref: ArtifactRef
    semantic_registry_refs: tuple[ArtifactRef, ...]
    temporal_selection_profile: SelectionProfile
    dependency_heads: tuple[DependencyHead, ...]
    revocation_heads: tuple[DependencyHead, ...]


def _rebuild_context_from_capture(
    captured: _ContextCapture,
    before_state: ImmutableIRStateSnapshot,
) -> TransitionContextDescriptorV2:
    """Recompute one retained context through the existing typed commitment owner."""

    boundary = StableCaptureBoundary()
    checkpoint = PinnedStateCheckpointV2(
        before_state=before_state,
        state_namespace_id=captured.state_namespace_id,
        head_generation=captured.head_generation,
        parent_checkpoint_id=captured.parent_checkpoint_id,
        work_id=captured.work_id,
        branch_id=captured.branch_id,
        account_version_ref=captured.account_version_ref,
        scope_query_ref=captured.scope_query_ref,
        capture_boundary=boundary,
        as_of=captured.as_of,
    )
    registry = SemanticRegistrySnapshot(
        refs=captured.semantic_registry_refs,
        capture_boundary=boundary,
    )
    return TransitionContextDescriptorV2(
        checkpoint=checkpoint,
        deterministic_runner_ref=captured.deterministic_runner_ref,
        apply_code_ref=captured.apply_code_ref,
        schema_refs=captured.schema_refs,
        policy_ref=captured.policy_ref,
        checker_ref=captured.checker_ref,
        semantic_registry=registry,
        capture_boundary=boundary,
        temporal_selection_profile=captured.temporal_selection_profile,
        dependency_heads=captured.dependency_heads,
        revocation_heads=captured.revocation_heads,
    )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _CoupledCapture:
    subject: _SubjectCapture
    context: _ContextCapture
    before_state: _SnapshotCapture
    after_state: _SnapshotCapture
    selection: TransitionSelectionCoordinates
    population: _PopulationCapture
    resolver_evidence: _ResolverEvidenceCapture
    landed_evidence: _LandedEvidenceCapture
    write_receipts: tuple[_WriteReceiptLaneCapture, ...]
    write_audits: tuple[_WriteAuditLaneCapture, ...]
    mutation_boundary_evidence: _MutationBoundaryEvidenceCapture
    mutation_boundary_proofs: tuple[_MutationBoundaryProofLaneCapture, ...]
    findings: tuple[_FindingLaneCapture, ...]
    migrations: _MigrationAccountLaneCapture
    authorized_noops: _AuthorizedNoOpLaneCapture
    occupancy_proofs: tuple[_OccupancyProofCapture, ...]
    accepted_items: tuple[_AcceptedItemCapture, ...]
    coverage: CoverageCertificate


def _capture_selection(selection: TransitionSelectionCoordinates) -> TransitionSelectionCoordinates:
    try:
        owned = TransitionSelectionCoordinates(
            work_id=selection.work_id,
            branch_id=selection.branch_id,
            as_of=selection.as_of,
            account_version_ref=selection.account_version_ref,
            scope_query_ref=selection.scope_query_ref,
        )
        live_id = selection.recompute_id()
    except StableCaptureGenerationChanged:
        raise
    except (TypeError, ValueError) as exc:
        raise _CaptureRejected(
            TransitionAccountPreflightRejectionCode.INPUT_SHAPE_INVALID,
            "selection coordinates violate their closed carrier grammar",
            carrier_path="selection",
        ) from exc
    if type(selection.selection_id) is not str or live_id != selection.selection_id:
        raise _CaptureRejected(
            TransitionAccountPreflightRejectionCode.SELECTION_ID_STALE,
            "selection coordinates disagree with their live identity",
            carrier_path="selection",
            expected=live_id,
            actual=(
                selection.selection_id
                if type(selection.selection_id) is str
                else type(selection.selection_id).__name__
            ),
        )
    return owned


def _exact_string_tuple(value: JsonValue, field_name: str) -> tuple[str, ...]:
    if type(value) is not tuple:
        raise TypeError(f"{field_name} must be exactly tuple")
    return tuple(
        _canonical_required(item, f"{field_name}[{index}]")
        for index, item in enumerate(value)
    )


def _owned_claim(claim: CandidateClaim, field_name: str) -> CandidateClaim:
    if type(claim) is not CandidateClaim or type(claim.candidate) is not CandidateRecord:
        raise TypeError(f"{field_name} requires an exact claim and nested candidate record")
    if type(claim.target_address) is not tuple or not claim.target_address:
        raise TypeError(f"{field_name}.target_address must be a non-empty exact tuple")
    target_address: list[tuple[str, str]] = []
    for index, pair in enumerate(claim.target_address):
        if type(pair) is not tuple or len(pair) != 2:
            raise TypeError(f"{field_name}.target_address[{index}] must be an exact pair")
        target_address.append(
            (
                _canonical_required(pair[0], f"{field_name}.target_address[{index}].kind"),
                _canonical_required(pair[1], f"{field_name}.target_address[{index}].label"),
            )
        )
    scope = claim.effective_time_scope
    if type(scope) is not EffectiveTimeScope:
        raise TypeError(f"{field_name}.effective_time_scope must be exact EffectiveTimeScope")
    if type(scope.valid_to) is not str or type(scope.recorded_at) is not str:
        raise TypeError(f"{field_name}.candidate.effective_time_scope optional times must be exact strings")
    owned_scope = EffectiveTimeScope(
        valid_from=_canonical_required(scope.valid_from, f"{field_name}.valid_from"),
        valid_to=(_canonical_required(scope.valid_to, f"{field_name}.valid_to") if scope.valid_to else ""),
        recorded_at=(_canonical_required(scope.recorded_at, f"{field_name}.recorded_at") if scope.recorded_at else ""),
    )
    if type(claim.payload_materiality_kind) is not PayloadMaterialityKind:
        raise TypeError(f"{field_name}.payload_materiality_kind must be exact PayloadMaterialityKind")
    kind = claim.payload_materiality_kind
    if type(kind.value) is not str or PayloadMaterialityKind._value2member_map_.get(kind.value) is not kind:
        raise ValueError(f"{field_name}.candidate.payload_materiality_kind must be registered")
    owned = CandidateClaim(
        source_witness_set_id=_canonical_required(claim.source_witness_set_id, f"{field_name}.source_witness_set_id"),
        candidate_set_hash=_canonical_required(claim.candidate_set_hash, f"{field_name}.candidate_set_hash"),
        candidate=CandidateRecord(
            candidate_id=_canonical_required(claim.candidate_id, f"{field_name}.candidate_id"),
            action_family=_canonical_required(claim.action_family, f"{field_name}.action_family"),
            target_address=tuple(target_address),
            target_region=_exact_string_tuple(claim.target_region, f"{field_name}.target_region"),
            payload_materiality_kind=claim.payload_materiality_kind,
            payload_materiality_commitment=_canonical_required(
                claim.payload_materiality_commitment, f"{field_name}.payload_materiality_commitment"
            ),
            effective_time_scope=owned_scope,
            extent_commitment=_canonical_required(claim.extent_commitment, f"{field_name}.extent_commitment"),
            branch_id=_canonical_required(claim.branch_id, f"{field_name}.branch_id"),
            authority_regime=_canonical_required(claim.authority_regime, f"{field_name}.authority_regime"),
            jurisdiction=_canonical_required(claim.jurisdiction, f"{field_name}.jurisdiction"),
            expected_migration_paths=_exact_string_tuple(
                claim.expected_migration_paths, f"{field_name}.expected_migration_paths"
            ),
            expected_recovery_paths=_exact_string_tuple(
                claim.expected_recovery_paths, f"{field_name}.expected_recovery_paths"
            ),
            expected_editorial_projection_paths=_exact_string_tuple(
                claim.expected_editorial_projection_paths, f"{field_name}.expected_editorial_projection_paths"
            ),
        ),
        parser_lineage_id=_canonical_required(claim.parser_lineage_id, f"{field_name}.parser_lineage_id"),
        elaborator_lineage_id=_canonical_required(claim.elaborator_lineage_id, f"{field_name}.elaborator_lineage_id"),
        lowerer_lineage_id=_canonical_required(claim.lowerer_lineage_id, f"{field_name}.lowerer_lineage_id"),
        residual_ids=_exact_string_tuple(claim.residual_ids, f"{field_name}.residual_ids"),
        forbidden_shortcuts=_exact_string_tuple(claim.forbidden_shortcuts, f"{field_name}.forbidden_shortcuts"),
    )
    cached_pairs = (
        (
            "candidate.candidate_record_leaf_hash",
            claim.candidate.candidate_record_leaf_hash,
            owned.candidate.candidate_record_leaf_hash,
        ),
        (
            "target_region_commitment",
            claim.target_region_commitment,
            owned.target_region_commitment,
        ),
        (
            "operation_materiality_commitment",
            claim.operation_materiality_commitment,
            owned.operation_materiality_commitment,
        ),
        ("candidate_claim_id", claim.candidate_claim_id, owned.candidate_claim_id),
    )
    for cache_name, cached, live in cached_pairs:
        if type(cached) is not str or cached != live:
            raise _CaptureRejected(
                TransitionAccountPreflightRejectionCode.SUBJECT_MEMBER_IDENTITY_STALE,
                "execution subject claim cached derivation disagrees with its owned reconstruction",
                carrier_path=f"{field_name}.{cache_name}",
                expected=live,
                actual=_bounded_diagnostic(cached),
            )
    return owned


def _capture_subject(subject: ExecutionSubjectDescriptor) -> _SubjectCapture:
    if type(subject.members) is not tuple or not subject.members:
        raise _CaptureRejected(
            TransitionAccountPreflightRejectionCode.INPUT_SHAPE_INVALID,
            "execution subject members must be a non-empty exact tuple",
            carrier_path="execution_subject.members",
        )
    if len(subject.members) > _MAX_ACCOUNT_LOCAL_SUBJECT_MEMBERS:
        raise _CaptureRejected(
            TransitionAccountPreflightRejectionCode.INPUT_SHAPE_INVALID,
            "execution subject exceeds the account-local member resource bound",
            carrier_path="execution_subject.members",
        )
    if type(subject.kind) is not SubjectKind:
        raise _CaptureRejected(
            TransitionAccountPreflightRejectionCode.INPUT_SHAPE_INVALID,
            "execution subject kind is outside its exact closed vocabulary",
            carrier_path="execution_subject.kind",
        )
    ordinals: list[int] = []
    captured_members: list[_MemberCapture] = []
    owned_members: list[ExecutionSubjectMember] = []
    for index, member in enumerate(subject.members):
        path = f"execution_subject.members[{index}]"
        if type(member) is not ExecutionSubjectMember:
            raise _CaptureRejected(
                TransitionAccountPreflightRejectionCode.INPUT_SHAPE_INVALID,
                "execution subject member has the wrong exact carrier type",
                carrier_path=path,
            )
        if type(member.member_ordinal) is not int:
            raise _CaptureRejected(
                TransitionAccountPreflightRejectionCode.INPUT_SHAPE_INVALID,
                "execution subject member ordinal must be exactly int",
                carrier_path=f"{path}.member_ordinal",
            )
        if type(member.candidate_claim) is not CandidateClaim:
            raise _CaptureRejected(
                TransitionAccountPreflightRejectionCode.INPUT_SHAPE_INVALID,
                "execution subject member claim has the wrong exact carrier type",
                carrier_path=f"{path}.candidate_claim",
            )
        try:
            owned_claim = _owned_claim(member.candidate_claim, f"{path}.candidate_claim")
            resolver_binding_id = _canonical_required(
                member.resolver_binding_id, f"{path}.resolver_binding_id"
            )
            owned_member = ExecutionSubjectMember(
                member_ordinal=member.member_ordinal,
                candidate_claim=owned_claim,
                resolver_binding_id=resolver_binding_id,
                closed_executable_operation=member._parsed_operation(),
            )
            parsed_operation_raw = owned_member._parsed_operation()
            if type(parsed_operation_raw) is not dict:
                raise TypeError("closed executable operation must decode to an exact dict")
            parsed_operation = _as_mapping(
                parsed_operation_raw,
                f"{path}.closed_executable_operation",
            )
            mutation_boundary_binding = _as_mapping(
                parsed_operation["mutation_boundary_binding"],
                f"{path}.mutation_boundary_binding",
            )
            raw_strip_root_prefix = _as_list(
                mutation_boundary_binding["strip_root_prefix"],
                f"{path}.mutation_boundary_binding.strip_root_prefix",
            )
            mutation_boundary_strip_root_prefix: TreePath = tuple(
                (
                    _require_str(step[0], f"{path}.mutation_boundary_binding.strip_root_prefix.kind"),
                    _require_str(step[1], f"{path}.mutation_boundary_binding.strip_root_prefix.label"),
                )
                for step in raw_strip_root_prefix
                if type(step) is list and len(step) == 2
            )
            live_claim_id = owned_claim.candidate_claim_id
            live_member_leaf = owned_member.member_leaf_hash
            branch_id = owned_claim.branch_id
        except _CaptureRejected:
            raise
        except (TypeError, ValueError, AttributeError) as exc:
            raise _CaptureRejected(
                TransitionAccountPreflightRejectionCode.INPUT_SHAPE_INVALID,
                "execution subject member violates its closed carrier grammar",
                carrier_path=path,
            ) from exc
        if (
            type(member.candidate_claim.candidate_claim_id) is not str
            or live_claim_id != member.candidate_claim.candidate_claim_id
        ):
            raise _CaptureRejected(
                TransitionAccountPreflightRejectionCode.SUBJECT_MEMBER_IDENTITY_STALE,
                "execution subject member claim cached identity disagrees with its live identity",
                carrier_path=f"{path}.candidate_claim",
                expected=live_claim_id,
                actual=(
                    member.candidate_claim.candidate_claim_id
                    if type(member.candidate_claim.candidate_claim_id) is str
                    else type(member.candidate_claim.candidate_claim_id).__name__
                ),
            )
        if type(member.member_leaf_hash) is not str or live_member_leaf != member.member_leaf_hash:
            raise _CaptureRejected(
                TransitionAccountPreflightRejectionCode.SUBJECT_MEMBER_IDENTITY_STALE,
                "execution subject member cached leaf disagrees with its live identity",
                carrier_path=f"{path}.member_leaf_hash",
                expected=live_member_leaf,
                actual=(
                    member.member_leaf_hash
                    if type(member.member_leaf_hash) is str
                    else type(member.member_leaf_hash).__name__
                ),
            )
        ordinals.append(member.member_ordinal)
        owned_members.append(owned_member)
        captured_members.append(
            _MemberCapture(
                ordinal=member.member_ordinal,
                live_leaf=live_member_leaf,
                branch_id=branch_id,
                jurisdiction=owned_claim.jurisdiction,
                candidate_claim_id=owned_claim.candidate_claim_id,
                candidate_id=owned_claim.candidate_id,
                resolver_binding_id=resolver_binding_id,
                operation_id=owned_member.operation_id,
                operation_commitment=canonical_json_hash(
                    owned_member._parsed_operation()
                ),
                mutation_boundary_operation_projection_hash=_require_str(
                    mutation_boundary_binding["legal_operation_projection_hash"],
                    f"{path}.mutation_boundary_binding.legal_operation_projection_hash",
                ),
                mutation_boundary_strip_root_prefix=(
                    mutation_boundary_strip_root_prefix
                ),
                expected_migration_paths=owned_claim.expected_migration_paths,
                expected_recovery_paths=owned_claim.expected_recovery_paths,
                expected_editorial_projection_paths=(
                    owned_claim.expected_editorial_projection_paths
                ),
            )
        )
    if ordinals != list(range(len(subject.members))):
        raise _CaptureRejected(
            TransitionAccountPreflightRejectionCode.INPUT_SHAPE_INVALID,
            "execution subject member ordinals must be ordered contiguous zero-based integers",
            carrier_path="execution_subject.members",
        )
    if subject.kind is SubjectKind.SINGLE:
        valid_shape = len(subject.members) == 1 and subject.atomic_group_id is None
    else:
        valid_shape = (
            len(subject.members) >= 2
            and type(subject.atomic_group_id) is str
            and bool(subject.atomic_group_id)
        )
    if not valid_shape:
        raise _CaptureRejected(
            TransitionAccountPreflightRejectionCode.INPUT_SHAPE_INVALID,
            "execution subject kind, members, and atomic group have inconsistent shape",
            carrier_path="execution_subject",
        )
    try:
        rebuilt_subject = ExecutionSubjectDescriptor(
            kind=subject.kind,
            members=tuple(owned_members),
            atomic_group_id=subject.atomic_group_id,
        )
        live_subject_root = subject.recompute_root()
    except (TypeError, ValueError, AttributeError) as exc:
        raise _CaptureRejected(
            TransitionAccountPreflightRejectionCode.INPUT_SHAPE_INVALID,
            "execution subject violates its closed carrier grammar",
            carrier_path="execution_subject",
        ) from exc
    if type(subject.member_root) is not str or rebuilt_subject.member_root != subject.member_root:
        raise _CaptureRejected(
            TransitionAccountPreflightRejectionCode.SUBJECT_MEMBER_ROOT_STALE,
            "execution subject cached member root disagrees with its live member set",
            carrier_path="execution_subject.member_root",
            expected=rebuilt_subject.member_root,
            actual=(
                subject.member_root
                if type(subject.member_root) is str
                else type(subject.member_root).__name__
            ),
        )
    if type(subject.execution_subject_root) is not str or (
        live_subject_root != subject.execution_subject_root
    ):
        raise _CaptureRejected(
            TransitionAccountPreflightRejectionCode.SUBJECT_ROOT_STALE,
            "execution subject cached root disagrees with its live root",
            carrier_path="execution_subject.execution_subject_root",
            expected=live_subject_root,
            actual=(
                subject.execution_subject_root
                if type(subject.execution_subject_root) is str
                else type(subject.execution_subject_root).__name__
            ),
        )
    return _SubjectCapture(
        subject_root=live_subject_root,
        member_root=rebuilt_subject.member_root,
        members=tuple(captured_members),
        subject=rebuilt_subject,
    )


def _capture_snapshot(snapshot: ImmutableIRStateSnapshot, name: str) -> _SnapshotCapture:
    try:
        owned = ImmutableIRStateSnapshot(exclusively_owned_root=snapshot.to_ir_node())
        live_root = snapshot.recompute_root()
    except (IRStateSnapshotError, TypeError, ValueError) as exc:
        raise _CaptureRejected(
            TransitionAccountPreflightRejectionCode.SNAPSHOT_ROOT_STALE,
            f"{name} violates the immutable state snapshot grammar",
            carrier_path=name,
        ) from exc
    if live_root != owned.snapshot_root:
        raise _CaptureRejected(
            TransitionAccountPreflightRejectionCode.SNAPSHOT_ROOT_STALE,
            f"{name} live root changed while it was detached",
            carrier_path=f"{name}.snapshot_root",
            expected=owned.snapshot_root,
            actual=live_root,
        )
    return _SnapshotCapture(
        snapshot_root=owned.snapshot_root,
        node_count=owned.node_count,
        snapshot=owned,
    )


def _capture_context(context: TransitionContextDescriptorV2) -> _ContextCapture:
    if type(context.checkpoint) is not PinnedStateCheckpointV2:
        raise _CaptureRejected(
            TransitionAccountPreflightRejectionCode.INPUT_SHAPE_INVALID,
            "transition context checkpoint is not checkpoint v2",
            carrier_path="transition_context.checkpoint",
        )
    try:
        context_root = context.recompute_root()
        checkpoint = context.checkpoint
        state_snapshot_schema = _canonical_required(
            checkpoint.state_snapshot_schema,
            "transition_context.checkpoint.state_snapshot_schema",
        )
        work_id = _canonical_required(checkpoint.work_id, "transition_context.checkpoint.work_id")
        branch_id = _canonical_required(
            checkpoint.branch_id, "transition_context.checkpoint.branch_id"
        )
        as_of = _canonical_required(checkpoint.as_of, "transition_context.checkpoint.as_of")
        account_version_ref = _owned_ref(
            checkpoint.account_version_ref,
            "transition_context.checkpoint.account_version_ref",
            "account_version",
        )
        scope_query_ref = _owned_ref(
            checkpoint.scope_query_ref,
            "transition_context.checkpoint.scope_query_ref",
            "scope_query",
        )
        state_namespace_id = _canonical_required(
            checkpoint.state_namespace_id,
            "transition_context.checkpoint.state_namespace_id",
        )
        if type(checkpoint.head_generation) is not int:
            raise TypeError(
                "transition_context.checkpoint.head_generation must be exactly int"
            )
        head_generation = checkpoint.head_generation
        parent_checkpoint_id = _canonical_optional(
            checkpoint.parent_checkpoint_id,
            "transition_context.checkpoint.parent_checkpoint_id",
        )
        deterministic_runner_ref = _owned_ref(
            context.deterministic_runner_ref,
            "transition_context.deterministic_runner_ref",
            "deterministic_runner",
        )
        apply_code_ref = _owned_ref(
            context.apply_code_ref,
            "transition_context.apply_code_ref",
            "apply_code",
        )
        if type(context.schema_refs) is not tuple:
            raise TypeError("transition_context.schema_refs must be exactly tuple")
        schema_refs = tuple(
            _owned_ref(
                reference,
                f"transition_context.schema_refs[{index}]",
                "schema",
            )
            for index, reference in enumerate(context.schema_refs)
        )
        policy_ref = _owned_ref(
            context.policy_ref,
            "transition_context.policy_ref",
            "policy",
        )
        checker_ref = _owned_ref(
            context.checker_ref,
            "transition_context.checker_ref",
            "checker",
        )
        profile = _owned_profile(
            context.temporal_selection_profile,
            "transition_context.temporal_selection_profile",
        )
        registry = context._semantic_registry
        if type(registry) is not SemanticRegistrySnapshot:
            raise TypeError(
                "transition_context semantic registry must be exactly "
                "SemanticRegistrySnapshot"
            )
        if type(registry.refs) is not tuple:
            raise TypeError("transition_context semantic registry refs must be tuple")
        semantic_registry_refs = tuple(
            _owned_untyped_ref(
                reference,
                f"transition_context.semantic_registry.refs[{index}]",
            )
            for index, reference in enumerate(registry.refs)
        )
        if type(context.dependency_heads) is not tuple:
            raise TypeError("transition_context.dependency_heads must be exactly tuple")
        dependency_heads = tuple(
            _owned_dependency_head(
                head, f"transition_context.dependency_heads[{index}]"
            )
            for index, head in enumerate(context.dependency_heads)
        )
        if type(context.revocation_heads) is not tuple:
            raise TypeError("transition_context.revocation_heads must be exactly tuple")
        revocation_heads = tuple(
            _owned_dependency_head(
                head, f"transition_context.revocation_heads[{index}]"
            )
            for index, head in enumerate(context.revocation_heads)
        )
    except StableCaptureGenerationChanged:
        raise
    except (TypeError, ValueError) as exc:
        raise _CaptureRejected(
            TransitionAccountPreflightRejectionCode.CONTEXT_ROOT_INVALID,
            "transition context or checkpoint violates its closed carrier grammar",
            carrier_path="transition_context",
        ) from exc
    return _ContextCapture(
        context_root=context_root,
        state_snapshot_schema=state_snapshot_schema,
        before_state_snapshot_root=checkpoint.before_state_snapshot_root,
        node_count=checkpoint.node_count,
        work_id=work_id,
        branch_id=branch_id,
        as_of=as_of,
        account_version_ref=account_version_ref,
        scope_query_ref=scope_query_ref,
        state_namespace_id=state_namespace_id,
        head_generation=head_generation,
        parent_checkpoint_id=parent_checkpoint_id,
        deterministic_runner_ref=deterministic_runner_ref,
        apply_code_ref=apply_code_ref,
        schema_refs=schema_refs,
        policy_ref=policy_ref,
        checker_ref=checker_ref,
        semantic_registry_refs=semantic_registry_refs,
        temporal_selection_profile=profile,
        dependency_heads=dependency_heads,
        revocation_heads=revocation_heads,
    )


def _capture_occurrence_record(
    record: ClosedOperationSubjectRecord,
    field_name: str,
) -> _OccurrenceCapture:
    if type(record) is not ClosedOperationSubjectRecord:
        raise _CaptureRejected(
            TransitionAccountPreflightRejectionCode.OCCURRENCE_POPULATION_SHAPE_INVALID,
            "occurrence lane payload has the wrong exact carrier type",
            carrier_path=field_name,
        )
    try:
        owned = ClosedOperationSubjectRecord(
            member_ordinal=record.member_ordinal,
            member_leaf_hash=_canonical_required(
                record.member_leaf_hash, f"{field_name}.member_leaf_hash"
            ),
            candidate_claim_id=_canonical_required(
                record.candidate_claim_id, f"{field_name}.candidate_claim_id"
            ),
            candidate_id=_canonical_required(
                record.candidate_id, f"{field_name}.candidate_id"
            ),
            op_id_trace=_canonical_required(
                record.op_id_trace, f"{field_name}.op_id_trace"
            ),
            resolver_binding_id=_canonical_required(
                record.resolver_binding_id, f"{field_name}.resolver_binding_id"
            ),
        )
        live_leaf = record.recompute_leaf_hash()
    except _CaptureRejected:
        raise
    except (TypeError, ValueError) as exc:
        raise _CaptureRejected(
            TransitionAccountPreflightRejectionCode.OCCURRENCE_POPULATION_SHAPE_INVALID,
            "occurrence record violates its closed carrier grammar",
            carrier_path=field_name,
        ) from exc
    if (
        type(record.closed_operation_subject_leaf_hash) is not str
        or record.closed_operation_subject_leaf_hash != live_leaf
        or owned.closed_operation_subject_leaf_hash != live_leaf
    ):
        raise _CaptureRejected(
            TransitionAccountPreflightRejectionCode.OCCURRENCE_RECORD_IDENTITY_STALE,
            "occurrence record cached identity disagrees with its owned reconstruction",
            carrier_path=f"{field_name}.closed_operation_subject_leaf_hash",
            expected=owned.closed_operation_subject_leaf_hash,
            actual=_bounded_diagnostic(record.closed_operation_subject_leaf_hash),
        )
    return _OccurrenceCapture(record=owned, subject_leaf=live_leaf)


def _capture_population(population: AccountLocalSubjectPopulation) -> _PopulationCapture:
    if type(population.dispositions) is not FilterResult:
        raise _CaptureRejected(
            TransitionAccountPreflightRejectionCode.OCCURRENCE_POPULATION_SHAPE_INVALID,
            "occurrence dispositions must be exactly FilterResult",
            carrier_path="occurrence_population.dispositions",
        )
    dispositions = population.dispositions
    for name, value in (
        ("accepted_items", dispositions.accepted_items),
        ("rejected_items", dispositions.rejected_items),
        ("pending_items", dispositions.pending_items),
    ):
        if type(value) is not tuple:
            raise _CaptureRejected(
                TransitionAccountPreflightRejectionCode.OCCURRENCE_POPULATION_SHAPE_INVALID,
                "occurrence disposition lanes must be exact tuples",
                carrier_path=f"occurrence_population.dispositions.{name}",
            )
    disposition_count = (
        len(dispositions.accepted_items)
        + len(dispositions.rejected_items)
        + len(dispositions.pending_items)
    )
    if disposition_count > _MAX_ACCOUNT_LOCAL_SUBJECT_MEMBERS:
        raise _CaptureRejected(
            TransitionAccountPreflightRejectionCode.OCCURRENCE_POPULATION_SHAPE_INVALID,
            "account-local subject dispositions exceed the resource bound",
            carrier_path="occurrence_population.dispositions",
        )

    accepted = tuple(
        _capture_occurrence_record(
            record,
            f"occurrence_population.dispositions.accepted_items[{index}]",
        )
        for index, record in enumerate(dispositions.accepted_items)
    )

    rejected_captures: list[_OccurrenceCapture] = []
    owned_rejected: list[RejectedItem[ClosedOperationSubjectRecord]] = []
    for index, rejected in enumerate(dispositions.rejected_items):
        path = f"occurrence_population.dispositions.rejected_items[{index}]"
        if type(rejected) is not RejectedItem:
            raise _CaptureRejected(
                TransitionAccountPreflightRejectionCode.OCCURRENCE_POPULATION_SHAPE_INVALID,
                "rejected occurrence has the wrong exact wrapper type",
                carrier_path=path,
            )
        try:
            reason = _bounded_occurrence_text(
                rejected.reason, f"{path}.reason", required=True
            )
            reason_code = _bounded_occurrence_text(
                rejected.reason_code, f"{path}.reason_code", required=False
            )
            if type(rejected.blocking) is not bool:
                raise TypeError(f"{path}.blocking must be exactly bool")
        except (TypeError, ValueError) as exc:
            raise _CaptureRejected(
                TransitionAccountPreflightRejectionCode.OCCURRENCE_POPULATION_SHAPE_INVALID,
                "rejected occurrence metadata violates its closed grammar",
                carrier_path=path,
            ) from exc
        captured_record = _capture_occurrence_record(rejected.item, f"{path}.item")
        rejected_captures.append(captured_record)
        owned_rejected.append(
            RejectedItem(
                item=captured_record.record,
                reason=reason,
                reason_code=reason_code,
                blocking=rejected.blocking,
            )
        )

    pending_captures: list[_OccurrenceCapture] = []
    owned_pending: list[PendingItem[ClosedOperationSubjectRecord]] = []
    for index, pending in enumerate(dispositions.pending_items):
        path = f"occurrence_population.dispositions.pending_items[{index}]"
        if type(pending) is not PendingItem:
            raise _CaptureRejected(
                TransitionAccountPreflightRejectionCode.OCCURRENCE_POPULATION_SHAPE_INVALID,
                "pending occurrence has the wrong exact wrapper type",
                carrier_path=path,
            )
        try:
            reason = _bounded_occurrence_text(
                pending.reason, f"{path}.reason", required=True
            )
            reason_code = _bounded_occurrence_text(
                pending.reason_code, f"{path}.reason_code", required=False
            )
            condition = _bounded_occurrence_text(
                pending.condition, f"{path}.condition", required=True
            )
        except (TypeError, ValueError) as exc:
            raise _CaptureRejected(
                TransitionAccountPreflightRejectionCode.OCCURRENCE_POPULATION_SHAPE_INVALID,
                "pending occurrence metadata violates its closed grammar",
                carrier_path=path,
            ) from exc
        captured_record = _capture_occurrence_record(pending.item, f"{path}.item")
        try:
            owned_wrapper = PendingItem(
                item=captured_record.record,
                reason=reason,
                reason_code=reason_code,
                condition=condition,
            )
        except ValueError as exc:
            raise _CaptureRejected(
                TransitionAccountPreflightRejectionCode.OCCURRENCE_POPULATION_SHAPE_INVALID,
                "pending occurrence condition is outside its closed vocabulary",
                carrier_path=f"{path}.condition",
            ) from exc
        pending_captures.append(captured_record)
        owned_pending.append(owned_wrapper)

    if type(population.pending_residual_mirrors) is not tuple:
        raise _CaptureRejected(
            TransitionAccountPreflightRejectionCode.OCCURRENCE_POPULATION_SHAPE_INVALID,
            "pending residual mirrors must be exactly tuple",
            carrier_path="occurrence_population.pending_residual_mirrors",
        )
    if len(population.pending_residual_mirrors) > _MAX_ACCOUNT_LOCAL_PENDING_MIRRORS:
        raise _CaptureRejected(
            TransitionAccountPreflightRejectionCode.OCCURRENCE_POPULATION_SHAPE_INVALID,
            "pending residual mirrors exceed the resource bound",
            carrier_path="occurrence_population.pending_residual_mirrors",
        )
    owned_residuals: list[PromotionResidual] = []
    for index, residual in enumerate(population.pending_residual_mirrors):
        path = f"occurrence_population.pending_residual_mirrors[{index}]"
        if type(residual) is not PromotionResidual:
            raise _CaptureRejected(
                TransitionAccountPreflightRejectionCode.OCCURRENCE_POPULATION_SHAPE_INVALID,
                "occurrence residual has the wrong exact carrier type",
                carrier_path=path,
            )
        try:
            code = _canonical_required(residual.code, f"{path}.code")
            if type(residual.blocking) is not bool or type(residual.open) is not bool:
                raise TypeError("residual flags must be exactly bool")
            subject_id = _canonical_optional(residual.subject_id, f"{path}.subject_id")
            detail_hash = _canonical_optional(residual.detail_hash, f"{path}.detail_hash")
            owned_residual = PromotionResidual(
                code=code,
                blocking=residual.blocking,
                open=residual.open,
                subject_id=subject_id,
                detail_hash=detail_hash,
            )
            live_id = residual.recompute_id()
        except (TypeError, ValueError) as exc:
            raise _CaptureRejected(
                TransitionAccountPreflightRejectionCode.OCCURRENCE_POPULATION_SHAPE_INVALID,
                "occurrence residual violates its closed carrier grammar",
                carrier_path=path,
            ) from exc
        if type(residual.residual_id) is not str or residual.residual_id != live_id:
            raise _CaptureRejected(
                TransitionAccountPreflightRejectionCode.OCCURRENCE_RESIDUAL_IDENTITY_STALE,
                "occurrence residual cached identity disagrees with its live identity",
                carrier_path=f"{path}.residual_id",
                expected=owned_residual.residual_id,
                actual=_bounded_diagnostic(residual.residual_id),
            )
        owned_residuals.append(owned_residual)

    if type(population.coverage) is not CoverageCertificate:
        raise _CaptureRejected(
            TransitionAccountPreflightRejectionCode.OCCURRENCE_POPULATION_SHAPE_INVALID,
            "occurrence coverage has the wrong exact carrier type",
            carrier_path="occurrence_population.coverage",
        )
    coverage = population.coverage
    try:
        for field_name, value in (
            ("total", coverage.total),
            ("owned", coverage.owned),
            ("benign", coverage.benign),
            ("residual", coverage.residual),
            ("violation", coverage.violation),
        ):
            if type(value) is not int:
                raise TypeError(f"coverage.{field_name} must be exactly int")
        if type(coverage.totality_claimed) is not bool:
            raise TypeError("coverage.totality_claimed must be exactly bool")
        if type(coverage.universe_identity) is not str:
            raise TypeError("coverage.universe_identity must be exactly str")
        if type(coverage.universe_enumeration_root) is not str:
            raise TypeError("coverage.universe_enumeration_root must be exactly str")
        owned_coverage = CoverageCertificate(
            unit=_canonical_required(coverage.unit, "occurrence_population.coverage.unit"),
            total=coverage.total,
            owned=coverage.owned,
            benign=coverage.benign,
            residual=coverage.residual,
            violation=coverage.violation,
            totality_claimed=coverage.totality_claimed,
            assertion_state=coverage.assertion_state,
            universe_identity=coverage.universe_identity,
            universe_enumeration_root=coverage.universe_enumeration_root,
        )
    except (TypeError, ValueError) as exc:
        raise _CaptureRejected(
            TransitionAccountPreflightRejectionCode.OCCURRENCE_POPULATION_SHAPE_INVALID,
            "occurrence coverage violates its closed carrier grammar",
            carrier_path="occurrence_population.coverage",
        ) from exc
    return _PopulationCapture(
        accepted=accepted,
        rejected=tuple(rejected_captures),
        pending=tuple(pending_captures),
        rejected_items=tuple(owned_rejected),
        pending_items=tuple(owned_pending),
        pending_residual_mirrors=tuple(owned_residuals),
        coverage=owned_coverage,
    )


def _capture_transition_coverage(coverage: CoverageCertificate) -> CoverageCertificate:
    if type(coverage) is not CoverageCertificate:
        raise _CaptureRejected(
            TransitionAccountPreflightRejectionCode.COVERAGE_SHAPE_INVALID,
            "transition coverage has the wrong exact carrier type",
            carrier_path="coverage",
        )
    try:
        unit = _canonical_required(coverage.unit, "coverage.unit")
        if len(unit) > _MAX_COVERAGE_UNIT_LENGTH:
            raise ValueError("coverage.unit exceeds its resource bound")
        counts: list[int] = []
        for field_name, value in (
            ("total", coverage.total),
            ("owned", coverage.owned),
            ("benign", coverage.benign),
            ("residual", coverage.residual),
            ("violation", coverage.violation),
        ):
            if type(value) is not int:
                raise TypeError(f"coverage.{field_name} must be exactly int")
            if value > _MAX_ACCOUNT_LOCAL_SUBJECT_MEMBERS:
                raise ValueError(f"coverage.{field_name} exceeds its resource bound")
            counts.append(value)
        if type(coverage.totality_claimed) is not bool:
            raise TypeError("coverage.totality_claimed must be exactly bool")
        if type(coverage.universe_identity) is not str:
            raise TypeError("coverage.universe_identity must be exactly str")
        if type(coverage.universe_enumeration_root) is not str:
            raise TypeError("coverage.universe_enumeration_root must be exactly str")
        return CoverageCertificate(
            unit=unit,
            total=counts[0],
            owned=counts[1],
            benign=counts[2],
            residual=counts[3],
            violation=counts[4],
            totality_claimed=coverage.totality_claimed,
            assertion_state=coverage.assertion_state,
            universe_identity=coverage.universe_identity,
            universe_enumeration_root=coverage.universe_enumeration_root,
        )
    except (AttributeError, TypeError, ValueError) as exc:
        raise _CaptureRejected(
            TransitionAccountPreflightRejectionCode.COVERAGE_SHAPE_INVALID,
            "transition coverage violates its closed carrier grammar",
            carrier_path="coverage",
        ) from exc


def _capture_write_receipt_lane(
    records: tuple[WriteReceiptAccountRecord, ...],
) -> tuple[_WriteReceiptLaneCapture, ...]:
    if type(records) is not tuple or len(records) > _MAX_ACCOUNT_LOCAL_LANDED_WRITES:
        raise _CaptureRejected(
            TransitionAccountPreflightRejectionCode.WRITE_RECEIPT_LANE_SHAPE_INVALID,
            "write-receipt account lane must be an exact resource-bounded tuple",
            carrier_path="write_receipts",
        )
    captured: list[_WriteReceiptLaneCapture] = []
    for index, record in enumerate(records):
        path = f"write_receipts[{index}]"
        if type(record) is not WriteReceiptAccountRecord:
            raise _CaptureRejected(
                TransitionAccountPreflightRejectionCode.WRITE_RECEIPT_LANE_SHAPE_INVALID,
                "write-receipt lane record has the wrong exact carrier type",
                carrier_path=path,
            )
        try:
            owned = capture_write_receipt_account_record(record)
        except LandedWriteAccountRecordIdentityStale as exc:
            raise _CaptureRejected(
                TransitionAccountPreflightRejectionCode.WRITE_RECEIPT_LANE_IDENTITY_STALE,
                "write-receipt lane cached identity disagrees with reconstruction",
                carrier_path=f"{path}.write_receipt_account_leaf_hash",
                actual=_bounded_diagnostic(record.write_receipt_account_leaf_hash),
            ) from exc
        except (AttributeError, RecursionError, TypeError, ValueError) as exc:
            raise _CaptureRejected(
                TransitionAccountPreflightRejectionCode.WRITE_RECEIPT_LANE_SHAPE_INVALID,
                "write-receipt lane record violates its closed carrier grammar",
                carrier_path=path,
            ) from exc
        captured.append(
            _WriteReceiptLaneCapture(
                member_ordinal=owned.member_ordinal,
                receipt_ordinal=owned.receipt_ordinal,
                subject_leaf_hash=owned.subject_leaf_hash,
                operation_id=owned.receipt.op_id,
                receipt_leaf_hash=owned.write_receipt_account_leaf_hash,
                record=owned,
            )
        )
    return tuple(captured)


def _capture_write_audit_lane(
    records: tuple[ObservedWriteAuditAccountRecord, ...],
) -> tuple[_WriteAuditLaneCapture, ...]:
    if type(records) is not tuple or len(records) > _MAX_ACCOUNT_LOCAL_LANDED_WRITES:
        raise _CaptureRejected(
            TransitionAccountPreflightRejectionCode.WRITE_AUDIT_LANE_SHAPE_INVALID,
            "write-audit account lane must be an exact resource-bounded tuple",
            carrier_path="write_audits",
        )
    captured: list[_WriteAuditLaneCapture] = []
    for index, record in enumerate(records):
        path = f"write_audits[{index}]"
        if type(record) is not ObservedWriteAuditAccountRecord:
            raise _CaptureRejected(
                TransitionAccountPreflightRejectionCode.WRITE_AUDIT_LANE_SHAPE_INVALID,
                "write-audit lane record has the wrong exact carrier type",
                carrier_path=path,
            )
        try:
            owned = capture_observed_write_audit_account_record(record)
        except LandedWriteAccountRecordIdentityStale as exc:
            raise _CaptureRejected(
                TransitionAccountPreflightRejectionCode.WRITE_AUDIT_LANE_IDENTITY_STALE,
                "write-audit lane cached identity disagrees with reconstruction",
                carrier_path=f"{path}.observed_write_audit_account_leaf_hash",
                actual=_bounded_diagnostic(
                    record.observed_write_audit_account_leaf_hash
                ),
            ) from exc
        except (AttributeError, RecursionError, TypeError, ValueError) as exc:
            raise _CaptureRejected(
                TransitionAccountPreflightRejectionCode.WRITE_AUDIT_LANE_SHAPE_INVALID,
                "write-audit lane record violates its closed carrier grammar",
                carrier_path=path,
            ) from exc
        captured.append(
            _WriteAuditLaneCapture(
                member_ordinal=owned.member_ordinal,
                receipt_ordinal=owned.receipt_ordinal,
                subject_leaf_hash=owned.subject_leaf_hash,
                operation_id=owned.audit.op_id,
                audit_leaf_hash=owned.observed_write_audit_account_leaf_hash,
                record=owned,
            )
        )
    return tuple(captured)


def _detach_parse_witness(witness: ParseWitness | None) -> ParseWitness | None:
    """Rebuild parse provenance without retaining caller-owned mappings."""

    if witness is None:
        return None
    resolution = witness.resolution
    owned_resolution = (
        None
        if resolution is None
        else ResolutionWitness(
            resolver_rule_id=resolution.resolver_rule_id,
            antecedent_span=resolution.antecedent_span,
            context=(
                dict(resolution.context)
                if resolution.context is not None
                else None
            ),
        )
    )
    return ParseWitness(
        rule_id=witness.rule_id,
        source_span=witness.source_span,
        resolution=owned_resolution,
    )


def _detach_mutation_boundary_proof(proof: MutationBoundaryProof) -> MutationBoundaryProof:
    """Reconstruct the immutable proof waist and re-freeze its detail map."""

    if type(proof) is not MutationBoundaryProof:
        raise TypeError("proof must be exactly MutationBoundaryProof")
    return MutationBoundaryProof(
        proof_id=proof.proof_id,
        jurisdiction=proof.jurisdiction,
        materialization_surface=proof.materialization_surface,
        operation_id=proof.operation_id,
        owner_phase=proof.owner_phase,
        rule_id=proof.rule_id,
        boundary_proof_status=proof.boundary_proof_status,
        source_artifact_id=proof.source_artifact_id,
        action=proof.action,
        intrinsic_operation_id=proof.intrinsic_operation_id,
        operation_parse_witness=_detach_parse_witness(proof.operation_parse_witness),
        helper=proof.helper,
        outcome=proof.outcome,
        selected_target_paths=proof.selected_target_paths,
        allowed_mutation_regions=proof.allowed_mutation_regions,
        changed_paths=proof.changed_paths,
        covered_changed_paths=proof.covered_changed_paths,
        unexplained_changed_paths=proof.unexplained_changed_paths,
        declared_allowance_paths=proof.declared_allowance_paths,
        declared_recovery_paths=proof.declared_recovery_paths,
        declared_recovery_rule_ids=proof.declared_recovery_rule_ids,
        declared_migration_paths=proof.declared_migration_paths,
        declared_migration_rule_ids=proof.declared_migration_rule_ids,
        matched_allowance_rule_ids=proof.matched_allowance_rule_ids,
        result_codes=proof.result_codes,
        path_set_invariant_holds=proof.path_set_invariant_holds,
        safe_default=proof.safe_default,
        forbidden_shortcuts=proof.forbidden_shortcuts,
        detail=dict(proof.detail),
    )


def _detach_occupancy_proof_record(record: OccupancyProofRecord) -> OccupancyProofRecord:
    """Reconstruct an occupancy proof from its typed fields."""

    if type(record) is not OccupancyProofRecord:
        raise TypeError("record must be exactly OccupancyProofRecord")
    if type(record.observed_before) is not SlotState:
        raise TypeError("observed_before must be exactly SlotState")
    slot_identity = SlotIdentity(
        parent_path=tuple(record.slot_identity.parent_path),
        kind=record.slot_identity.kind,
        label=record.slot_identity.label,
    )
    observed_before = SlotState(
        identity=slot_identity,
        occupancy=record.observed_before.occupancy,
        last_modified_by=record.observed_before.last_modified_by,
        tombstone_text=record.observed_before.tombstone_text,
    )
    transition = record.validated_transition
    if transition is not None and type(transition) is not OccupancyTransition:
        raise TypeError(
            "validated_transition (observed-after state) must be exactly "
            "OccupancyTransition or None"
        )
    owned_transition = (
        None
        if transition is None
        else OccupancyTransition(
            from_state=transition.from_state,
            to_state=transition.to_state,
            action=transition.action,
        )
    )
    policy = record.contract.occupancy
    owned_contract = ExecutionContract(
        occupancy=OccupancyPolicy(
            primary_expected_from=frozenset(policy.primary_expected_from),
            allowed_from=frozenset(policy.allowed_from),
            result=policy.result,
        ),
        coverage=record.contract.coverage,
        insert_order=record.contract.insert_order,
        placeholder=record.contract.placeholder,
    )
    return OccupancyProofRecord(
        member_ordinal=record.member_ordinal,
        subject_leaf_hash=record.subject_leaf_hash,
        slot_identity=slot_identity,
        observed_before=observed_before,
        intended_action=record.intended_action,
        contract=owned_contract,
        validated_transition=owned_transition,
        disposition=record.disposition,
        reason_code=record.reason_code,
    )


def _detach_authorized_noop(record: AuthorizedNoOpDisposition) -> AuthorizedNoOpDisposition:
    """Reconstruct the no-op disposition and its typed no-op code."""

    if type(record) is not AuthorizedNoOpDisposition:
        raise TypeError("record must be exactly AuthorizedNoOpDisposition")
    return AuthorizedNoOpDisposition(
        member_ordinal=record.member_ordinal,
        subject_leaf_hash=record.subject_leaf_hash,
        noop=NoopIdempotent(code=record.noop.code),
        authorization_rule_id=record.authorization_rule_id,
        resolver_binding_id=record.resolver_binding_id,
        mutation_boundary_proof_id=record.mutation_boundary_proof_id,
        occupancy_reason_code=record.occupancy_reason_code,
    )


def _detach_legal_address(address: LegalAddress) -> LegalAddress:
    """Rebuild an address so even post-construction tampering cannot alias."""

    if type(address) is not LegalAddress:
        raise TypeError("address must be exactly LegalAddress")
    return LegalAddress(
        path=tuple(tuple(step) for step in address.path),
        special=address.special,
        ordinals=tuple(tuple(pair) for pair in address.ordinals),
        root=address.root,
    )


def _detach_ir_node(node: IRNode) -> IRNode:
    """Rebuild an IR subtree and re-freeze every attribute value."""

    if type(node) is not IRNode:
        raise TypeError("node must be exactly IRNode")
    return IRNode(
        kind=node.kind,
        label=node.label,
        text=node.text,
        attrs=dict(node.attrs),
        children=tuple(_detach_ir_node(child) for child in node.children),
    )


def _detach_scope_predicate(predicate: ScopePredicate) -> ScopePredicate:
    if type(predicate) is not ScopePredicate:
        raise TypeError("scope predicate must be exactly ScopePredicate")
    return ScopePredicate(
        dimension=predicate.dimension,
        includes=frozenset(predicate.includes),
    )


def _detach_text_selector(selector: TextSelector) -> TextSelector:
    if type(selector) is not TextSelector:
        raise TypeError("text selector must be exactly TextSelector")
    return TextSelector(
        match_text=selector.match_text,
        occurrence=selector.occurrence,
        end_occurrence=selector.end_occurrence,
        end_match_text=selector.end_match_text,
        occurrence_mode=selector.occurrence_mode,
        selection=selector.selection,
    )


def _detach_text_patch(patch: TextPatchSpec) -> TextPatchSpec:
    if type(patch) is not TextPatchSpec:
        raise TypeError("text patch must be exactly TextPatchSpec")
    return TextPatchSpec(
        kind=patch.kind,
        selector=_detach_text_selector(patch.selector),
        replacement=patch.replacement,
    )


def _detach_text_split(split: TextSplitSpec) -> TextSplitSpec:
    if type(split) is not TextSplitSpec:
        raise TypeError("text split must be exactly TextSplitSpec")
    children = tuple(
        TextSplitChildSpec(
            kind=child.kind,
            label=child.label,
            end_selector=(
                _detach_text_selector(child.end_selector)
                if child.end_selector is not None
                else None
            ),
        )
        for child in split.children
    )
    return TextSplitSpec(
        prefix_selector=_detach_text_selector(split.prefix_selector),
        children=children,
        source_rule_id=split.source_rule_id,
    )


def _detach_target_version_dependency(
    dependency: TargetVersionDependency,
) -> TargetVersionDependency:
    if type(dependency) is not TargetVersionDependency:
        raise TypeError("target version dependency must be exactly TargetVersionDependency")
    return TargetVersionDependency(
        source_statute_id=dependency.source_statute_id,
        target=_detach_legal_address(dependency.target),
        rule_id=dependency.rule_id,
        source_span=tuple(dependency.source_span),
    )


def _detach_operation_source(source: OperationSource) -> OperationSource:
    if type(source) is not OperationSource:
        raise TypeError("operation source must be exactly OperationSource")
    expiry_chain = tuple(
        ExpiryOverride(
            source_statute_id=override.source_statute_id,
            source_title=override.source_title,
            enacted=override.enacted,
            effective=override.effective,
            new_expires=override.new_expires,
            section_labels=frozenset(override.section_labels),
        )
        for override in source.expiry_chain
    )
    source_anchor = source.source_anchor
    owned_anchor = (
        None
        if source_anchor is None
        else SourceAnchor(
            source_artifact_id=source_anchor.source_artifact_id,
            byte_offset=source_anchor.byte_offset,
            byte_len=source_anchor.byte_len,
            quote_hash=source_anchor.quote_hash,
        )
    )
    return OperationSource(
        statute_id=source.statute_id,
        title=source.title,
        enacted=source.enacted,
        effective=source.effective,
        expires=source.expires,
        expires_original=source.expires_original,
        expiry_chain=expiry_chain,
        raw_text=source.raw_text,
        source_anchor=owned_anchor,
        corrected_by=source.corrected_by,
        commencement_source=source.commencement_source,
        commencement_title=source.commencement_title,
        authority_layer=source.authority_layer,
        legal_status=source.legal_status,
        branch_id=source.branch_id,
        scenario_id=source.scenario_id,
        expected_apply_count=source.expected_apply_count,
    )


def _detach_parameter_update(update: ParameterUpdateSpec) -> ParameterUpdateSpec:
    if type(update) is not ParameterUpdateSpec:
        raise TypeError("parameter update must be exactly ParameterUpdateSpec")
    return ParameterUpdateSpec(
        rule_id=update.rule_id,
        kind=update.kind,
        before_value=update.before_value,
        after_value=update.after_value,
        source_clause_digest=update.source_clause_digest,
    )


def _detach_range_migration(
    migration: RangeMigrationSpec,
) -> RangeMigrationSpec:
    if type(migration) is not RangeMigrationSpec:
        raise TypeError("range migration must be exactly RangeMigrationSpec")
    return RangeMigrationSpec(
        steps=tuple(
            RangeMigrationStep(
                source=_detach_legal_address(step.source),
                destination=_detach_legal_address(step.destination),
            )
            for step in migration.steps
        ),
        rule_id=migration.rule_id,
    )


def _detach_execution_authorization(  # pep649-forward-ref: import cycle with execution_authorization
    value: "ExecutionAuthorization | None",  # pep649-forward-ref: import cycle with execution_authorization
) -> "ExecutionAuthorization | None":
    """Rebuild the evidence carrier without importing it at module load time."""

    if value is None:
        return None
    from lawvm.core.execution_authorization import ExecutionAuthorization

    if type(value) is not ExecutionAuthorization:
        raise TypeError("execution authorization must be exactly ExecutionAuthorization")
    return ExecutionAuthorization(
        assessment_verdict=value.assessment_verdict,
        authorization_status=value.authorization_status,
        authorization_rule_id=value.authorization_rule_id,
        owner_phase=value.owner_phase,
        strict_disposition=value.strict_disposition,
        quirks_disposition=value.quirks_disposition,
        validator_status=value.validator_status,
        required_proofs=tuple(value.required_proofs),
        safe_default=value.safe_default,
        forbidden_shortcuts=tuple(value.forbidden_shortcuts),
        detail=dict(value.detail),
    )


def _detach_scope_confidence(
    value: ScopeConfidence | None,
) -> ScopeConfidence | None:
    """Invoke frontend-owned detachment without interpreting local fields."""

    if value is None:
        return None
    if ScopeConfidence not in type(value).__mro__:
        raise UnregisteredScopeConfidence(value)
    detached = value.detached_scope_confidence()
    if type(detached) is not type(value):
        raise TypeError("scope confidence detachment must preserve its exact type")
    if detached is value:
        raise TypeError("scope confidence detachment must return a newly owned value")
    return detached


def _detach_legal_operation(operation: LegalOperation) -> LegalOperation:
    """Reconstruct the complete typed operation carrier for account capture."""

    if type(operation) is not LegalOperation:
        raise TypeError("operation must be exactly LegalOperation")
    return LegalOperation(
        op_id=operation.op_id,
        sequence=operation.sequence,
        action=operation.action,
        target=_detach_legal_address(operation.target),
        payload=(
            _detach_ir_node(operation.payload)
            if operation.payload is not None
            else None
        ),
        anchor=(
            _detach_legal_address(operation.anchor)
            if operation.anchor is not None
            else None
        ),
        destination=(
            _detach_legal_address(operation.destination)
            if operation.destination is not None
            else None
        ),
        source=(
            _detach_operation_source(operation.source)
            if operation.source is not None
            else None
        ),
        applicability=tuple(
            _detach_scope_predicate(predicate)
            for predicate in operation.applicability
        ),
        provenance_tags=tuple(operation.provenance_tags),
        text_patch=(
            _detach_text_patch(operation.text_patch)
            if operation.text_patch is not None
            else None
        ),
        group_id=operation.group_id,
        witness_rule_id=operation.witness_rule_id,
        parse_witness=_detach_parse_witness(operation.parse_witness),
        scope_confidence=_detach_scope_confidence(operation.scope_confidence),
        move_destination=(
            _detach_legal_address(operation.move_destination)
            if operation.move_destination is not None
            else None
        ),
        raw_text=operation.raw_text,
        execution_authorization=_detach_execution_authorization(
            operation.execution_authorization
        ),
        target_version_dependency=(
            _detach_target_version_dependency(operation.target_version_dependency)
            if operation.target_version_dependency is not None
            else None
        ),
        text_split=(
            _detach_text_split(operation.text_split)
            if operation.text_split is not None
            else None
        ),
        parameter_update=(
            _detach_parameter_update(operation.parameter_update)
            if operation.parameter_update is not None
            else None
        ),
        insert_order=operation.insert_order,
        range_migration=(
            _detach_range_migration(operation.range_migration)
            if operation.range_migration is not None
            else None
        ),
        snapshot_ownership=operation.snapshot_ownership,
    )


def _capture_mutation_boundary_proof_lane(
    records: tuple[MutationBoundaryProofAccountRecord, ...],
) -> tuple[_MutationBoundaryProofLaneCapture, ...]:
    if type(records) is not tuple or len(records) > _MAX_ACCOUNT_LOCAL_SUBJECT_MEMBERS:
        raise _CaptureRejected(
            TransitionAccountPreflightRejectionCode.MUTATION_BOUNDARY_PROOF_LANE_SHAPE_INVALID,
            "mutation-boundary proof lane must be an exact resource-bounded tuple",
            carrier_path="mutation_boundary_proofs",
        )
    captured: list[_MutationBoundaryProofLaneCapture] = []
    for index, record in enumerate(records):
        path = f"mutation_boundary_proofs[{index}]"
        if type(record) is not MutationBoundaryProofAccountRecord:
            raise _CaptureRejected(
                TransitionAccountPreflightRejectionCode.MUTATION_BOUNDARY_PROOF_LANE_SHAPE_INVALID,
                "mutation-boundary proof record has the wrong exact carrier type",
                carrier_path=path,
            )
        try:
            live_leaf = record.recompute_leaf_hash()
            owned = MutationBoundaryProofAccountRecord(
                member_ordinal=record.member_ordinal,
                apply_sequence_ordinal=record.apply_sequence_ordinal,
                subject_leaf_hash=record.subject_leaf_hash,
                proof=_detach_mutation_boundary_proof(record.proof),
            )
            owned_leaf = owned.recompute_leaf_hash()
        except (AttributeError, RecursionError, TypeError, ValueError) as exc:
            raise _CaptureRejected(
                TransitionAccountPreflightRejectionCode.MUTATION_BOUNDARY_PROOF_LANE_SHAPE_INVALID,
                "mutation-boundary proof record violates its closed carrier grammar",
                carrier_path=path,
            ) from exc
        if (
            type(record.mutation_boundary_proof_account_leaf_hash) is not str
            or record.mutation_boundary_proof_account_leaf_hash != live_leaf
            or owned.mutation_boundary_proof_account_leaf_hash != owned_leaf
            or owned_leaf != live_leaf
        ):
            raise _CaptureRejected(
                TransitionAccountPreflightRejectionCode.MUTATION_BOUNDARY_PROOF_LANE_IDENTITY_STALE,
                "mutation-boundary proof record cached identity is stale",
                carrier_path=(
                    f"{path}.mutation_boundary_proof_account_leaf_hash"
                ),
                expected=owned_leaf,
                actual=_bounded_diagnostic(
                    record.mutation_boundary_proof_account_leaf_hash
                ),
            )
        captured.append(
            _MutationBoundaryProofLaneCapture(
                record=owned,
                record_leaf_hash=live_leaf,
            )
        )
    return tuple(captured)


def _capture_finding_lane(
    findings: tuple[Finding, ...],
) -> tuple[_FindingLaneCapture, ...]:
    if type(findings) is not tuple or len(findings) > _MAX_ACCOUNT_LOCAL_FINDINGS:
        raise _CaptureRejected(
            TransitionAccountPreflightRejectionCode.FINDING_LANE_SHAPE_INVALID,
            "findings must be an exact resource-bounded tuple",
            carrier_path="findings",
        )
    captured: list[_FindingLaneCapture] = []
    for index, finding in enumerate(findings):
        path = f"findings[{index}]"
        try:
            projection: FindingAccountProjection = (
                capture_finding_account_projection(finding)
            )
        except (AttributeError, RecursionError, TypeError, ValueError) as exc:
            raise _CaptureRejected(
                TransitionAccountPreflightRejectionCode.FINDING_LANE_SHAPE_INVALID,
                "finding violates the closed account finding grammar",
                carrier_path=path,
            ) from exc
        captured.append(
            _FindingLaneCapture(
                finding=projection.finding,
                finding_leaf_hash=projection.finding_leaf_hash,
            )
        )
    return tuple(captured)


def _capture_migration_account_lane(
    migrations: tuple[MigrationAccountRecord, ...],
) -> _MigrationAccountLaneCapture:
    if type(migrations) is not tuple or len(migrations) > _MAX_ACCOUNT_LOCAL_SUBJECT_MEMBERS:
        raise _CaptureRejected(
            TransitionAccountPreflightRejectionCode.MIGRATION_ACCOUNT_LANE_SHAPE_INVALID,
            "migrations must be an exact resource-bounded tuple",
            carrier_path="migrations",
        )
    for index, record in enumerate(migrations):
        if type(record) is not MigrationAccountRecord:
            raise _CaptureRejected(
                TransitionAccountPreflightRejectionCode.MIGRATION_ACCOUNT_RECORD_SHAPE_INVALID,
                "migration account entry has the wrong exact carrier type",
                carrier_path=f"migrations[{index}]",
            )
    if migrations:
        raise _CaptureRejected(
            TransitionAccountPreflightRejectionCode.MIGRATION_ACCOUNT_LANE_NOT_ADMITTED,
            "nonempty migration accounts require record-level source witness "
            "resolution and registered witness normalization",
            carrier_path="migrations",
        )
    return _MigrationAccountLaneCapture(records=())


def _capture_authorized_noop_lane(
    authorized_noops: tuple[AuthorizedNoOpDisposition, ...],
) -> _AuthorizedNoOpLaneCapture:
    if (
        type(authorized_noops) is not tuple
        or len(authorized_noops) > _MAX_ACCOUNT_LOCAL_SUBJECT_MEMBERS
    ):
        raise _CaptureRejected(
            TransitionAccountPreflightRejectionCode.AUTHORIZED_NOOP_LANE_SHAPE_INVALID,
            "authorized no-ops must be an exact resource-bounded tuple",
            carrier_path="authorized_noops",
        )
    captured: list[AuthorizedNoOpDisposition] = []
    for index, record in enumerate(authorized_noops):
        path = f"authorized_noops[{index}]"
        if type(record) is not AuthorizedNoOpDisposition:
            raise _CaptureRejected(
                TransitionAccountPreflightRejectionCode.AUTHORIZED_NOOP_RECORD_SHAPE_INVALID,
                "authorized no-op entry has the wrong exact carrier type",
                carrier_path=path,
            )
        try:
            live_leaf = record.recompute_leaf_hash()
            owned = _detach_authorized_noop(record)
            owned_leaf = owned.recompute_leaf_hash()
        except (AttributeError, RecursionError, TypeError, ValueError) as exc:
            raise _CaptureRejected(
                TransitionAccountPreflightRejectionCode.AUTHORIZED_NOOP_RECORD_SHAPE_INVALID,
                "authorized no-op record violates its closed carrier grammar",
                carrier_path=path,
            ) from exc
        if (
            type(record.authorized_noop_leaf_hash) is not str
            or record.authorized_noop_leaf_hash != live_leaf
            or owned.authorized_noop_leaf_hash != owned_leaf
            or owned_leaf != live_leaf
        ):
            raise _CaptureRejected(
                TransitionAccountPreflightRejectionCode.AUTHORIZED_NOOP_IDENTITY_STALE,
                "authorized no-op record cached identity is stale",
                carrier_path=f"{path}.authorized_noop_leaf_hash",
                expected=owned_leaf,
                actual=_bounded_diagnostic(record.authorized_noop_leaf_hash),
            )
        captured.append(owned)
    return _AuthorizedNoOpLaneCapture(records=tuple(captured))


def _capture_resolver_evidence(
    evidence: AccountLocalResolverEvidence,
) -> _ResolverEvidenceCapture:
    if type(evidence.resolver_bindings) is not tuple:
        raise _CaptureRejected(
            TransitionAccountPreflightRejectionCode.RESOLVER_EVIDENCE_SHAPE_INVALID,
            "resolver evidence records must be exactly tuple",
            carrier_path="resolver_evidence.resolver_bindings",
        )
    if len(evidence.resolver_bindings) > _MAX_ACCOUNT_LOCAL_SUBJECT_MEMBERS:
        raise _CaptureRejected(
            TransitionAccountPreflightRejectionCode.RESOLVER_EVIDENCE_SHAPE_INVALID,
            "resolver evidence exceeds the account-local member bound",
            carrier_path="resolver_evidence.resolver_bindings",
        )
    captured: list[_ResolverRecordCapture] = []
    for index, record in enumerate(evidence.resolver_bindings):
        path = f"resolver_evidence.resolver_bindings[{index}]"
        if type(record) is not ResolverBindingAccountRecord:
            raise _CaptureRejected(
                TransitionAccountPreflightRejectionCode.RESOLVER_EVIDENCE_SHAPE_INVALID,
                "resolver evidence record has the wrong exact carrier type",
                carrier_path=path,
            )
        try:
            owned_record = capture_resolver_binding_account_record(record)
            live_leaf = owned_record.recompute_leaf_hash()
        except ResolverBindingAccountRecordIdentityStale as exc:
            raise _CaptureRejected(
                TransitionAccountPreflightRejectionCode.RESOLVER_EVIDENCE_IDENTITY_STALE,
                "resolver evidence cached identity disagrees with reconstruction",
                carrier_path=f"{path}.resolver_binding_account_leaf_hash",
                actual=_bounded_diagnostic(record.resolver_binding_account_leaf_hash),
            ) from exc
        except (TypeError, ValueError, RuntimeError) as exc:
            raise _CaptureRejected(
                TransitionAccountPreflightRejectionCode.RESOLVER_EVIDENCE_SHAPE_INVALID,
                "resolver evidence violates its closed carrier grammar",
                carrier_path=path,
            ) from exc
        captured.append(
            _ResolverRecordCapture(
                member_ordinal=owned_record.member_ordinal,
                member_leaf_hash=owned_record.subject_leaf_hash,
                binding_id=owned_record.binding.binding_id,
                target_path=owned_record.binding.target_path,
                record_leaf_hash=live_leaf,
                record=owned_record,
            )
        )
    return _ResolverEvidenceCapture(records=tuple(captured))


def _capture_occupancy_proofs(
    occupancy_proofs: tuple[OccupancyProofRecord, ...],
) -> tuple[_OccupancyProofCapture, ...]:
    if type(occupancy_proofs) is not tuple:
        raise _CaptureRejected(
            TransitionAccountPreflightRejectionCode.OCCUPANCY_PROOF_SHAPE_INVALID,
            "occupancy proofs must be exactly tuple",
            carrier_path="occupancy_proofs",
        )
    if len(occupancy_proofs) > _MAX_ACCOUNT_LOCAL_SUBJECT_MEMBERS:
        raise _CaptureRejected(
            TransitionAccountPreflightRejectionCode.OCCUPANCY_PROOF_SHAPE_INVALID,
            "occupancy proofs exceed the account-local member bound",
            carrier_path="occupancy_proofs",
        )
    captured: list[_OccupancyProofCapture] = []
    for index, record in enumerate(occupancy_proofs):
        path = f"occupancy_proofs[{index}]"
        if type(record) is not OccupancyProofRecord:
            raise _CaptureRejected(
                TransitionAccountPreflightRejectionCode.OCCUPANCY_PROOF_SHAPE_INVALID,
                "occupancy proof has the wrong exact carrier type",
                carrier_path=path,
            )
        try:
            owned_record = _detach_occupancy_proof_record(record)
            live_leaf = record.recompute_leaf_hash()
            owned_leaf = owned_record.recompute_leaf_hash()
            slot_identity = owned_record.slot_identity
        except AttributeError as exc:
            raise _CaptureRejected(
                TransitionAccountPreflightRejectionCode.OCCUPANCY_PROOF_SHAPE_INVALID,
                "occupancy proof has an inaccessible observed-before or "
                "observed-after field",
                carrier_path=path,
                actual=type(exc).__name__,
            ) from exc
        except (RecursionError, TypeError, ValueError) as exc:
            raise _CaptureRejected(
                TransitionAccountPreflightRejectionCode.OCCUPANCY_PROOF_SHAPE_INVALID,
                "occupancy proof violates its closed carrier grammar",
                carrier_path=path,
                actual=type(exc).__name__,
            ) from exc
        if (
            type(record.occupancy_proof_leaf_hash) is not str
            or record.occupancy_proof_leaf_hash != live_leaf
            or owned_record.occupancy_proof_leaf_hash != owned_leaf
            or owned_leaf != live_leaf
        ):
            raise _CaptureRejected(
                TransitionAccountPreflightRejectionCode.OCCUPANCY_PROOF_IDENTITY_STALE,
                "occupancy proof cached identity disagrees with live reconstruction",
                carrier_path=f"{path}.occupancy_proof_leaf_hash",
                expected=live_leaf,
                actual=_bounded_diagnostic(record.occupancy_proof_leaf_hash),
            )
        if (
            owned_record.disposition is not ProofCheckStatus.CLEAN
            or owned_record.validated_transition is None
        ):
            raise _CaptureRejected(
                TransitionAccountPreflightRejectionCode.OCCUPANCY_PROOF_NOT_CLEAN,
                "account preflight requires one clean validated occupancy transition",
                carrier_path=path,
            )
        captured.append(
            _OccupancyProofCapture(
                member_ordinal=owned_record.member_ordinal,
                subject_leaf_hash=owned_record.subject_leaf_hash,
                slot_identity=slot_identity,
                occupancy_proof_leaf_hash=live_leaf,
                record=owned_record,
            )
        )
    return tuple(captured)


def _capture_accepted_items(
    accepted_items: tuple[AcceptedAccountItem, ...],
) -> tuple[_AcceptedItemCapture, ...]:
    if type(accepted_items) is not tuple:
        raise _CaptureRejected(
            TransitionAccountPreflightRejectionCode.ACCEPTED_ITEM_SHAPE_INVALID,
            "accepted items must be exactly tuple",
            carrier_path="accepted_items",
        )
    if len(accepted_items) > _MAX_ACCOUNT_LOCAL_SUBJECT_MEMBERS:
        raise _CaptureRejected(
            TransitionAccountPreflightRejectionCode.ACCEPTED_ITEM_SHAPE_INVALID,
            "accepted items exceed the account-local member bound",
            carrier_path="accepted_items",
        )
    captured: list[_AcceptedItemCapture] = []
    for index, item in enumerate(accepted_items):
        path = f"accepted_items[{index}]"
        if type(item) is not AcceptedAccountItem:
            raise _CaptureRejected(
                TransitionAccountPreflightRejectionCode.ACCEPTED_ITEM_SHAPE_INVALID,
                "accepted item has the wrong exact carrier type",
                carrier_path=path,
            )
        try:
            owned_item = AcceptedAccountItem(
                member_ordinal=item.member_ordinal,
                subject_leaf_hash=item.subject_leaf_hash,
            )
            live_leaf = item.recompute_leaf_hash()
        except (TypeError, ValueError) as exc:
            raise _CaptureRejected(
                TransitionAccountPreflightRejectionCode.ACCEPTED_ITEM_SHAPE_INVALID,
                "accepted item violates its closed carrier grammar",
                carrier_path=path,
            ) from exc
        if (
            type(item.accepted_account_item_leaf_hash) is not str
            or item.accepted_account_item_leaf_hash != live_leaf
            or owned_item.accepted_account_item_leaf_hash != live_leaf
        ):
            raise _CaptureRejected(
                TransitionAccountPreflightRejectionCode.ACCEPTED_ITEM_IDENTITY_STALE,
                "accepted item cached identity disagrees with live reconstruction",
                carrier_path=f"{path}.accepted_account_item_leaf_hash",
                expected=live_leaf,
                actual=_bounded_diagnostic(item.accepted_account_item_leaf_hash),
            )
        captured.append(
            _AcceptedItemCapture(
                member_ordinal=owned_item.member_ordinal,
                subject_leaf_hash=owned_item.subject_leaf_hash,
                accepted_item_leaf_hash=live_leaf,
                record=owned_item,
            )
        )
    return tuple(captured)


def _capture_landed_frame_snapshot(
    snapshot: ImmutableIRStateSnapshot,
    field_name: str,
) -> tuple[_SnapshotCapture, IRNode]:
    if type(snapshot) is not ImmutableIRStateSnapshot:
        raise _CaptureRejected(
            TransitionAccountPreflightRejectionCode.LANDED_EVIDENCE_SHAPE_INVALID,
            "landed validation frame state has the wrong exact carrier type",
            carrier_path=field_name,
        )
    try:
        owned = ImmutableIRStateSnapshot(exclusively_owned_root=snapshot.to_ir_node())
        live_root = snapshot.recompute_root()
        owned_ir = owned.to_ir_node()
    except (IRStateSnapshotError, TypeError, ValueError) as exc:
        raise _CaptureRejected(
            TransitionAccountPreflightRejectionCode.LANDED_EVIDENCE_SHAPE_INVALID,
            "landed validation frame state violates the closed snapshot grammar",
            carrier_path=field_name,
        ) from exc
    if (
        type(snapshot.snapshot_root) is not str
        or snapshot.snapshot_root != live_root
        or owned.snapshot_root != live_root
    ):
        raise _CaptureRejected(
            TransitionAccountPreflightRejectionCode.LANDED_EVIDENCE_IDENTITY_STALE,
            "landed validation frame state has stale cached identity",
            carrier_path=f"{field_name}.snapshot_root",
            expected=owned.snapshot_root,
            actual=_bounded_diagnostic(snapshot.snapshot_root),
        )
    return (
        _SnapshotCapture(
            snapshot_root=owned.snapshot_root,
            node_count=owned.node_count,
            snapshot=owned,
        ),
        owned_ir,
    )


def _capture_landed_evidence(
    evidence: AccountLocalLandedEvidence,
) -> _LandedEvidenceCapture:
    if type(evidence.frames) is not tuple:
        raise _CaptureRejected(
            TransitionAccountPreflightRejectionCode.LANDED_EVIDENCE_SHAPE_INVALID,
            "landed evidence frames must be exactly tuple",
            carrier_path="landed_evidence.frames",
        )
    if len(evidence.frames) > _MAX_ACCOUNT_LOCAL_LANDED_WRITES:
        raise _CaptureRejected(
            TransitionAccountPreflightRejectionCode.LANDED_EVIDENCE_SHAPE_INVALID,
            "landed evidence exceeds its frame-count bound",
            carrier_path="landed_evidence.frames",
        )
    captured: list[_LandedWriteFrameCapture] = []
    state_node_count = 0
    for index, frame in enumerate(evidence.frames):
        path = f"landed_evidence.frames[{index}]"
        if type(frame) is not LandedWriteValidationFrame:
            raise _CaptureRejected(
                TransitionAccountPreflightRejectionCode.LANDED_EVIDENCE_SHAPE_INVALID,
                "landed evidence frame has the wrong exact carrier type",
                carrier_path=path,
            )
        try:
            receipt = capture_write_receipt_account_record(frame.receipt)
            audit = capture_observed_write_audit_account_record(frame.audit)
        except LandedWriteAccountRecordIdentityStale as exc:
            raise _CaptureRejected(
                TransitionAccountPreflightRejectionCode.LANDED_EVIDENCE_IDENTITY_STALE,
                "landed receipt or audit cached identity is stale",
                carrier_path=path,
            ) from exc
        except (TypeError, ValueError) as exc:
            raise _CaptureRejected(
                TransitionAccountPreflightRejectionCode.LANDED_EVIDENCE_SHAPE_INVALID,
                "landed receipt or audit violates its closed carrier grammar",
                carrier_path=path,
            ) from exc
        receipt_header = (
            receipt.member_ordinal,
            receipt.receipt_ordinal,
            receipt.subject_leaf_hash,
        )
        audit_header = (
            audit.member_ordinal,
            audit.receipt_ordinal,
            audit.subject_leaf_hash,
        )
        if receipt_header != audit_header:
            raise _CaptureRejected(
                TransitionAccountPreflightRejectionCode.LANDED_EVIDENCE_MEMBER_MISMATCH,
                "landed receipt and audit occurrence envelopes disagree",
                carrier_path=path,
            )
        if receipt.receipt.op_id != audit.audit.op_id:
            raise _CaptureRejected(
                TransitionAccountPreflightRejectionCode.LANDED_EVIDENCE_OPERATION_MISMATCH,
                "landed receipt and audit operation ids disagree",
                carrier_path=path,
            )
        before, before_ir = _capture_landed_frame_snapshot(
            frame.before_state, f"{path}.before_state"
        )
        after, after_ir = _capture_landed_frame_snapshot(
            frame.after_state, f"{path}.after_state"
        )
        state_node_count += before.node_count + after.node_count
        if state_node_count > _MAX_ACCOUNT_LOCAL_LANDED_STATE_NODES:
            raise _CaptureRejected(
                TransitionAccountPreflightRejectionCode.LANDED_EVIDENCE_SHAPE_INVALID,
                "landed evidence exceeds its aggregate state-node bound",
                carrier_path="landed_evidence.frames",
            )
        captured.append(
            _LandedWriteFrameCapture(
                member_ordinal=receipt.member_ordinal,
                receipt_ordinal=receipt.receipt_ordinal,
                subject_leaf_hash=receipt.subject_leaf_hash,
                operation_id=receipt.receipt.op_id,
                receipt_leaf_hash=receipt.write_receipt_account_leaf_hash,
                audit_leaf_hash=audit.observed_write_audit_account_leaf_hash,
                before_state_root=before.snapshot_root,
                after_state_root=after.snapshot_root,
                receipt=receipt,
                audit=audit,
                before_state=before_ir,
                after_state=after_ir,
            )
        )
    return _LandedEvidenceCapture(frames=tuple(captured))


def _capture_mutation_boundary_evidence(
    evidence: AccountLocalMutationBoundaryEvidence,
) -> _MutationBoundaryEvidenceCapture:
    if type(evidence.frames) is not tuple:
        raise _CaptureRejected(
            TransitionAccountPreflightRejectionCode.MUTATION_BOUNDARY_EVIDENCE_SHAPE_INVALID,
            "mutation-boundary evidence frames must be exactly tuple",
            carrier_path="mutation_boundary_evidence.frames",
        )
    if len(evidence.frames) > _MAX_ACCOUNT_LOCAL_SUBJECT_MEMBERS:
        raise _CaptureRejected(
            TransitionAccountPreflightRejectionCode.MUTATION_BOUNDARY_EVIDENCE_SHAPE_INVALID,
            "mutation-boundary evidence exceeds its frame-count bound",
            carrier_path="mutation_boundary_evidence.frames",
        )
    captured: list[_MutationBoundaryFrameCapture] = []
    state_node_count = 0
    for index, frame in enumerate(evidence.frames):
        path = f"mutation_boundary_evidence.frames[{index}]"
        if type(frame) is not MutationBoundaryValidationFrame:
            raise _CaptureRejected(
                TransitionAccountPreflightRejectionCode.MUTATION_BOUNDARY_EVIDENCE_SHAPE_INVALID,
                "mutation-boundary frame has the wrong exact carrier type",
                carrier_path=path,
            )
        try:
            operation = _detach_legal_operation(frame.operation)
            operation_projection_hash = canonical_json_hash(
                closed_legal_operation_projection(operation)
            )
            before, _before_ir = _capture_landed_frame_snapshot(
                frame.before_state,
                f"{path}.before_state",
            )
            after, _after_ir = _capture_landed_frame_snapshot(
                frame.after_state,
                f"{path}.after_state",
            )
            prefix_issues = validate_tree_path(
                frame.strip_root_prefix,
                field_name=f"{path}.strip_root_prefix",
            )
            if prefix_issues:
                raise ValueError("; ".join(prefix_issues))
        except (AttributeError, RecursionError, TypeError, ValueError) as exc:
            raise _CaptureRejected(
                TransitionAccountPreflightRejectionCode.MUTATION_BOUNDARY_EVIDENCE_SHAPE_INVALID,
                "mutation-boundary frame violates its closed carrier grammar",
                carrier_path=path,
            ) from exc
        if operation_projection_hash != frame.operation_projection_hash:
            raise _CaptureRejected(
                TransitionAccountPreflightRejectionCode.MUTATION_BOUNDARY_EVIDENCE_IDENTITY_STALE,
                "mutation-boundary operation projection commitment is stale",
                carrier_path=f"{path}.operation_projection_hash",
                expected=operation_projection_hash,
                actual=_bounded_diagnostic(frame.operation_projection_hash),
            )
        if (
            type(frame.apply_sequence_ordinal) is not int
            or frame.apply_sequence_ordinal < 0
        ):
            raise _CaptureRejected(
                TransitionAccountPreflightRejectionCode.MUTATION_BOUNDARY_EVIDENCE_SHAPE_INVALID,
                "mutation-boundary apply ordinal must be an exact non-negative int",
                carrier_path=f"{path}.apply_sequence_ordinal",
            )
        state_node_count += before.node_count + after.node_count
        if state_node_count > _MAX_ACCOUNT_LOCAL_LANDED_STATE_NODES:
            raise _CaptureRejected(
                TransitionAccountPreflightRejectionCode.MUTATION_BOUNDARY_EVIDENCE_SHAPE_INVALID,
                "mutation-boundary evidence exceeds its aggregate state-node bound",
                carrier_path="mutation_boundary_evidence.frames",
            )
        captured.append(
            _MutationBoundaryFrameCapture(
                member_ordinal=frame.member_ordinal,
                apply_sequence_ordinal=frame.apply_sequence_ordinal,
                subject_leaf_hash=frame.subject_leaf_hash,
                subject_operation_commitment=frame.subject_operation_commitment,
                operation_id=operation.op_id,
                operation_projection_hash=operation_projection_hash,
                before_state_root=before.snapshot_root,
                after_state_root=after.snapshot_root,
                operation=operation,
                before_state=_before_ir,
                after_state=_after_ir,
                strip_root_prefix=frame.strip_root_prefix,
            )
        )
    return _MutationBoundaryEvidenceCapture(frames=tuple(captured))


def _capture_all_inputs(
    *,
    execution_subject: ExecutionSubjectDescriptor,
    transition_context: TransitionContextDescriptorV2,
    before_state: ImmutableIRStateSnapshot,
    after_state: ImmutableIRStateSnapshot,
    selection: TransitionSelectionCoordinates,
    occurrence_population: AccountLocalSubjectPopulation,
    resolver_evidence: AccountLocalResolverEvidence,
    landed_evidence: AccountLocalLandedEvidence,
    write_receipts: tuple[WriteReceiptAccountRecord, ...],
    write_audits: tuple[ObservedWriteAuditAccountRecord, ...],
    mutation_boundary_evidence: AccountLocalMutationBoundaryEvidence,
    mutation_boundary_proofs: tuple[MutationBoundaryProofAccountRecord, ...],
    findings: tuple[Finding, ...],
    migrations: tuple[MigrationAccountRecord, ...],
    authorized_noops: tuple[AuthorizedNoOpDisposition, ...],
    occupancy_proofs: tuple[OccupancyProofRecord, ...],
    accepted_items: tuple[AcceptedAccountItem, ...],
    coverage: CoverageCertificate,
) -> _CoupledCapture:
    return _CoupledCapture(
        subject=_capture_subject(execution_subject),
        context=_capture_context(transition_context),
        before_state=_capture_snapshot(before_state, "before_state"),
        after_state=_capture_snapshot(after_state, "after_state"),
        selection=_capture_selection(selection),
        population=_capture_population(occurrence_population),
        resolver_evidence=_capture_resolver_evidence(resolver_evidence),
        landed_evidence=_capture_landed_evidence(landed_evidence),
        write_receipts=_capture_write_receipt_lane(write_receipts),
        write_audits=_capture_write_audit_lane(write_audits),
        mutation_boundary_evidence=_capture_mutation_boundary_evidence(
            mutation_boundary_evidence
        ),
        mutation_boundary_proofs=_capture_mutation_boundary_proof_lane(
            mutation_boundary_proofs
        ),
        findings=_capture_finding_lane(findings),
        migrations=_capture_migration_account_lane(migrations),
        authorized_noops=_capture_authorized_noop_lane(authorized_noops),
        occupancy_proofs=_capture_occupancy_proofs(occupancy_proofs),
        accepted_items=_capture_accepted_items(accepted_items),
        coverage=_capture_transition_coverage(coverage),
    )


def _content_from_capture(
    captured: _CoupledCapture,
) -> _TransitionAccountContentRC0:
    """Emit RC content only from the already-owned second stable capture."""

    return _TransitionAccountContentRC0(
        execution_subject=captured.subject.subject,
        transition_context=_rebuild_context_from_capture(
            captured.context,
            captured.before_state.snapshot,
        ),
        before_state=captured.before_state.snapshot,
        after_state=captured.after_state.snapshot,
        closed_operation_subjects=tuple(
            item.record for item in captured.population.accepted
        ),
        resolver_bindings=tuple(
            item.record for item in captured.resolver_evidence.records
        ),
        write_receipts=tuple(item.record for item in captured.write_receipts),
        observed_write_audits=tuple(item.record for item in captured.write_audits),
        mutation_boundary_proofs=tuple(
            item.record for item in captured.mutation_boundary_proofs
        ),
        occupancy_proofs=tuple(item.record for item in captured.occupancy_proofs),
        migrations=captured.migrations.records,
        findings=tuple(item.finding for item in captured.findings),
        accepted_items=tuple(item.record for item in captured.accepted_items),
        rejected_items=captured.population.rejected_items,
        residuals=captured.population.pending_residual_mirrors,
        coverage=captured.coverage,
        authorized_noops=captured.authorized_noops.records,
    )


def preflight_transition_account_inputs(
    *,
    execution_subject: ExecutionSubjectDescriptor,
    transition_context: TransitionContextDescriptorV2,
    before_state: ImmutableIRStateSnapshot,
    after_state: ImmutableIRStateSnapshot,
    selection: TransitionSelectionCoordinates,
    occurrence_population: AccountLocalSubjectPopulation,
    resolver_evidence: AccountLocalResolverEvidence,
    landed_evidence: AccountLocalLandedEvidence,
    write_receipts: tuple[WriteReceiptAccountRecord, ...],
    write_audits: tuple[ObservedWriteAuditAccountRecord, ...],
    mutation_boundary_evidence: AccountLocalMutationBoundaryEvidence,
    mutation_boundary_proofs: tuple[MutationBoundaryProofAccountRecord, ...],
    findings: tuple[Finding, ...],
    migrations: tuple[MigrationAccountRecord, ...],
    authorized_noops: tuple[AuthorizedNoOpDisposition, ...],
    occupancy_proofs: tuple[OccupancyProofRecord, ...],
    accepted_items: tuple[AcceptedAccountItem, ...],
    coverage: CoverageCertificate,
    allow_ordered_authorized_noops: bool = False,
) -> CoreTransitionAccountPreflightOutcome:
    """Preflight exact partial joins and emit only a compact RC commitment.

    This proves snapshot-to-checkpoint equality, claimed-selection-to-checkpoint
    equality, and member-branch-to-checkpoint equality. It does not prove that
    the committed runner materialized that selection; the dry-run verifier owns
    that question. A clean result is an exact process-local core-check receipt.
    Its compact commitment is not a validated account, self-contained proof,
    adapter proof, or authority grant.
    """

    exact_types = (
        (execution_subject, ExecutionSubjectDescriptor, "execution_subject"),
        (transition_context, TransitionContextDescriptorV2, "transition_context"),
        (before_state, ImmutableIRStateSnapshot, "before_state"),
        (after_state, ImmutableIRStateSnapshot, "after_state"),
        (selection, TransitionSelectionCoordinates, "selection"),
        (
            occurrence_population,
            AccountLocalSubjectPopulation,
            "occurrence_population",
        ),
        (resolver_evidence, AccountLocalResolverEvidence, "resolver_evidence"),
        (landed_evidence, AccountLocalLandedEvidence, "landed_evidence"),
        (
            mutation_boundary_evidence,
            AccountLocalMutationBoundaryEvidence,
            "mutation_boundary_evidence",
        ),
    )
    for value, expected_type, carrier_path in exact_types:
        if type(value) is not expected_type:
            return _rejected(
                TransitionAccountPreflightRejectionCode.INPUT_SHAPE_INVALID,
                f"{carrier_path} has the wrong exact carrier type",
                carrier_path=carrier_path,
                expected=expected_type.__name__,
                actual=type(value).__name__,
            )

    if type(occupancy_proofs) is not tuple:
        return _rejected(
            TransitionAccountPreflightRejectionCode.OCCUPANCY_PROOF_SHAPE_INVALID,
            "occupancy proofs must be exactly tuple",
            carrier_path="occupancy_proofs",
        )
    if type(accepted_items) is not tuple:
        return _rejected(
            TransitionAccountPreflightRejectionCode.ACCEPTED_ITEM_SHAPE_INVALID,
            "accepted items must be exactly tuple",
            carrier_path="accepted_items",
        )

    boundary = transition_context._capture_boundary
    if type(boundary) is not StableCaptureBoundary:
        return _rejected(
            TransitionAccountPreflightRejectionCode.INPUT_SHAPE_INVALID,
            "transition context has no exact stable capture boundary",
            carrier_path="transition_context.capture_boundary",
        )

    def validate_coupled_inputs() -> CoreTransitionAccountPreflightOutcome:
        try:
            first = _capture_all_inputs(
                execution_subject=execution_subject,
                transition_context=transition_context,
                before_state=before_state,
                after_state=after_state,
                selection=selection,
                occurrence_population=occurrence_population,
                resolver_evidence=resolver_evidence,
                landed_evidence=landed_evidence,
                write_receipts=write_receipts,
                write_audits=write_audits,
                mutation_boundary_evidence=mutation_boundary_evidence,
                mutation_boundary_proofs=mutation_boundary_proofs,
                findings=findings,
                migrations=migrations,
                authorized_noops=authorized_noops,
                occupancy_proofs=occupancy_proofs,
                accepted_items=accepted_items,
                coverage=coverage,
            )
            captured = _capture_all_inputs(
                execution_subject=execution_subject,
                transition_context=transition_context,
                before_state=before_state,
                after_state=after_state,
                selection=selection,
                occurrence_population=occurrence_population,
                resolver_evidence=resolver_evidence,
                landed_evidence=landed_evidence,
                write_receipts=write_receipts,
                write_audits=write_audits,
                mutation_boundary_evidence=mutation_boundary_evidence,
                mutation_boundary_proofs=mutation_boundary_proofs,
                findings=findings,
                migrations=migrations,
                authorized_noops=authorized_noops,
                occupancy_proofs=occupancy_proofs,
                accepted_items=accepted_items,
                coverage=coverage,
            )
        except _CaptureRejected as rejection:
            return rejection.to_result()
        if first != captured:
            return _rejected(
                TransitionAccountPreflightRejectionCode.MIXED_ERA_INPUT,
                "transition inputs changed between the two complete capture passes",
                carrier_path="transition_inputs",
            )

        finding_hashes = tuple(
            item.finding_leaf_hash for item in captured.findings
        )
        if len(finding_hashes) != len(set(finding_hashes)):
            return _rejected(
                TransitionAccountPreflightRejectionCode.FINDING_LANE_DUPLICATE,
                "finding lane contains duplicate account-set leaf identities",
                carrier_path="findings",
            )
        if finding_hashes != tuple(sorted(finding_hashes)):
            return _rejected(
                TransitionAccountPreflightRejectionCode.FINDING_LANE_ORDER_MISMATCH,
                "finding lane must follow canonical account-set leaf order",
                carrier_path="findings",
            )
        for index, item in enumerate(captured.findings):
            if item.finding.blocking:
                return _rejected(
                    TransitionAccountPreflightRejectionCode.FINDING_BLOCKING_PRESENT,
                    "blocking finding cannot advance to the clean account frontier",
                    carrier_path=f"findings[{index}]",
                    actual=item.finding.kind,
                )

        checkpoint = captured.context
        captured_before = captured.before_state
        captured_selection = captured.selection
        if checkpoint.state_snapshot_schema != SCHEMA_IR_STATE_SNAPSHOT:
            return _rejected(
                TransitionAccountPreflightRejectionCode.BEFORE_CHECKPOINT_SCHEMA_MISMATCH,
                "checkpoint and before snapshot use different state recipes",
                carrier_path="transition_context.checkpoint.state_snapshot_schema",
                expected=SCHEMA_IR_STATE_SNAPSHOT,
                actual=checkpoint.state_snapshot_schema,
            )
        if checkpoint.before_state_snapshot_root != captured_before.snapshot_root:
            return _rejected(
                TransitionAccountPreflightRejectionCode.BEFORE_CHECKPOINT_ROOT_MISMATCH,
                "checkpoint does not bind the supplied attrs-complete before snapshot",
                carrier_path="transition_context.checkpoint.before_state_snapshot_root",
                expected=checkpoint.before_state_snapshot_root,
                actual=captured_before.snapshot_root,
            )
        if checkpoint.node_count != captured_before.node_count:
            return _rejected(
                TransitionAccountPreflightRejectionCode.BEFORE_CHECKPOINT_NODE_COUNT_MISMATCH,
                "checkpoint and before snapshot node counts differ",
                carrier_path="transition_context.checkpoint.node_count",
                expected=str(checkpoint.node_count),
                actual=str(captured_before.node_count),
            )

        coordinate_pairs = (
            ("work_id", captured_selection.work_id, checkpoint.work_id),
            ("branch_id", captured_selection.branch_id, checkpoint.branch_id),
            ("as_of", captured_selection.as_of, checkpoint.as_of),
            (
                "account_version_ref",
                captured_selection.account_version_ref.content_hash,
                checkpoint.account_version_ref.content_hash,
            ),
            (
                "scope_query_ref",
                captured_selection.scope_query_ref.content_hash,
                checkpoint.scope_query_ref.content_hash,
            ),
        )
        for name, supplied, pinned in coordinate_pairs:
            if supplied != pinned:
                return _rejected(
                    TransitionAccountPreflightRejectionCode.SELECTION_CHECKPOINT_MISMATCH,
                    "claimed selection coordinate disagrees with the pinned checkpoint",
                    carrier_path=f"selection.{name}",
                    expected=pinned,
                    actual=supplied,
                )
        if captured_selection.account_version_ref != checkpoint.account_version_ref:
            return _rejected(
                TransitionAccountPreflightRejectionCode.SELECTION_CHECKPOINT_MISMATCH,
                "claimed account-version reference disagrees with the pinned checkpoint",
                carrier_path="selection.account_version_ref",
            )
        if captured_selection.scope_query_ref != checkpoint.scope_query_ref:
            return _rejected(
                TransitionAccountPreflightRejectionCode.SELECTION_CHECKPOINT_MISMATCH,
                "claimed scope-query reference disagrees with the pinned checkpoint",
                carrier_path="selection.scope_query_ref",
            )
        for index, member in enumerate(captured.subject.members):
            if member.branch_id != checkpoint.branch_id:
                return _rejected(
                    TransitionAccountPreflightRejectionCode.MEMBER_BRANCH_MISMATCH,
                    "execution member branch disagrees with the checkpoint branch",
                    carrier_path=f"execution_subject.members[{index}].candidate_claim.branch_id",
                    expected=checkpoint.branch_id,
                    actual=member.branch_id,
                )

        population = captured.population
        lanes = (
            ("accepted_items", population.accepted),
            ("rejected_items", population.rejected),
            ("pending_items", population.pending),
        )
        lane_keys: dict[str, tuple[str, ...]] = {}
        for lane_name, occurrences in lanes:
            keys = tuple(item.record.member_leaf_hash for item in occurrences)
            lane_keys[lane_name] = keys
            if len(keys) != len(set(keys)):
                return _rejected(
                    TransitionAccountPreflightRejectionCode.OCCURRENCE_DUPLICATE_WITHIN_LANE,
                    "one execution-subject member occurs more than once in a disposition lane",
                    carrier_path=f"occurrence_population.dispositions.{lane_name}",
                )
        for left_name, right_name in (
            ("accepted_items", "rejected_items"),
            ("accepted_items", "pending_items"),
            ("rejected_items", "pending_items"),
        ):
            overlap = set(lane_keys[left_name]) & set(lane_keys[right_name])
            if overlap:
                return _rejected(
                    TransitionAccountPreflightRejectionCode.OCCURRENCE_CROSS_LANE_OVERLAP,
                    "one execution-subject member occurs in multiple disposition lanes",
                    carrier_path="occurrence_population.dispositions",
                )

        subject_by_leaf = {member.live_leaf: member for member in captured.subject.members}
        population_by_leaf = {
            occurrence.record.member_leaf_hash: occurrence
            for _, occurrences in lanes
            for occurrence in occurrences
        }
        subject_keys = set(subject_by_leaf)
        population_keys = set(population_by_leaf)
        if subject_keys - population_keys:
            return _rejected(
                TransitionAccountPreflightRejectionCode.OCCURRENCE_SUBJECT_SHORTFALL,
                "the occurrence population does not account for every execution-subject member",
                carrier_path="occurrence_population.dispositions",
            )
        if population_keys - subject_keys:
            return _rejected(
                TransitionAccountPreflightRejectionCode.OCCURRENCE_SUBJECT_SURPLUS,
                "the occurrence population contains a member outside the execution subject",
                carrier_path="occurrence_population.dispositions",
            )
        if (
            not population.rejected
            and not population.pending
            and lane_keys["accepted_items"]
            != tuple(member.live_leaf for member in captured.subject.members)
        ):
            return _rejected(
                TransitionAccountPreflightRejectionCode.OCCURRENCE_SUBJECT_ORDER_MISMATCH,
                "clean accepted occurrences must follow execution-subject member order",
                carrier_path=(
                    "occurrence_population.dispositions.accepted_items"
                ),
            )

        for member_leaf, occurrence in population_by_leaf.items():
            member = subject_by_leaf[member_leaf]
            record = occurrence.record
            bindings = (
                ("member_ordinal", record.member_ordinal, member.ordinal),
                (
                    "candidate_claim_id",
                    record.candidate_claim_id,
                    member.candidate_claim_id,
                ),
                ("candidate_id", record.candidate_id, member.candidate_id),
                (
                    "resolver_binding_id",
                    record.resolver_binding_id,
                    member.resolver_binding_id,
                ),
                ("op_id_trace", record.op_id_trace, member.operation_id),
            )
            for field_name, actual, expected in bindings:
                if actual != expected:
                    return _rejected(
                        TransitionAccountPreflightRejectionCode.OCCURRENCE_SUBJECT_BINDING_MISMATCH,
                        "occurrence record disagrees with its execution-subject member",
                        carrier_path=f"occurrence_population.{field_name}",
                        expected=str(expected),
                        actual=str(actual),
                    )

        expected_coverage = CoverageCertificate(
            unit=_ACCOUNT_LOCAL_SUBJECT_COVERAGE_UNIT,
            total=len(captured.subject.members),
            owned=len(population.accepted),
            benign=0,
            residual=len(population.pending),
            violation=len(population.rejected),
            totality_claimed=True,
        )
        if population.coverage != expected_coverage:
            return _rejected(
                TransitionAccountPreflightRejectionCode.OCCURRENCE_COVERAGE_MISMATCH,
                "occurrence coverage does not exactly describe the disposition partition",
                carrier_path="occurrence_population.coverage",
            )

        expected_pending_residuals = tuple(
            PromotionResidual(
                code=_TRANSITION_OCCURRENCE_PENDING_CODE,
                blocking=True,
                open=True,
                subject_id=pending.item.member_leaf_hash,
                detail_hash=transition_occurrence_pending_detail_hash(pending),
            )
            for pending in population.pending_items
        )
        actual_residual_ids = tuple(
            item.residual_id for item in population.pending_residual_mirrors
        )
        expected_residual_ids = tuple(
            item.residual_id for item in expected_pending_residuals
        )
        actual_counts = Counter(actual_residual_ids)
        expected_counts = Counter(expected_residual_ids)
        if any(count > 1 for count in actual_counts.values()):
            return _rejected(
                TransitionAccountPreflightRejectionCode.OCCURRENCE_PENDING_RESIDUAL_DUPLICATE,
                "one pending residual mirror occurs more than once",
                carrier_path="occurrence_population.pending_residual_mirrors",
            )
        if expected_counts - actual_counts:
            return _rejected(
                TransitionAccountPreflightRejectionCode.OCCURRENCE_PENDING_RESIDUAL_MISSING,
                "a pending occurrence has no exact open blocking residual mirror",
                carrier_path="occurrence_population.pending_residual_mirrors",
            )
        if actual_counts - expected_counts:
            return _rejected(
                TransitionAccountPreflightRejectionCode.OCCURRENCE_PENDING_RESIDUAL_SURPLUS,
                "the population carries a mirror not owned by a pending occurrence",
                carrier_path="occurrence_population.pending_residual_mirrors",
            )

        captured_accepted_items = captured.accepted_items
        accepted_item_keys = tuple(
            item.subject_leaf_hash for item in captured_accepted_items
        )
        if len(accepted_item_keys) != len(set(accepted_item_keys)):
            return _rejected(
                TransitionAccountPreflightRejectionCode.ACCEPTED_ITEM_POPULATION_MISMATCH,
                "one accepted population member has multiple accepted-item records",
                carrier_path="accepted_items",
            )
        expected_accepted = tuple(
            (
                occurrence.record.member_ordinal,
                occurrence.record.member_leaf_hash,
            )
            for occurrence in population.accepted
        )
        actual_accepted = tuple(
            (item.member_ordinal, item.subject_leaf_hash)
            for item in captured_accepted_items
        )
        for index, item in enumerate(captured_accepted_items):
            member = subject_by_leaf.get(item.subject_leaf_hash)
            if member is None or item.member_ordinal != member.ordinal:
                return _rejected(
                    TransitionAccountPreflightRejectionCode.ACCEPTED_ITEM_MEMBER_MISMATCH,
                    "accepted item does not bind one exact execution-subject member",
                    carrier_path=f"accepted_items[{index}]",
                )
        if actual_accepted != expected_accepted:
            return _rejected(
                TransitionAccountPreflightRejectionCode.ACCEPTED_ITEM_POPULATION_MISMATCH,
                "accepted items do not exactly conserve the accepted population in order",
                carrier_path="accepted_items",
            )
        if not population.rejected and not population.pending:
            expected_clean_coverage = CoverageCertificate(
                unit=_ACCOUNT_LOCAL_SUBJECT_COVERAGE_UNIT,
                total=len(captured.subject.members),
                owned=len(captured_accepted_items),
                benign=0,
                residual=0,
                violation=0,
                totality_claimed=True,
            )
            if (
                captured.coverage != population.coverage
                or captured.coverage != expected_clean_coverage
                or not captured.coverage.is_partition()
            ):
                return _rejected(
                    TransitionAccountPreflightRejectionCode.COVERAGE_POPULATION_MISMATCH,
                    "transition coverage does not equal the clean conserved "
                    "occurrence-population denominator",
                    carrier_path="coverage",
                )
        elif captured.coverage != population.coverage:
            return _rejected(
                TransitionAccountPreflightRejectionCode.COVERAGE_POPULATION_MISMATCH,
                "transition coverage does not equal the captured occurrence-population coverage",
                carrier_path="coverage",
            )

        resolver_records = captured.resolver_evidence.records
        resolver_keys = tuple(record.member_leaf_hash for record in resolver_records)
        if len(resolver_keys) != len(set(resolver_keys)):
            return _rejected(
                TransitionAccountPreflightRejectionCode.RESOLVER_EVIDENCE_DUPLICATE,
                "one execution-subject member has multiple resolver evidence records",
                carrier_path="resolver_evidence.resolver_bindings",
            )
        resolver_key_set = set(resolver_keys)
        if subject_keys - resolver_key_set:
            return _rejected(
                TransitionAccountPreflightRejectionCode.RESOLVER_EVIDENCE_SHORTFALL,
                "resolver evidence does not account for every execution-subject member",
                carrier_path="resolver_evidence.resolver_bindings",
            )
        if resolver_key_set - subject_keys:
            return _rejected(
                TransitionAccountPreflightRejectionCode.RESOLVER_EVIDENCE_SURPLUS,
                "resolver evidence contains a member outside the execution subject",
                carrier_path="resolver_evidence.resolver_bindings",
            )
        if tuple(record.member_ordinal for record in resolver_records) != tuple(
            sorted(record.member_ordinal for record in resolver_records)
        ):
            return _rejected(
                TransitionAccountPreflightRejectionCode.RESOLVER_EVIDENCE_ORDER_MISMATCH,
                "resolver evidence must be ordered by execution-subject member ordinal",
                carrier_path="resolver_evidence.resolver_bindings",
            )
        for index, record in enumerate(resolver_records):
            member = subject_by_leaf[record.member_leaf_hash]
            if record.member_ordinal != member.ordinal:
                return _rejected(
                    TransitionAccountPreflightRejectionCode.RESOLVER_EVIDENCE_MEMBER_MISMATCH,
                    "resolver evidence ordinal disagrees with its execution-subject member",
                    carrier_path=f"resolver_evidence.resolver_bindings[{index}].member_ordinal",
                    expected=str(member.ordinal),
                    actual=str(record.member_ordinal),
                )
            if record.binding_id != member.resolver_binding_id:
                return _rejected(
                    TransitionAccountPreflightRejectionCode.RESOLVER_EVIDENCE_BINDING_ID_MISMATCH,
                    "resolver evidence binding id disagrees with the execution subject",
                    carrier_path=f"resolver_evidence.resolver_bindings[{index}].binding.binding_id",
                    expected=member.resolver_binding_id,
                    actual=record.binding_id,
                )

        captured_authorized_noops = captured.authorized_noops.records
        if captured_authorized_noops:
            if allow_ordered_authorized_noops:
                if (
                    captured.subject.subject.kind is not SubjectKind.ATOMIC_GROUP
                    or len(captured.subject.members) < 2
                    or len(captured_authorized_noops) != 1
                ):
                    return _rejected(
                        TransitionAccountPreflightRejectionCode.AUTHORIZED_NOOP_LANE_NOT_ADMITTED,
                        "the ordered authorized-noop profile admits exactly one "
                        "no-op over a multi-member ATOMIC_GROUP subject",
                        carrier_path="authorized_noops",
                    )
            elif (
                len(captured.subject.members) != 1
                or len(captured_authorized_noops) != 1
            ):
                return _rejected(
                    TransitionAccountPreflightRejectionCode.AUTHORIZED_NOOP_LANE_NOT_ADMITTED,
                    "the current authorized-noop preflight admits exactly one "
                    "no-op over one singleton execution subject",
                    carrier_path="authorized_noops",
                )
        authorized_noop_keys = tuple(
            record.subject_leaf_hash for record in captured_authorized_noops
        )
        if (
            len(authorized_noop_keys) != len(set(authorized_noop_keys))
            or not set(authorized_noop_keys).issubset(subject_keys)
        ):
            return _rejected(
                TransitionAccountPreflightRejectionCode.AUTHORIZED_NOOP_LANE_NOT_ADMITTED,
                "authorized no-ops must bind unique members of the exact "
                "execution-subject population",
                carrier_path="authorized_noops",
            )
        resolver_by_leaf = {
            record.member_leaf_hash: record for record in resolver_records
        }
        for index, record in enumerate(captured_authorized_noops):
            member = subject_by_leaf[record.subject_leaf_hash]
            if record.member_ordinal != member.ordinal:
                return _rejected(
                    TransitionAccountPreflightRejectionCode.AUTHORIZED_NOOP_MEMBER_MISMATCH,
                    "authorized no-op ordinal disagrees with its execution-subject member",
                    carrier_path=f"authorized_noops[{index}].member_ordinal",
                    expected=str(member.ordinal),
                    actual=str(record.member_ordinal),
                )
            resolver_record = resolver_by_leaf[record.subject_leaf_hash]
            if record.resolver_binding_id != resolver_record.binding_id:
                return _rejected(
                    TransitionAccountPreflightRejectionCode.AUTHORIZED_NOOP_RESOLVER_MISMATCH,
                    "authorized no-op resolver binding differs from the "
                    "independently reconstructed member binding",
                    carrier_path=f"authorized_noops[{index}].resolver_binding_id",
                    expected=resolver_record.binding_id,
                    actual=record.resolver_binding_id,
                )

        captured_occupancy_proofs = captured.occupancy_proofs
        occupancy_keys = tuple(
            proof.subject_leaf_hash for proof in captured_occupancy_proofs
        )
        if len(occupancy_keys) != len(set(occupancy_keys)):
            return _rejected(
                TransitionAccountPreflightRejectionCode.OCCUPANCY_PROOF_POPULATION_MISMATCH,
                "one execution-subject member has multiple occupancy proofs",
                carrier_path="occupancy_proofs",
            )
        expected_occupancy_keys = subject_keys - set(authorized_noop_keys)
        if set(occupancy_keys) != expected_occupancy_keys:
            return _rejected(
                TransitionAccountPreflightRejectionCode.OCCUPANCY_PROOF_POPULATION_MISMATCH,
                "occupancy proofs and authorized no-ops do not form the exact "
                "disjoint execution-subject denominator",
                carrier_path="occupancy_proofs",
            )
        for index, proof in enumerate(captured_occupancy_proofs):
            member = subject_by_leaf[proof.subject_leaf_hash]
            if proof.member_ordinal != member.ordinal:
                return _rejected(
                    TransitionAccountPreflightRejectionCode.OCCUPANCY_PROOF_MEMBER_MISMATCH,
                    "occupancy proof ordinal disagrees with its execution-subject member",
                    carrier_path=f"occupancy_proofs[{index}].member_ordinal",
                    expected=str(member.ordinal),
                    actual=str(proof.member_ordinal),
                )
            resolver_target = resolver_by_leaf[
                proof.subject_leaf_hash
            ].target_path
            if resolver_target is None:
                return _rejected(
                    TransitionAccountPreflightRejectionCode.OCCUPANCY_PROOF_SLOT_MISMATCH,
                    "occupancy proof member has no exact resolved target path",
                    carrier_path=f"occupancy_proofs[{index}].slot_identity",
                )
            expected_slot = occupancy_slot_identity_for_resolver_path(
                resolver_target
            )
            if proof.slot_identity != expected_slot:
                return _rejected(
                    TransitionAccountPreflightRejectionCode.OCCUPANCY_PROOF_SLOT_MISMATCH,
                    "occupancy proof slot differs from the matching resolver target",
                    carrier_path=f"occupancy_proofs[{index}].slot_identity",
                )
        expected_occupancy_ordinals = tuple(
            member.ordinal
            for member in captured.subject.members
            if member.live_leaf in expected_occupancy_keys
        )
        if tuple(
            proof.member_ordinal for proof in captured_occupancy_proofs
        ) != expected_occupancy_ordinals:
            return _rejected(
                TransitionAccountPreflightRejectionCode.OCCUPANCY_PROOF_POPULATION_MISMATCH,
                "occupancy proofs must follow the non-noop execution-subject member order",
                carrier_path="occupancy_proofs",
            )

        boundary_frames = captured.mutation_boundary_evidence.frames
        boundary_keys = tuple(frame.subject_leaf_hash for frame in boundary_frames)
        if len(boundary_keys) != len(set(boundary_keys)):
            return _rejected(
                TransitionAccountPreflightRejectionCode.MUTATION_BOUNDARY_EVIDENCE_POPULATION_MISMATCH,
                "one execution-subject member has multiple mutation-boundary frames",
                carrier_path="mutation_boundary_evidence.frames",
            )
        if set(boundary_keys) != subject_keys:
            return _rejected(
                TransitionAccountPreflightRejectionCode.MUTATION_BOUNDARY_EVIDENCE_POPULATION_MISMATCH,
                "mutation-boundary evidence does not equal the execution-subject denominator",
                carrier_path="mutation_boundary_evidence.frames",
            )
        if tuple(
            frame.apply_sequence_ordinal for frame in boundary_frames
        ) != tuple(range(len(boundary_frames))):
            return _rejected(
                TransitionAccountPreflightRejectionCode.MUTATION_BOUNDARY_EVIDENCE_ORDER_MISMATCH,
                "mutation-boundary frames must follow one complete contiguous "
                "apply schedule",
                carrier_path="mutation_boundary_evidence.frames",
            )
        expected_boundary_proofs: list[MutationBoundaryProofAccountRecord] = []
        for index, frame in enumerate(boundary_frames):
            member = subject_by_leaf[frame.subject_leaf_hash]
            if frame.member_ordinal != member.ordinal:
                return _rejected(
                    TransitionAccountPreflightRejectionCode.MUTATION_BOUNDARY_EVIDENCE_MEMBER_MISMATCH,
                    "mutation-boundary frame ordinal disagrees with its subject member",
                    carrier_path=f"mutation_boundary_evidence.frames[{index}].member_ordinal",
                    expected=str(member.ordinal),
                    actual=str(frame.member_ordinal),
                )
            if (
                frame.operation_id != member.operation_id
                or frame.subject_operation_commitment
                != member.operation_commitment
            ):
                return _rejected(
                    TransitionAccountPreflightRejectionCode.MUTATION_BOUNDARY_EVIDENCE_OPERATION_MISMATCH,
                    "mutation-boundary operation disagrees with its subject member",
                    carrier_path=f"mutation_boundary_evidence.frames[{index}].operation",
                )
            if (
                frame.operation_projection_hash
                != member.mutation_boundary_operation_projection_hash
            ):
                return _rejected(
                    TransitionAccountPreflightRejectionCode.MUTATION_BOUNDARY_EVIDENCE_OPERATION_MISMATCH,
                    "mutation-boundary operation projection differs from the "
                    "subject-committed projection",
                    carrier_path=(
                        f"mutation_boundary_evidence.frames[{index}]"
                        ".operation_projection_hash"
                    ),
                    expected=member.mutation_boundary_operation_projection_hash,
                    actual=frame.operation_projection_hash,
                )
            if (
                frame.strip_root_prefix
                != member.mutation_boundary_strip_root_prefix
            ):
                return _rejected(
                    TransitionAccountPreflightRejectionCode.MUTATION_BOUNDARY_EVIDENCE_RECIPE_MISMATCH,
                    "mutation-boundary root-prefix recipe differs from the "
                    "subject-committed recipe",
                    carrier_path=(
                        f"mutation_boundary_evidence.frames[{index}]"
                        ".strip_root_prefix"
                    ),
                )
            if (
                member.expected_migration_paths
                or member.expected_recovery_paths
                or member.expected_editorial_projection_paths
            ):
                return _rejected(
                    TransitionAccountPreflightRejectionCode.MUTATION_BOUNDARY_DECLARED_PATHS_UNTYPED,
                    "declared non-target mutation paths remain diagnostic strings "
                    "rather than typed tree paths",
                    carrier_path=(
                        f"execution_subject.members[{member.ordinal}]"
                        ".candidate_claim"
                    ),
                )
            try:
                proof = build_per_op_transition_boundary_proof(
                    before=frame.before_state,
                    after=frame.after_state,
                    before_state_root=frame.before_state_root,
                    after_state_root=frame.after_state_root,
                    operation=frame.operation,
                    operation_id=frame.operation_id,
                    operation_projection_hash=frame.operation_projection_hash,
                    jurisdiction=member.jurisdiction,
                    strip_root_prefix=frame.strip_root_prefix,
                )
                expected_boundary_proofs.append(
                    MutationBoundaryProofAccountRecord(
                        member_ordinal=frame.member_ordinal,
                        apply_sequence_ordinal=frame.apply_sequence_ordinal,
                        subject_leaf_hash=frame.subject_leaf_hash,
                        proof=proof,
                    )
                )
            except (AttributeError, RecursionError, TypeError, ValueError) as exc:
                return _rejected(
                    TransitionAccountPreflightRejectionCode.MUTATION_BOUNDARY_PROOF_LANE_SHAPE_INVALID,
                    "typed transition mutation-boundary proof projection failed",
                    carrier_path=f"mutation_boundary_evidence.frames[{index}]",
                    actual=type(exc).__name__,
                )
            if proof.unexplained_changed_paths:
                return _rejected(
                    TransitionAccountPreflightRejectionCode.MUTATION_BOUNDARY_VIOLATION,
                    "independent before/after diff escaped the operation mutation boundary",
                    carrier_path=f"mutation_boundary_evidence.frames[{index}]",
                    expected="within_boundary",
                    actual=_bounded_diagnostic(
                        ", ".join(
                            tree_path_to_diagnostic_string(path)
                            for path in proof.unexplained_changed_paths
                        )
                    ),
                )
            if (
                index > 0
                and boundary_frames[index - 1].after_state_root
                != frame.before_state_root
            ):
                return _rejected(
                    TransitionAccountPreflightRejectionCode.MUTATION_BOUNDARY_EVIDENCE_FRAME_CHAIN_MISMATCH,
                    "mutation-boundary frames do not form one continuous state chain",
                    carrier_path=f"mutation_boundary_evidence.frames[{index}].before_state",
                    expected=boundary_frames[index - 1].after_state_root,
                    actual=frame.before_state_root,
                )
        supplied_boundary_proofs = tuple(
            item.record for item in captured.mutation_boundary_proofs
        )
        if supplied_boundary_proofs != tuple(expected_boundary_proofs):
            return _rejected(
                TransitionAccountPreflightRejectionCode.MUTATION_BOUNDARY_PROOF_LANE_MISMATCH,
                "mutation-boundary proof lane is not the exact apply-ordered "
                "projection of independently verified frames",
                carrier_path="mutation_boundary_proofs",
            )
        boundary_proof_by_leaf = {
            record.subject_leaf_hash: record
            for record in supplied_boundary_proofs
        }
        for index, record in enumerate(captured_authorized_noops):
            proof_record = boundary_proof_by_leaf[record.subject_leaf_hash]
            proof = proof_record.proof
            if record.mutation_boundary_proof_id != proof.proof_id:
                return _rejected(
                    TransitionAccountPreflightRejectionCode.AUTHORIZED_NOOP_PROOF_MISMATCH,
                    "authorized no-op mutation-boundary proof id differs from "
                    "the independently reconstructed member proof",
                    carrier_path=(
                        f"authorized_noops[{index}].mutation_boundary_proof_id"
                    ),
                    expected=proof.proof_id,
                    actual=record.mutation_boundary_proof_id,
                )
            if (
                proof.boundary_proof_status != "proved"
                or proof.changed_paths
                or proof.covered_changed_paths
                or proof.unexplained_changed_paths
            ):
                return _rejected(
                    TransitionAccountPreflightRejectionCode.AUTHORIZED_NOOP_PROOF_MISMATCH,
                    "authorized no-op requires an independently reconstructed "
                    "proved zero-diff mutation-boundary proof",
                    carrier_path=f"authorized_noops[{index}]",
                )
        if boundary_frames:
            boundary_before_root = boundary_frames[0].before_state_root
            boundary_after_root = boundary_frames[-1].after_state_root
        else:
            boundary_before_root = captured.before_state.snapshot_root
            boundary_after_root = captured.before_state.snapshot_root
        if (
            boundary_before_root != captured.before_state.snapshot_root
            or boundary_after_root != captured.after_state.snapshot_root
        ):
            return _rejected(
                TransitionAccountPreflightRejectionCode.MUTATION_BOUNDARY_EVIDENCE_FRAME_CHAIN_MISMATCH,
                "mutation-boundary frame chain does not match transition endpoints",
                carrier_path="mutation_boundary_evidence.frames",
            )

        boundary_by_key = {
            frame.subject_leaf_hash: frame for frame in boundary_frames
        }
        landed_frames = captured.landed_evidence.frames
        expected_receipt_lane = tuple(
            _WriteReceiptLaneCapture(
                member_ordinal=frame.member_ordinal,
                receipt_ordinal=frame.receipt_ordinal,
                subject_leaf_hash=frame.subject_leaf_hash,
                operation_id=frame.operation_id,
                receipt_leaf_hash=frame.receipt_leaf_hash,
                record=frame.receipt,
            )
            for frame in landed_frames
        )
        expected_audit_lane = tuple(
            _WriteAuditLaneCapture(
                member_ordinal=frame.member_ordinal,
                receipt_ordinal=frame.receipt_ordinal,
                subject_leaf_hash=frame.subject_leaf_hash,
                operation_id=frame.operation_id,
                audit_leaf_hash=frame.audit_leaf_hash,
                record=frame.audit,
            )
            for frame in landed_frames
        )
        if (
            captured.write_receipts != expected_receipt_lane
            or captured.write_audits != expected_audit_lane
        ):
            return _rejected(
                TransitionAccountPreflightRejectionCode.WRITE_ACCOUNT_LANES_MISMATCH,
                "standalone write-receipt and audit lanes do not exactly equal "
                "the validated landed-evidence frames",
                carrier_path="write_receipts/write_audits",
            )
        receipt_ordinals = tuple(frame.receipt_ordinal for frame in landed_frames)
        if receipt_ordinals != tuple(range(len(landed_frames))):
            return _rejected(
                TransitionAccountPreflightRejectionCode.LANDED_EVIDENCE_RECEIPT_ORDER_INVALID,
                "landed receipt ordinals must be unique contiguous apply order",
                carrier_path="landed_evidence.frames",
            )
        for index, frame in enumerate(landed_frames):
            member = subject_by_leaf.get(frame.subject_leaf_hash)
            if member is None or member.ordinal != frame.member_ordinal:
                return _rejected(
                    TransitionAccountPreflightRejectionCode.LANDED_EVIDENCE_MEMBER_MISMATCH,
                    "landed write frame does not bind one exact execution-subject member",
                    carrier_path=f"landed_evidence.frames[{index}]",
                )
            if member.operation_id != frame.operation_id:
                return _rejected(
                    TransitionAccountPreflightRejectionCode.LANDED_EVIDENCE_OPERATION_MISMATCH,
                    "landed write operation id disagrees with its execution-subject member",
                    carrier_path=f"landed_evidence.frames[{index}].receipt.receipt.op_id",
                    expected=member.operation_id,
                    actual=frame.operation_id,
                )
            boundary_frame = boundary_by_key.get(frame.subject_leaf_hash)
            if boundary_frame is None:
                return _rejected(
                    TransitionAccountPreflightRejectionCode.LANDED_BOUNDARY_FRAME_MISMATCH,
                    "landed write has no exact subject-bound mutation-boundary frame",
                    carrier_path=f"landed_evidence.frames[{index}]",
                )
            recomputed_audit = build_observed_write_audit(
                frame.before_state,
                frame.after_state,
                frame.receipt.receipt,
                strip_root_prefix=boundary_frame.strip_root_prefix,
            )
            if frame.audit.audit != recomputed_audit:
                return _rejected(
                    TransitionAccountPreflightRejectionCode.LANDED_EVIDENCE_AUDIT_RECOMPUTATION_MISMATCH,
                    "landed audit disagrees with the subject-bound independent "
                    "before/after reconstruction",
                    carrier_path=f"landed_evidence.frames[{index}].audit",
                )
            if recomputed_audit.audit_status == "violation":
                return _rejected(
                    TransitionAccountPreflightRejectionCode.LANDED_EVIDENCE_AUDIT_VIOLATION,
                    "independently reconstructed landed audit reports a write violation",
                    carrier_path=f"landed_evidence.frames[{index}].audit",
                )
            if (
                index > 0
                and landed_frames[index - 1].after_state_root
                != frame.before_state_root
            ):
                return _rejected(
                    TransitionAccountPreflightRejectionCode.LANDED_EVIDENCE_FRAME_CHAIN_MISMATCH,
                    "landed validation frames do not form one continuous state chain",
                    carrier_path=f"landed_evidence.frames[{index}].before_state",
                    expected=landed_frames[index - 1].after_state_root,
                    actual=frame.before_state_root,
                )
        landed_run_keys: list[str] = []
        landed_seen_keys: set[str] = set()
        for frame in landed_frames:
            if not landed_run_keys or landed_run_keys[-1] != frame.subject_leaf_hash:
                if frame.subject_leaf_hash in landed_seen_keys:
                    return _rejected(
                        TransitionAccountPreflightRejectionCode.LANDED_BOUNDARY_FRAME_MISMATCH,
                        "one member's landed receipts occur in multiple "
                        "non-contiguous apply-order runs",
                        carrier_path="landed_evidence.frames",
                    )
                landed_run_keys.append(frame.subject_leaf_hash)
                landed_seen_keys.add(frame.subject_leaf_hash)
        expected_landed_run_keys = tuple(
            key for key in boundary_keys if key in landed_seen_keys
        )
        if tuple(landed_run_keys) != expected_landed_run_keys:
            return _rejected(
                TransitionAccountPreflightRejectionCode.LANDED_BOUNDARY_FRAME_MISMATCH,
                "landed member runs do not follow mutation-boundary member order",
                carrier_path="landed_evidence.frames",
            )
        if landed_frames:
            landed_before_root = landed_frames[0].before_state_root
            landed_after_root = landed_frames[-1].after_state_root
        else:
            landed_before_root = captured.before_state.snapshot_root
            landed_after_root = captured.before_state.snapshot_root
        if landed_before_root != captured.before_state.snapshot_root:
            return _rejected(
                TransitionAccountPreflightRejectionCode.LANDED_EVIDENCE_ENDPOINT_MISMATCH,
                "first landed frame does not begin at the transition before state",
                carrier_path="landed_evidence.frames[0].before_state",
                expected=captured.before_state.snapshot_root,
                actual=landed_before_root,
            )
        if landed_after_root != captured.after_state.snapshot_root:
            return _rejected(
                TransitionAccountPreflightRejectionCode.LANDED_EVIDENCE_ENDPOINT_MISMATCH,
                "landed frame chain does not end at the transition after state",
                carrier_path="landed_evidence.frames",
                expected=captured.after_state.snapshot_root,
                actual=landed_after_root,
            )
        landed_by_member: dict[str, list[_LandedWriteFrameCapture]] = {}
        for frame in landed_frames:
            landed_by_member.setdefault(frame.subject_leaf_hash, []).append(frame)
        for index, boundary_frame in enumerate(boundary_frames):
            member_landed = landed_by_member[
                boundary_frame.subject_leaf_hash
            ] if boundary_frame.subject_leaf_hash in landed_by_member else []
            if member_landed:
                landed_member_before = member_landed[0].before_state_root
                landed_member_after = member_landed[-1].after_state_root
            else:
                # This proves only no NET state-root change for the member.  A
                # later mutation-event account must rule out transient writes.
                landed_member_before = boundary_frame.before_state_root
                landed_member_after = boundary_frame.before_state_root
            if (
                landed_member_before != boundary_frame.before_state_root
                or landed_member_after != boundary_frame.after_state_root
            ):
                return _rejected(
                    TransitionAccountPreflightRejectionCode.LANDED_BOUNDARY_FRAME_MISMATCH,
                    "landed receipts do not span the exact mutation-boundary "
                    "frame for one execution-subject member",
                    carrier_path=f"mutation_boundary_evidence.frames[{index}]",
                )
        authorized_noop_key_set = set(authorized_noop_keys)
        for index, accepted in enumerate(captured_accepted_items):
            has_landed_write = accepted.subject_leaf_hash in landed_by_member
            has_authorized_noop = (
                accepted.subject_leaf_hash in authorized_noop_key_set
            )
            if has_landed_write == has_authorized_noop:
                return _rejected(
                    TransitionAccountPreflightRejectionCode.ACCEPTED_MEMBER_OUTCOME_UNOWNED,
                    "accepted member must own exactly one independently audited "
                    "landed-write run or authorized no-op disposition",
                    carrier_path=f"accepted_items[{index}]",
                )
        if population.rejected:
            return _rejected(
                TransitionAccountPreflightRejectionCode.OCCURRENCE_REJECTED_PRESENT,
                "the fully accounted occurrence population contains rejected members",
                carrier_path="occurrence_population.dispositions.rejected_items",
            )
        if population.pending:
            return _rejected(
                TransitionAccountPreflightRejectionCode.OCCURRENCE_PENDING_PRESENT,
                "the fully accounted occurrence population contains temporally pending members",
                carrier_path="occurrence_population.dispositions.pending_items",
            )
        return CoreTransitionAccountChecksPassed(
            validation_profile_id=TRANSITION_ACCOUNT_PREFLIGHT_PROFILE_ID,
            execution_subject_root=captured.subject.subject_root,
            transition_context_root=captured.context.context_root,
            before_state_root=captured.before_state.snapshot_root,
            after_state_root=captured.after_state.snapshot_root,
            _captured_content=_content_from_capture(captured),
        )

    try:
        return boundary.capture(validate_coupled_inputs)
    except StableCaptureGenerationChanged:
        return _rejected(
            TransitionAccountPreflightRejectionCode.MIXED_ERA_INPUT,
            "the shared capture generation changed during transition input capture",
            carrier_path="transition_inputs",
        )


def validate_transition_account_rc0(
    *,
    execution_subject: ExecutionSubjectDescriptor,
    transition_context: TransitionContextDescriptorV2,
    before_state: ImmutableIRStateSnapshot,
    after_state: ImmutableIRStateSnapshot,
    selection: TransitionSelectionCoordinates,
    occurrence_population: AccountLocalSubjectPopulation,
    resolver_evidence: AccountLocalResolverEvidence,
    landed_evidence: AccountLocalLandedEvidence,
    write_receipts: tuple[WriteReceiptAccountRecord, ...],
    write_audits: tuple[ObservedWriteAuditAccountRecord, ...],
    mutation_boundary_evidence: AccountLocalMutationBoundaryEvidence,
    mutation_boundary_proofs: tuple[MutationBoundaryProofAccountRecord, ...],
    findings: tuple[Finding, ...],
    migrations: tuple[MigrationAccountRecord, ...],
    authorized_noops: tuple[AuthorizedNoOpDisposition, ...],
    occupancy_proofs: tuple[OccupancyProofRecord, ...],
    accepted_items: tuple[AcceptedAccountItem, ...],
    coverage: CoverageCertificate,
    validation_profile_id: str = TRANSITION_ACCOUNT_VALIDATION_PROFILE_RC0,
) -> TransitionAccountValidationResultRC0:
    """Return the total private RC0 status over the maintained real preflight.

    The caller selects exactly one sealed profile.  The default preserves the
    singleton all-write profile; ordered multi-member all-write validation must
    pin its distinct profile explicitly.  No profile fallback or trial occurs.
    All supported semantics are decided by the maintained preflight over its
    one stable captured snapshot.
    """

    profile_id = _validated_rc0_validation_profile_id(
        validation_profile_id
    )
    if not _is_supported_rc0_validation_profile(profile_id):
        return _transition_account_validation_issue_result(
            TransitionAccountValidationStatusRC0.UNSUPPORTED,
            TransitionAccountValidationIssueCodeRC0.PROFILE_UNSUPPORTED,
            "validation_profile_id",
            f"unsupported private RC0 validation profile: {profile_id}",
            validation_profile_id=profile_id,
        )
    outcome = preflight_transition_account_inputs(
        execution_subject=execution_subject,
        transition_context=transition_context,
        before_state=before_state,
        after_state=after_state,
        selection=selection,
        occurrence_population=occurrence_population,
        resolver_evidence=resolver_evidence,
        landed_evidence=landed_evidence,
        write_receipts=write_receipts,
        write_audits=write_audits,
        mutation_boundary_evidence=mutation_boundary_evidence,
        mutation_boundary_proofs=mutation_boundary_proofs,
        findings=findings,
        migrations=migrations,
        authorized_noops=authorized_noops,
        occupancy_proofs=occupancy_proofs,
        accepted_items=accepted_items,
        coverage=coverage,
        allow_ordered_authorized_noops=(
            profile_id
            == TRANSITION_ACCOUNT_VALIDATION_ORDERED_MULTI_MEMBER_ONE_AUTHORIZED_NOOP_PROFILE_RC0
        ),
    )
    if type(outcome) is CoreTransitionAccountChecksPassed:
        profile_mismatch = _rc0_profile_mismatch(
            outcome._captured_content,
            profile_id,
        )
        if profile_mismatch is not None:
            carrier_path, detail = profile_mismatch
            return _transition_account_validation_issue_result(
                TransitionAccountValidationStatusRC0.UNSUPPORTED,
                TransitionAccountValidationIssueCodeRC0.PROFILE_UNSUPPORTED,
                carrier_path,
                detail,
                validation_profile_id=profile_id,
            )
        return TransitionAccountValidationResultRC0.verified_from_core_checks(
            outcome,
            validation_profile_id=profile_id,
        )

    if type(outcome) is not TransitionAccountPreflightResult:
        raise TypeError(
            "transition-account preflight returned an unregistered outcome type"
        )
    rejection = outcome.rejection
    if rejection.code in _UNCHECKABLE_PREFLIGHT_CODES_RC0:
        status = TransitionAccountValidationStatusRC0.UNCHECKABLE
        issue_code = (
            TransitionAccountValidationIssueCodeRC0.REQUIRED_PRIMITIVE_UNAVAILABLE
        )
    elif rejection.code in _UNSUPPORTED_PREFLIGHT_CODES_RC0:
        status = TransitionAccountValidationStatusRC0.UNSUPPORTED
        issue_code = TransitionAccountValidationIssueCodeRC0.PROFILE_UNSUPPORTED
    else:
        status = TransitionAccountValidationStatusRC0.REJECTED
        issue_code = TransitionAccountValidationIssueCodeRC0.PREFLIGHT_REJECTED
    return _transition_account_validation_issue_result(
        status,
        issue_code,
        rejection.carrier_path,
        f"{rejection.code.value}: {rejection.message}",
        validation_profile_id=profile_id,
        preflight_rejection=rejection,
    )


def _transition_account_validation_issue_result(
    validation_status: TransitionAccountValidationStatusRC0,
    issue_code: TransitionAccountValidationIssueCodeRC0,
    carrier_path: str,
    detail: str,
    *,
    validation_profile_id: str = TRANSITION_ACCOUNT_VALIDATION_PROFILE_RC0,
    preflight_rejection: TransitionAccountPreflightRejection | None = None,
) -> TransitionAccountValidationResultRC0:
    return TransitionAccountValidationResultRC0(
        validation_status=validation_status,
        validation_profile_id=validation_profile_id,
        account=None,
        _core_checks=None,
        issues=(
            TransitionAccountValidationIssueRC0(
                code=issue_code,
                carrier_path=nfc(carrier_path.strip())[:_MAX_DIAGNOSTIC_LENGTH],
                detail=nfc(detail.strip())[:_MAX_DIAGNOSTIC_LENGTH],
                preflight_rejection=preflight_rejection,
            ),
        ),
    )


__all__ = [
    "AccountLocalLandedEvidence",
    "AccountLocalMutationBoundaryEvidence",
    "AccountLocalResolverEvidence",
    "AccountLocalSubjectPopulation",
    "LandedWriteValidationFrame",
    "MutationBoundaryValidationFrame",
    "CoreTransitionAccountChecksPassed",
    "CoreTransitionAccountPreflightOutcome",
    "TRANSITION_ACCOUNT_PREFLIGHT_PROFILE_ID",
    "TRANSITION_ACCOUNT_VALIDATION_PROFILE_RC0",
    "TRANSITION_ACCOUNT_VALIDATION_ORDERED_MULTI_MEMBER_ALL_WRITE_PROFILE_RC0",
    "TRANSITION_ACCOUNT_VALIDATION_ORDERED_MULTI_MEMBER_ONE_AUTHORIZED_NOOP_PROFILE_RC0",
    "TransitionSelectionCoordinates",
    "TransitionAccountPreflightRejectionCode",
    "TransitionAccountPreflightRejection",
    "TransitionAccountPreflightResult",
    "occupancy_slot_identity_for_resolver_path",
    "transition_occurrence_pending_detail_hash",
    "preflight_transition_account_inputs",
]
