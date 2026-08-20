"""Evidence-only A3-to-A5 subject enrichment for ordinary FI apply.

The ordinary candidate dossier deliberately owns an *unbound* execution
subject.  The apply resolver owns a different binding and therefore produces a
different ``ExecutionSubjectMember`` leaf/root.  This module is the explicit
phase-local crosswalk between those two typed objects; it never rewrites the
A3 dossier identity and never grants replay or mutation authority.
"""

from dataclasses import dataclass, field
from enum import StrEnum
from typing import ClassVar, TypeAlias

from lawvm.substrate.canonical_json import JsonValue
from lawvm.core.ir import LegalAddress, LegalOperation
from lawvm.core.operation_calculus import (
    project_operation_identity,
)
from lawvm.core.promotion_chain_carriers.execution_subject import (
    ExecutionSubjectDescriptor,
    ExecutionSubjectMember,
    SubjectKind,
)
from lawvm.core.promotion_chain_carriers.hashing import (
    JsonValue,
    canonical_json_bytes,
    canonical_json_hash,
    content_address,
)
from lawvm.core.promotion_chain_carriers.state_snapshot import (
    ImmutableIRStateSnapshot,
)
from lawvm.core.promotion_chain_carriers.transition_account import (
    ResolverBindingAccountRecord,
    capture_resolver_binding_account_record,
)
from lawvm.core.resolver_binding import ResolverBinding
from lawvm.finland.apply_policy import FiSectionResolverAttempt
from lawvm.finland.execution_subject_adapter import (
    extract_closed_executable_operation,
)
from lawvm.finland.ops import AmendmentOp, ResolvedOp
from lawvm.finland.ordinary_candidate_population import (
    FI_ORDINARY_UNBOUND_RESOLVER_RULE_ID,
    FiOrdinaryCandidateDossier,
    FiOrdinaryCandidateMember,
    _ordinary_resolver_binding_id,
)
from lawvm.finland.promotion_occupancy import (
    FiResolverLegalPathEquivalenceWitness,
    _resolver_legal_path_equivalence,
)
from lawvm.substrate.canonical_json import nfc

FI_ORDINARY_A5_SUBJECT_CROSSWALK_RULE_ID = (
    "fi.ordinary_candidate.a5.subject_crosswalk.v1"
)
_CROSSWALK_DOMAIN = "fi_ordinary_a3_a5_subject_crosswalk"


class FiOrdinaryApplySubjectCrosswalkCode(StrEnum):
    """Closed fail-closed diagnostics for the A3-to-A5 crosswalk."""

    INPUT_SHAPE_INVALID = "FI_ORDINARY_A5_CROSSWALK_INPUT_SHAPE_INVALID"
    DOSSIER_INVALID = "FI_ORDINARY_A5_CROSSWALK_DOSSIER_INVALID"
    A3_MEMBER_DETACHED = "FI_ORDINARY_A5_CROSSWALK_A3_MEMBER_DETACHED"
    A3_SUBJECT_INVALID = "FI_ORDINARY_A5_CROSSWALK_A3_SUBJECT_INVALID"
    APPLY_SUBJECT_INVALID = "FI_ORDINARY_A5_CROSSWALK_APPLY_SUBJECT_INVALID"
    APPLY_SUBJECT_MISMATCH = "FI_ORDINARY_A5_CROSSWALK_APPLY_SUBJECT_MISMATCH"
    RESOLVED_OPERATION_MISMATCH = (
        "FI_ORDINARY_A5_CROSSWALK_RESOLVED_OPERATION_MISMATCH"
    )
    RESOLVER_ENVELOPE_MISMATCH = (
        "FI_ORDINARY_A5_CROSSWALK_RESOLVER_ENVELOPE_MISMATCH"
    )
    RESOLVER_ATTEMPT_INVALID = (
        "FI_ORDINARY_A5_CROSSWALK_RESOLVER_ATTEMPT_INVALID"
    )
    TARGET_EQUIVALENCE_MISMATCH = (
        "FI_ORDINARY_A5_CROSSWALK_TARGET_EQUIVALENCE_MISMATCH"
    )
    BEFORE_STATE_INVALID = "FI_ORDINARY_A5_CROSSWALK_BEFORE_STATE_INVALID"
    APPLY_OWNER_UNAVAILABLE = "FI_ORDINARY_A5_CROSSWALK_APPLY_OWNER_UNAVAILABLE"


