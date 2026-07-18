"""Rejection-only preflight for the v2 transition-account input seam.

This module deliberately cannot emit an account, an account root, a success
status, or replay authority.  It closes the checkpoint/context/state selection
join first; later account-local checks extend the same fail-closed result.
"""

from __future__ import annotations

from datetime import date
from dataclasses import dataclass, field
from enum import StrEnum
from typing import ClassVar

from lawvm.core.provenance_graph import ArtifactRef
from lawvm.substrate.canonical_json import nfc
from lawvm.substrate.roots import leaf_hash

from .commitments import (
    PinnedStateCheckpointV2,
    StableCaptureBoundary,
    StableCaptureGenerationChanged,
    TransitionContextDescriptorV2,
)
from .candidate import CandidateClaim
from .execution_subject import (
    ExecutionSubjectDescriptor,
    ExecutionSubjectMember,
    SubjectKind,
)
from .hashing import (
    JsonValue,
    _DOMAIN_TRANSITION_SELECTION_COORDINATES,
    is_content_hash,
)
from .state_snapshot import (
    IRStateSnapshotError,
    ImmutableIRStateSnapshot,
    SCHEMA_IR_STATE_SNAPSHOT,
)
from .types import EffectiveTimeScope, PayloadMaterialityKind

_DOMAIN_TRANSITION_ACCOUNT_PREFLIGHT_REJECTION = (
    "promotion_transition_account_preflight_rejection.v1"
)
_TRANSITION_SELECTION_RECIPE = "promotion_transition_selection_coordinates.v1"
_MAX_DIAGNOSTIC_LENGTH = 400


def _bounded_diagnostic(value: object) -> str:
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


def _canonical_required(value: object, field_name: str) -> str:
    if type(value) is not str:
        raise TypeError(f"{field_name} must be exactly str")
    if not value or value != value.strip() or value != nfc(value):
        raise ValueError(f"{field_name} must be non-empty canonical NFC text")
    return value


def _owned_ref(value: object, field_name: str, artifact_type: str) -> ArtifactRef:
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


def _ref_body(value: ArtifactRef) -> dict[str, JsonValue]:
    return {
        "artifact_type": value.artifact_type,
        "artifact_id": value.artifact_id,
        "content_hash": value.content_hash,
    }


@dataclass(frozen=True, slots=True)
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
    MIXED_ERA_INPUT = "mixed_era_input"
    ACCOUNT_VALUE_EMISSION_DISABLED = "account_value_emission_disabled"


@dataclass(frozen=True, slots=True)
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


@dataclass(frozen=True, slots=True)
class TransitionAccountPreflightResult:
    """A rejection-only result.  There is intentionally no success arm."""

    rejection: TransitionAccountPreflightRejection
    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.rejection) is not TransitionAccountPreflightRejection:
            raise TypeError("rejection must be exactly TransitionAccountPreflightRejection")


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


@dataclass(frozen=True, slots=True)
class _MemberCapture:
    ordinal: int
    live_leaf: str
    branch_id: str


@dataclass(frozen=True, slots=True)
class _SubjectCapture:
    subject_root: str
    member_root: str
    members: tuple[_MemberCapture, ...]


@dataclass(frozen=True, slots=True)
class _SnapshotCapture:
    snapshot_root: str
    node_count: int


@dataclass(frozen=True, slots=True)
class _ContextCapture:
    context_root: str
    checkpoint_id: str
    state_snapshot_schema: str
    before_state_snapshot_root: str
    node_count: int
    work_id: str
    branch_id: str
    as_of: str
    account_version_ref: ArtifactRef
    scope_query_ref: ArtifactRef


@dataclass(frozen=True, slots=True)
class _CoupledCapture:
    subject: _SubjectCapture
    context: _ContextCapture
    before_state: _SnapshotCapture
    after_state: _SnapshotCapture
    selection: TransitionSelectionCoordinates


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