@dataclass(frozen=True, slots=True)
class FiOrdinaryApplyResolvedOperationProjection:
    """Immutable operation facts exposed to the evidence-only crosswalk.

    The live ``ResolvedOp`` carries mutable IR/source compatibility shells and
    is owned by apply.  Passing it through an observation builder would let a
    hostile adapter mutate legal input by alias.  This carrier retains only
    the exact typed facts the crosswalk is allowed to inspect.
    """

    operation_id: str
    effect_id: str
    occurrence_id: str | None
    identity_projection_hash: str
    identity_residual_codes: tuple[str, ...]
    target_path: tuple[tuple[str, str], ...]
    target_special: str | None
    target_ordinals: tuple[tuple[int, int], ...]
    target_root: str | None
    closed_executable_operation_hash: str

    def __post_init__(self) -> None:
        if type(self.operation_id) is not str or not self.operation_id.strip():
            raise ValueError("operation_id must be canonical non-empty text")
        for name, value in (
            ("effect_id", self.effect_id),
            ("identity_projection_hash", self.identity_projection_hash),
            ("closed_executable_operation_hash", self.closed_executable_operation_hash),
        ):
            if type(value) is not str or not value.strip():
                raise ValueError(f"{name} must be canonical non-empty text")
            if not value.startswith("sha256:") and name != "effect_id":
                raise ValueError(f"{name} must be a content hash")
        if self.occurrence_id is not None and type(self.occurrence_id) is not str:
            raise TypeError("occurrence_id must be exact text or None")
        if type(self.identity_residual_codes) is not tuple or not all(
            type(code) is str and code.strip() for code in self.identity_residual_codes
        ):
            raise TypeError("identity_residual_codes must be a tuple of text")
        if type(self.target_path) is not tuple or not all(
            type(step) is tuple
            and len(step) == 2
            and all(type(part) is str for part in step)
            for step in self.target_path
        ):
            raise TypeError("target_path must be a tuple of typed address steps")
        if self.target_special is not None and type(self.target_special) is not str:
            raise TypeError("target_special must be exact text or None")
        if type(self.target_ordinals) is not tuple or not all(
            type(row) is tuple
            and len(row) == 2
            and type(row[0]) is int
            and type(row[1]) is int
            for row in self.target_ordinals
        ):
            raise TypeError("target_ordinals must be a tuple of integer pairs")
        if self.target_root is not None and type(self.target_root) is not str:
            raise TypeError("target_root must be exact text or None")
        if type(self.closed_executable_operation_hash) is not str:
            raise TypeError("closed_executable_operation_hash must be exact text")
        if not self.closed_executable_operation_hash.startswith("sha256:"):
            raise ValueError("closed_executable_operation_hash must be a content hash")

    @property
    def op_id(self) -> str:
        """Compatibility spelling for old evidence/account projections."""

        return self.operation_id

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.fi.ordinary_a5_resolved_operation_projection.v1",
            "operation_id": self.operation_id,
            "effect_id": self.effect_id,
            "occurrence_id": self.occurrence_id,
            "identity_projection_hash": self.identity_projection_hash,
            "identity_residual_codes": list(self.identity_residual_codes),
            "target_address": {
                "path": [list(step) for step in self.target_path],
                "special": self.target_special,
                "ordinals": [list(row) for row in self.target_ordinals],
                "root": self.target_root,
            },
            "closed_executable_operation_hash": self.closed_executable_operation_hash,
            "replay_authorized": False,
        }

    def detached(self) -> "FiOrdinaryApplyResolvedOperationProjection":
        """Copy scalar evidence so an observer cannot rewrite its owner."""

        return FiOrdinaryApplyResolvedOperationProjection(
            operation_id=self.operation_id,
            effect_id=self.effect_id,
            occurrence_id=self.occurrence_id,
            identity_projection_hash=self.identity_projection_hash,
            identity_residual_codes=tuple(self.identity_residual_codes),
            target_path=tuple(self.target_path),
            target_special=self.target_special,
            target_ordinals=tuple(self.target_ordinals),
            target_root=self.target_root,
            closed_executable_operation_hash=self.closed_executable_operation_hash,
        )


def project_fi_ordinary_apply_resolved_operation(
    resolved_op: ResolvedOp,
) -> FiOrdinaryApplyResolvedOperationProjection:
    """Detach exact crosswalk facts from one live apply operation."""

    if type(resolved_op) is not ResolvedOp:
        raise TypeError("resolved_op must be exactly ResolvedOp")
    if type(resolved_op.op) is not AmendmentOp:
        raise TypeError("resolved_op.op must be exactly AmendmentOp")
    operation = resolved_op.op.lo
    if type(operation) is not LegalOperation:
        raise ValueError("resolved op has no exact LegalOperation owner")
    target_address = resolved_op.resolved_target_address
    if type(target_address) is not LegalAddress:
        raise ValueError("resolved op has no exact LegalAddress target")
    identity = project_operation_identity(operation)
    closed = extract_closed_executable_operation(resolved_op)
    return FiOrdinaryApplyResolvedOperationProjection(
        operation_id=resolved_op.op_id,
        effect_id=identity.effect_id,
        occurrence_id=identity.occurrence_id,
        identity_projection_hash=canonical_json_hash(identity.to_projection()),
        identity_residual_codes=tuple(str(residual.code) for residual in identity.residuals),
        target_path=tuple(target_address.path),
        target_special=(
            target_address.special.value
            if target_address.special is not None
            else None
        ),
        target_ordinals=tuple(target_address.ordinals),
        target_root=target_address.root,
        closed_executable_operation_hash=canonical_json_hash(closed),
    )


@dataclass(frozen=True, slots=True)
class FiOrdinaryApplyResolverAttemptProjection:
    """Scalar/hash-only resolver evidence retained by the crosswalk."""

    resolution_path: tuple[tuple[str, str], ...] | None
    resolution_reason_code: str | None
    resolution_rung_id: str | None
    resolution_global_candidate_count: int | None
    binding_projection_hash: str | None
    rejection_diagnostic: str

    def __post_init__(self) -> None:
        if self.resolution_path is not None and (
            type(self.resolution_path) is not tuple
            or not all(
                type(step) is tuple
                and len(step) == 2
                and all(type(part) is str for part in step)
                for step in self.resolution_path
            )
        ):
            raise TypeError("resolution_path must be a typed path or None")
        if self.resolution_reason_code is not None and type(
            self.resolution_reason_code
        ) is not str:
            raise TypeError("resolution_reason_code must be text or None")
        if self.resolution_rung_id is not None and type(self.resolution_rung_id) is not str:
            raise TypeError("resolution_rung_id must be exact text or None")
        if self.resolution_global_candidate_count is not None and type(
            self.resolution_global_candidate_count
        ) is not int:
            raise TypeError("resolution_global_candidate_count must be exact int or None")
        if self.binding_projection_hash is not None and (
            type(self.binding_projection_hash) is not str
            or not self.binding_projection_hash.startswith("sha256:")
        ):
            raise TypeError("binding_projection_hash must be a content hash or None")
        if type(self.rejection_diagnostic) is not str:
            raise TypeError("rejection_diagnostic must be exact text")

    @classmethod
    def from_attempt(
        cls, attempt: FiSectionResolverAttempt
    ) -> "FiOrdinaryApplyResolverAttemptProjection":
        if type(attempt) is not FiSectionResolverAttempt:
            raise TypeError("attempt must be exactly FiSectionResolverAttempt")
        resolution = attempt.resolution
        return cls(
            resolution_path=(
                tuple(resolution.path) if resolution.path is not None else None
            ),
            resolution_reason_code=(
                resolution.reason_code.value
                if resolution.reason_code is not None
                else None
            ),
            resolution_rung_id=resolution.rung_id,
            resolution_global_candidate_count=resolution.global_candidate_count,
            binding_projection_hash=(
                canonical_json_hash(_binding_projection(attempt.binding))
                if attempt.binding is not None
                else None
            ),
            rejection_diagnostic=attempt.rejection_diagnostic,
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "resolution_path": (
                [list(step) for step in self.resolution_path]
                if self.resolution_path is not None
                else None
            ),
            "resolution_reason_code": self.resolution_reason_code,
            "resolution_rung_id": self.resolution_rung_id,
            "resolution_global_candidate_count": self.resolution_global_candidate_count,
            "binding_projection_hash": self.binding_projection_hash,
            "rejection_diagnostic": self.rejection_diagnostic,
        }