def _exact_string_tuple(value: object, field_name: str) -> tuple[str, ...]:
    if type(value) is not tuple:
        raise TypeError(f"{field_name} must be exactly tuple")
    return tuple(
        _canonical_required(item, f"{field_name}[{index}]")
        for index, item in enumerate(value)
    )


def _owned_claim(claim: CandidateClaim, field_name: str) -> CandidateClaim:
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
    owned_scope = EffectiveTimeScope(
        valid_from=_canonical_required(scope.valid_from, f"{field_name}.valid_from"),
        valid_to=(
            _canonical_required(scope.valid_to, f"{field_name}.valid_to")
            if scope.valid_to
            else ""
        ),
        recorded_at=(
            _canonical_required(scope.recorded_at, f"{field_name}.recorded_at")
            if scope.recorded_at
            else ""
        ),
    )
    if type(claim.payload_materiality_kind) is not PayloadMaterialityKind:
        raise TypeError(
            f"{field_name}.payload_materiality_kind must be exact PayloadMaterialityKind"
        )
    owned = CandidateClaim(
        source_witness_set_id=_canonical_required(
            claim.source_witness_set_id, f"{field_name}.source_witness_set_id"
        ),
        candidate_set_hash=_canonical_required(
            claim.candidate_set_hash, f"{field_name}.candidate_set_hash"
        ),
        candidate_id=_canonical_required(claim.candidate_id, f"{field_name}.candidate_id"),
        action_family=_canonical_required(
            claim.action_family, f"{field_name}.action_family"
        ),
        target_address=tuple(target_address),
        target_region=_exact_string_tuple(claim.target_region, f"{field_name}.target_region"),
        payload_materiality_kind=claim.payload_materiality_kind,
        payload_materiality_commitment=_canonical_required(
            claim.payload_materiality_commitment,
            f"{field_name}.payload_materiality_commitment",
        ),
        effective_time_scope=owned_scope,
        extent_commitment=_canonical_required(
            claim.extent_commitment, f"{field_name}.extent_commitment"
        ),
        branch_id=_canonical_required(claim.branch_id, f"{field_name}.branch_id"),
        authority_regime=_canonical_required(
            claim.authority_regime, f"{field_name}.authority_regime"
        ),
        jurisdiction=_canonical_required(claim.jurisdiction, f"{field_name}.jurisdiction"),
        parser_lineage_id=_canonical_required(
            claim.parser_lineage_id, f"{field_name}.parser_lineage_id"
        ),
        elaborator_lineage_id=_canonical_required(
            claim.elaborator_lineage_id, f"{field_name}.elaborator_lineage_id"
        ),
        lowerer_lineage_id=_canonical_required(
            claim.lowerer_lineage_id, f"{field_name}.lowerer_lineage_id"
        ),
        expected_migration_paths=_exact_string_tuple(
            claim.expected_migration_paths, f"{field_name}.expected_migration_paths"
        ),
        expected_recovery_paths=_exact_string_tuple(
            claim.expected_recovery_paths, f"{field_name}.expected_recovery_paths"
        ),
        expected_editorial_projection_paths=_exact_string_tuple(
            claim.expected_editorial_projection_paths,
            f"{field_name}.expected_editorial_projection_paths",
        ),
        residual_ids=_exact_string_tuple(claim.residual_ids, f"{field_name}.residual_ids"),
        forbidden_shortcuts=_exact_string_tuple(
            claim.forbidden_shortcuts, f"{field_name}.forbidden_shortcuts"
        ),
    )
    cached_pairs = (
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
    return _SnapshotCapture(snapshot_root=owned.snapshot_root, node_count=owned.node_count)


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
        checkpoint_id = checkpoint.recompute_id()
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
        checkpoint_id=checkpoint_id,
        state_snapshot_schema=state_snapshot_schema,
        before_state_snapshot_root=checkpoint.before_state_snapshot_root,
        node_count=checkpoint.node_count,
        work_id=work_id,
        branch_id=branch_id,
        as_of=as_of,
        account_version_ref=account_version_ref,
        scope_query_ref=scope_query_ref,
    )