def _bounded_detail(error: Exception) -> str:
    return nfc(str(error).strip())[:400] or type(error).__name__


def _path_projection(
    path: tuple[tuple[str, str], ...] | None,
) -> list[JsonValue] | None:
    if path is None:
        return None
    return [list(step) for step in path]


def _binding_projection(binding: ResolverBinding) -> dict[str, JsonValue]:
    projection: dict[str, JsonValue] = {
        "binding_id": binding.binding_id,
        "op_label": binding.op_label,
        "target_text": binding.target_text,
        "target_path": _path_projection(binding.target_path),
        "binding_status": binding.binding_status,
        "policy_id": binding.policy_id,
        "rung_id": binding.rung_id,
        "candidate_count": binding.candidate_count,
        "fallback_used": binding.fallback_used,
        "fallback_rule_id": binding.fallback_rule_id,
        "rejection_reasons": list(binding.rejection_reasons),
        "finding_refs": list(binding.finding_refs),
        "detail": dict(sorted(binding.detail.items())),
    }
    if binding.candidate_set is not None:
        projection["candidate_set"] = {
            "paths": [
                [[kind, label] for kind, label in path]
                for path in binding.candidate_set.paths
            ],
            "complete": binding.candidate_set.complete,
        }
    return projection


def _equivalence_projection(
    witness: FiResolverLegalPathEquivalenceWitness,
) -> dict[str, JsonValue]:
    return {
        "rule_id": witness.rule_id,
        "resolver_target_path": [list(step) for step in witness.resolver_target_path],
        "legal_target_path": [list(step) for step in witness.legal_target_path],
        "normalized_resolver_path": [
            list(step) for step in witness.normalized_resolver_path
        ],
        "normalized_legal_path": [
            list(step) for step in witness.normalized_legal_path
        ],
        "normalization_applied": witness.normalization_applied,
    }


@dataclass(frozen=True, slots=True)
class FiOrdinaryApplySubjectCrosswalkRejection:
    """Typed terminal for one failed A3-to-A5 subject enrichment."""

    dossier_id: str
    code: FiOrdinaryApplySubjectCrosswalkCode
    detail: str
    member_id: str = ""
    rejection_id: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        for name, value in (
            ("dossier_id", self.dossier_id),
            ("detail", self.detail),
            ("member_id", self.member_id),
        ):
            if type(value) is not str or value != value.strip() or value != nfc(value):
                raise ValueError(f"{name} must be canonical text")
            if len(value) > 400:
                raise ValueError(f"{name} exceeds the diagnostic bound")
        if type(self.code) is not FiOrdinaryApplySubjectCrosswalkCode:
            raise TypeError("code must be exactly FiOrdinaryApplySubjectCrosswalkCode")
        if not self.detail:
            raise ValueError("crosswalk rejection detail is required")
        object.__setattr__(
            self,
            "rejection_id",
            content_address(
                "fi_ordinary_a5_crosswalk_rejection",
                {
                    "schema": "lawvm.fi.ordinary_a5_crosswalk_rejection.v1",
                    "rule_id": FI_ORDINARY_A5_SUBJECT_CROSSWALK_RULE_ID,
                    "dossier_id": self.dossier_id,
                    "member_id": self.member_id,
                    "code": self.code.value,
                    "detail": self.detail,
                },
            ),
        )

    @property
    def valid(self) -> bool:
        return False

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.fi.ordinary_a5_crosswalk_rejection.v1",
            "rule_id": FI_ORDINARY_A5_SUBJECT_CROSSWALK_RULE_ID,
            "dossier_id": self.dossier_id,
            "member_id": self.member_id,
            "code": self.code.value,
            "detail": self.detail,
            "rejection_id": self.rejection_id,
            "blocking": True,
            "authorizes_mutation": False,
            "replay_authorized": False,
            "grants_execution_permit": False,
        }


@dataclass(frozen=True, slots=True)
class FiOrdinaryApplySubjectCrosswalk:
    """A3 unbound subject ↔ A5 live apply-bound subject evidence."""

    dossier: FiOrdinaryCandidateDossier
    ordinary_member: FiOrdinaryCandidateMember
    resolved_op: FiOrdinaryApplyResolvedOperationProjection
    apply_subject: ExecutionSubjectDescriptor
    resolver_record: ResolverBindingAccountRecord
    resolver_attempt_projection: FiOrdinaryApplyResolverAttemptProjection
    target_equivalence: FiResolverLegalPathEquivalenceWitness
    before_state: ImmutableIRStateSnapshot
    crosswalk_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "resolved_op", self.resolved_op.detached())
        object.__setattr__(
            self,
            "resolver_attempt_projection",
            FiOrdinaryApplyResolverAttemptProjection(
                resolution_path=(
                    tuple(self.resolver_attempt_projection.resolution_path)
                    if self.resolver_attempt_projection.resolution_path is not None
                    else None
                ),
                resolution_reason_code=self.resolver_attempt_projection.resolution_reason_code,
                resolution_rung_id=self.resolver_attempt_projection.resolution_rung_id,
                resolution_global_candidate_count=(
                    self.resolver_attempt_projection.resolution_global_candidate_count
                ),
                binding_projection_hash=self.resolver_attempt_projection.binding_projection_hash,
                rejection_diagnostic=self.resolver_attempt_projection.rejection_diagnostic,
            ),
        )
        self._validate()
        object.__setattr__(self, "crosswalk_root", self.recompute_root())

    @property
    def apply_member(self) -> ExecutionSubjectMember:
        return self.apply_subject.members[0]

    @property
    def a3_subject(self) -> ExecutionSubjectDescriptor:
        return self.ordinary_member.execution_subject

    @property
    def a3_member(self) -> ExecutionSubjectMember:
        return self.a3_subject.members[0]

    @property
    def a3_unbound_subject_root(self) -> str:
        return self.a3_subject.execution_subject_root

    @property
    def a3_unbound_subject_leaf_hash(self) -> str:
        return self.a3_member.member_leaf_hash

    @property
    def apply_subject_root(self) -> str:
        return self.apply_subject.execution_subject_root

    @property
    def apply_subject_leaf_hash(self) -> str:
        return self.apply_member.member_leaf_hash

    @property
    def resolver_binding_account_leaf_hash(self) -> str:
        return self.resolver_record.resolver_binding_account_leaf_hash

    def _validate(self) -> None:
        if type(self.dossier) is not FiOrdinaryCandidateDossier:
            raise TypeError("dossier must be exactly FiOrdinaryCandidateDossier")
        if not self.dossier.valid:
            raise ValueError("A3 dossier is not valid")
        if type(self.ordinary_member) is not FiOrdinaryCandidateMember:
            raise TypeError("ordinary_member must be exactly FiOrdinaryCandidateMember")
        if not any(
            member.member_id == self.ordinary_member.member_id
            for member in self.dossier.members
        ):
            raise ValueError("A3 member is detached from its dossier")
        if self.ordinary_member.member_id != self.ordinary_member.recompute_member_id():
            raise ValueError("A3 member identity is stale")
        if type(self.resolved_op) is not FiOrdinaryApplyResolvedOperationProjection:
            raise TypeError(
                "resolved_op must be exactly "
                "FiOrdinaryApplyResolvedOperationProjection"
            )
        if type(self.apply_subject) is not ExecutionSubjectDescriptor:
            raise TypeError("apply_subject must be exactly ExecutionSubjectDescriptor")
        if self.apply_subject.kind is not SubjectKind.SINGLE:
            raise ValueError("A5 ordinary crosswalk requires a singleton apply subject")
        if len(self.apply_subject.members) != 1:
            raise ValueError("A5 ordinary crosswalk requires one apply member")
        if self.apply_subject.recompute_root() != self.apply_subject.execution_subject_root:
            raise ValueError("apply subject root is stale")
        if type(self.resolver_record) is not ResolverBindingAccountRecord:
            raise TypeError(
                "resolver_record must be exactly ResolverBindingAccountRecord"
            )
        captured = capture_resolver_binding_account_record(self.resolver_record)
        if captured != self.resolver_record:
            raise ValueError("resolver record is not an exact captured owner")
        if type(self.resolver_attempt_projection) is not FiOrdinaryApplyResolverAttemptProjection:
            raise TypeError(
                "resolver_attempt_projection must be exactly "
                "FiOrdinaryApplyResolverAttemptProjection"
            )
        if type(self.target_equivalence) is not FiResolverLegalPathEquivalenceWitness:
            raise TypeError(
                "target_equivalence must be exactly "
                "FiResolverLegalPathEquivalenceWitness"
            )
        if type(self.before_state) is not ImmutableIRStateSnapshot:
            raise TypeError("before_state must be exactly ImmutableIRStateSnapshot")
        if self.before_state.recompute_root() != self.before_state.snapshot_root:
            raise ValueError("before_state root is stale")

        a3_subject = self.a3_subject
        a3_member = self.a3_member
        apply_member = self.apply_member
        if a3_subject.kind is not SubjectKind.SINGLE or len(a3_subject.members) != 1:
            raise ValueError("A3 ordinary member must carry one singleton subject")
        if a3_subject.recompute_root() != a3_subject.execution_subject_root:
            raise ValueError("A3 subject root is stale")
        expected_a3_unbound_binding_id = _ordinary_resolver_binding_id(
            self.ordinary_member.selected_claim.candidate_claim_id,
            self.ordinary_member.canonical_member.member_id,
            self.dossier.outer_population_root,
        )
        if (
            self.ordinary_member.resolver_binding_status != "unbound"
            or self.ordinary_member.resolver_binding_rule_id
            != FI_ORDINARY_UNBOUND_RESOLVER_RULE_ID
            or a3_member.resolver_binding_id != expected_a3_unbound_binding_id
        ):
            raise ValueError("A3 subject is not the registered unbound subject")
        if apply_member.member_ordinal != a3_member.member_ordinal:
            raise ValueError("apply member ordinal differs from A3 subject member")
        if apply_member.candidate_claim != a3_member.candidate_claim:
            raise ValueError("apply member claim differs from the A3 claim")
        if canonical_json_bytes(apply_member.closed_executable_operation) != canonical_json_bytes(
            a3_member.closed_executable_operation
        ):
            raise ValueError("apply member closed operation differs from A3")
        if apply_member.resolver_binding_id == expected_a3_unbound_binding_id:
            raise ValueError("apply member still carries the A3 unbound marker")
        if self.apply_subject.execution_subject_root == a3_subject.execution_subject_root:
            raise ValueError("apply subject root must remain distinct from A3 root")
        binding = self.resolver_record.binding
        if apply_member.resolver_binding_id != binding.binding_id:
            raise ValueError("apply member does not bind the live resolver binding")
        if (
            self.resolver_record.member_ordinal != apply_member.member_ordinal
            or self.resolver_record.subject_leaf_hash != apply_member.member_leaf_hash
        ):
            raise ValueError("resolver record does not bind the apply member")
        if binding.binding_status != "resolved" or binding.target_path is None:
            raise ValueError("A5 crosswalk requires one resolved live binding")
        attempt_projection = self.resolver_attempt_projection
        if (
            attempt_projection.resolution_path is None
            or attempt_projection.resolution_path != binding.target_path
            or attempt_projection.binding_projection_hash
            != canonical_json_hash(_binding_projection(binding))
            or attempt_projection.rejection_diagnostic
        ):
            raise ValueError("resolver attempt projection and binding diverge")

        if self.resolved_op.identity_residual_codes:
            raise ValueError("live operation identity carries residuals")
        if self.resolved_op.closed_executable_operation_hash != canonical_json_hash(
            apply_member.closed_executable_operation
        ):
            raise ValueError("live resolved op closed projection differs from apply subject")
        canonical_member = self.ordinary_member.canonical_member
        if (
            self.resolved_op.occurrence_id != canonical_member.occurrence_id
            or self.resolved_op.effect_id != canonical_member.effect_id
            or self.ordinary_member.occurrence_id != canonical_member.occurrence_id
            or self.ordinary_member.effect_id != canonical_member.effect_id
            or self.ordinary_member.selected_claim.candidate_claim_id
            != apply_member.candidate_claim.candidate_claim_id
        ):
            raise ValueError("live operation occurrence/effect does not bind the A3 member")
        if self.resolved_op.op_id != canonical_member.operation_id:
            raise ValueError("live operation compatibility id differs from A3 canonical owner")
        expected_equivalence = _resolver_legal_path_equivalence(
            binding.target_path,
            self.resolved_op.target_path,
        )
        if expected_equivalence is None or expected_equivalence != self.target_equivalence:
            raise ValueError("resolver attempt and live legal target are not equivalent")
        if tuple(apply_member.candidate_claim.target_address) != tuple(
            expected_equivalence.normalized_legal_path
        ):
            raise ValueError("apply claim target differs from the live resolved target")

    def _identity_body(self) -> dict[str, JsonValue]:
        canonical_member = self.ordinary_member.canonical_member
        return {
            "schema": "lawvm.fi.ordinary_a5_subject_crosswalk.v1",
            "rule_id": FI_ORDINARY_A5_SUBJECT_CROSSWALK_RULE_ID,
            "authority_plane": "evidence",
            "authorizes_mutation": False,
            "dossier_id": self.dossier.dossier_id,
            "outer_population_root": self.dossier.outer_population_root,
            "a3_member_id": self.ordinary_member.member_id,
            "a3_candidate_claim_id": self.ordinary_member.selected_claim.candidate_claim_id,
            "canonical_member_id": canonical_member.member_id,
            "canonical_operation_id": canonical_member.operation_id,
            "intrinsic_operation_id": canonical_member.intrinsic_operation_id,
            "occurrence_id": canonical_member.occurrence_id,
            "effect_id": canonical_member.effect_id,
            "semantic_projection_hash": canonical_member.semantic_projection_hash,
            "resolved_operation": self.resolved_op.to_canonical_dict(),
            "a3_unbound_subject_root": self.a3_unbound_subject_root,
            "a3_unbound_subject_leaf_hash": self.a3_unbound_subject_leaf_hash,
            "apply_subject_root": self.apply_subject_root,
            "apply_subject_leaf_hash": self.apply_subject_leaf_hash,
            "resolver_binding_id": self.resolver_record.binding.binding_id,
            "resolver_binding_account_leaf_hash": self.resolver_binding_account_leaf_hash,
            "resolver_attempt": self.resolver_attempt_projection.to_canonical_dict(),
            "target_equivalence": _equivalence_projection(self.target_equivalence),
            "before_state_root": self.before_state.snapshot_root,
        }

    def recompute_root(self) -> str:
        return content_address(_CROSSWALK_DOMAIN, self._identity_body())

    def matches_resolved_op(self, resolved_op: ResolvedOp) -> bool:
        """Recompute the live operation projection at an apply boundary."""

        return self.resolved_op == project_fi_ordinary_apply_resolved_operation(resolved_op)

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            **self._identity_body(),
            "crosswalk_root": self.crosswalk_root,
            "a3_subject": self.a3_subject.to_canonical_dict(),
            "apply_subject": self.apply_subject.to_canonical_dict(),
            "resolver_record": {
                "member_ordinal": self.resolver_record.member_ordinal,
                "subject_leaf_hash": self.resolver_record.subject_leaf_hash,
                "binding": _binding_projection(self.resolver_record.binding),
                "resolver_binding_account_leaf_hash": self.resolver_binding_account_leaf_hash,
            },
            "before_state": {
                "snapshot_root": self.before_state.snapshot_root,
            },
            "authorizes_mutation": False,
            "replay_authorized": False,
            "grants_execution_permit": False,
        }