def _capture_all_inputs(
    *,
    execution_subject: ExecutionSubjectDescriptor,
    transition_context: TransitionContextDescriptorV2,
    before_state: ImmutableIRStateSnapshot,
    after_state: ImmutableIRStateSnapshot,
    selection: TransitionSelectionCoordinates,
) -> _CoupledCapture:
    return _CoupledCapture(
        subject=_capture_subject(execution_subject),
        context=_capture_context(transition_context),
        before_state=_capture_snapshot(before_state, "before_state"),
        after_state=_capture_snapshot(after_state, "after_state"),
        selection=_capture_selection(selection),
    )


def preflight_transition_account_inputs(
    *,
    execution_subject: ExecutionSubjectDescriptor,
    transition_context: TransitionContextDescriptorV2,
    before_state: ImmutableIRStateSnapshot,
    after_state: ImmutableIRStateSnapshot,
    selection: TransitionSelectionCoordinates,
) -> TransitionAccountPreflightResult:
    """Preflight exact partial joins without emitting an account value.

    This proves snapshot-to-checkpoint equality, claimed-selection-to-checkpoint
    equality, and member-branch-to-checkpoint equality. It does not prove that
    the committed runner materialized that selection; the dry-run verifier owns
    that question. A clean result is still the typed
    ``ACCOUNT_VALUE_EMISSION_DISABLED`` rejection. The remaining account-local
    categories are added behind this terminal guard.
    """

    exact_types = (
        (execution_subject, ExecutionSubjectDescriptor, "execution_subject"),
        (transition_context, TransitionContextDescriptorV2, "transition_context"),
        (before_state, ImmutableIRStateSnapshot, "before_state"),
        (after_state, ImmutableIRStateSnapshot, "after_state"),
        (selection, TransitionSelectionCoordinates, "selection"),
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

    assert type(execution_subject) is ExecutionSubjectDescriptor
    assert type(transition_context) is TransitionContextDescriptorV2
    assert type(before_state) is ImmutableIRStateSnapshot
    assert type(after_state) is ImmutableIRStateSnapshot
    assert type(selection) is TransitionSelectionCoordinates

    boundary = transition_context._capture_boundary
    if type(boundary) is not StableCaptureBoundary:
        return _rejected(
            TransitionAccountPreflightRejectionCode.INPUT_SHAPE_INVALID,
            "transition context has no exact stable capture boundary",
            carrier_path="transition_context.capture_boundary",
        )

    def validate_coupled_inputs() -> TransitionAccountPreflightResult:
        try:
            first = _capture_all_inputs(
                execution_subject=execution_subject,
                transition_context=transition_context,
                before_state=before_state,
                after_state=after_state,
                selection=selection,
            )
            captured = _capture_all_inputs(
                execution_subject=execution_subject,
                transition_context=transition_context,
                before_state=before_state,
                after_state=after_state,
                selection=selection,
            )
        except _CaptureRejected as rejection:
            return rejection.to_result()
        if first != captured:
            return _rejected(
                TransitionAccountPreflightRejectionCode.MIXED_ERA_INPUT,
                "transition inputs changed between the two complete capture passes",
                carrier_path="transition_inputs",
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
        return _rejected(
            TransitionAccountPreflightRejectionCode.ACCOUNT_VALUE_EMISSION_DISABLED,
            "account value emission remains disabled until every account-local invariant converges",
        )

    try:
        return boundary.capture(validate_coupled_inputs)
    except StableCaptureGenerationChanged:
        return _rejected(
            TransitionAccountPreflightRejectionCode.MIXED_ERA_INPUT,
            "the shared capture generation changed during transition input capture",
            carrier_path="transition_inputs",
        )


__all__ = [
    "TransitionSelectionCoordinates",
    "TransitionAccountPreflightRejectionCode",
    "TransitionAccountPreflightRejection",
    "TransitionAccountPreflightResult",
    "preflight_transition_account_inputs",
]