FiOrdinaryApplySubjectCrosswalkResult: TypeAlias = (
    FiOrdinaryApplySubjectCrosswalk | FiOrdinaryApplySubjectCrosswalkRejection
)


def build_fi_ordinary_apply_subject_crosswalk(
    *,
    dossier: FiOrdinaryCandidateDossier,
    ordinary_member: FiOrdinaryCandidateMember,
    resolved_op: FiOrdinaryApplyResolvedOperationProjection,
    apply_subject: ExecutionSubjectDescriptor,
    resolver_record: ResolverBindingAccountRecord,
    resolver_attempt_projection: FiOrdinaryApplyResolverAttemptProjection,
    target_equivalence: FiResolverLegalPathEquivalenceWitness,
    before_state: ImmutableIRStateSnapshot,
) -> FiOrdinaryApplySubjectCrosswalkResult:
    """Construct one crosswalk, retaining a typed rejection on any mismatch."""

    dossier_id = dossier.dossier_id if type(dossier) is FiOrdinaryCandidateDossier else ""
    member_id = (
        ordinary_member.member_id
        if type(ordinary_member) is FiOrdinaryCandidateMember
        else ""
    )
    try:
        return FiOrdinaryApplySubjectCrosswalk(
            dossier=dossier,
            ordinary_member=ordinary_member,
            resolved_op=resolved_op,
            apply_subject=apply_subject,
            resolver_record=resolver_record,
            resolver_attempt_projection=resolver_attempt_projection,
            target_equivalence=target_equivalence,
            before_state=before_state,
        )
    except (TypeError, ValueError) as error:
        message = _bounded_detail(error)
        text = str(error)
        code = FiOrdinaryApplySubjectCrosswalkCode.INPUT_SHAPE_INVALID
        for candidate in FiOrdinaryApplySubjectCrosswalkCode:
            if candidate.value in text:
                code = candidate
                break
        if "A3 dossier is not valid" in text:
            code = FiOrdinaryApplySubjectCrosswalkCode.DOSSIER_INVALID
        elif "detached from its dossier" in text:
            code = FiOrdinaryApplySubjectCrosswalkCode.A3_MEMBER_DETACHED
        elif "A3 subject" in text:
            code = FiOrdinaryApplySubjectCrosswalkCode.A3_SUBJECT_INVALID
        elif "apply subject" in text:
            code = FiOrdinaryApplySubjectCrosswalkCode.APPLY_SUBJECT_INVALID
        elif "resolver record" in text or "resolver binding" in text:
            code = FiOrdinaryApplySubjectCrosswalkCode.RESOLVER_ENVELOPE_MISMATCH
        elif "resolver attempt" in text:
            code = FiOrdinaryApplySubjectCrosswalkCode.RESOLVER_ATTEMPT_INVALID
        elif "equivalence" in text or "target" in text:
            code = FiOrdinaryApplySubjectCrosswalkCode.TARGET_EQUIVALENCE_MISMATCH
        elif "before_state" in text:
            code = FiOrdinaryApplySubjectCrosswalkCode.BEFORE_STATE_INVALID
        elif "live resolved op" in text or "operation" in text:
            code = FiOrdinaryApplySubjectCrosswalkCode.RESOLVED_OPERATION_MISMATCH
        return FiOrdinaryApplySubjectCrosswalkRejection(
            dossier_id=dossier_id,
            member_id=member_id,
            code=code,
            detail=message,
        )


__all__ = [
    "FI_ORDINARY_A5_SUBJECT_CROSSWALK_RULE_ID",
    "FiOrdinaryApplyResolvedOperationProjection",
    "FiOrdinaryApplyResolverAttemptProjection",
    "FiOrdinaryApplySubjectCrosswalk",
    "FiOrdinaryApplySubjectCrosswalkCode",
    "FiOrdinaryApplySubjectCrosswalkRejection",
    "FiOrdinaryApplySubjectCrosswalkResult",
    "build_fi_ordinary_apply_subject_crosswalk",
    "project_fi_ordinary_apply_resolved_operation",
]
