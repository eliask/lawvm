"""Private primitive-byte reconstruction for the exact FI ``2000/1021`` RC0.

This module detaches only facts available before transition-account preflight:
the full before-state projection, canonical execution-subject and transition-
context bodies, resolver source, legal operation, and execution contract.  It
does not serialize a preflight/shadow output, a category/account root, a
selection decision, a candidate-claim duplicate, or a lane-availability
ontology.

The decoder is a strict byte boundary.  Core owners recompute the subject and
context roots from their canonical bodies; carried roots are checked but never
used as results.  The one closed-operation object embedded in the subject is
parsed once with the outer manifest, validated by its owner, and passed as that
already-parsed projection to the existing pure FI denotation.  The reconstructed
account remains inert and proves byte-to-account reproduction under the pinned
denotation rule, not independent legal interpretation or replay authority.

AGENTS.md §2.6a lifecycle: stop at the singleton all-write section-2 REPLACE
profile with no migration/no-op; bank only the detached reconstruction seam;
replace the FI manifest when a neutral owner has another qualified consumer;
delete it when the final account grammar supersedes RC0.  Do not extend this
module into a generic carrier codec or compiler.
"""

import hashlib
import json
from dataclasses import dataclass, field
from enum import StrEnum
from typing import ClassVar, cast

from lawvm.substrate.canonical_json import JsonValue
from lawvm.core.branch_authority import AuthorityLayer, LegalStatus
from lawvm.core.canonical_intent import (
    CoverageMode,
    ExecutionContract,
    OccupancyPolicy,
)
from lawvm.core.ir import IRNode, LegalAddress, LegalOperation
from lawvm.core.ir_helpers import irnode_from_dict, structural_subtree_hash
from lawvm.core.mutation_boundary_proof import (
    build_per_op_transition_boundary_proof,
)
from lawvm.core.observed_write_audit import build_observed_write_audit
from lawvm.core.occupancy import (
    OccupancyAction,
    OccupancyClass,
    OccupancyTransition,
    SlotState,
    validate_transition,
)
from lawvm.core.parse_witness import (
    ParseWitnessProjection,
    parse_witness_from_dict,
)
from lawvm.core.phase_result import Finding
from lawvm.core.promotion_chain_carriers.commitments import (
    TransitionContextDescriptorV2,
    transition_context_root_from_canonical_projection,
)
from lawvm.core.promotion_chain_carriers.execution_subject import (
    ExecutionSubjectDescriptor,
    SubjectKind,
    execution_subject_root_from_canonical_projection,
)
from lawvm.core.promotion_chain_carriers.state_snapshot import (
    SCHEMA_IR_STATE_SNAPSHOT,
    ImmutableIRStateSnapshot,
)
from lawvm.core.promotion_chain_carriers.transition_account import (
    AcceptedAccountItem,
    ClosedOperationSubjectRecord,
    MutationBoundaryProofAccountRecord,
    ObservedWriteAuditAccountRecord,
    OccupancyProofRecord,
    ResolverBindingAccountRecord,
    WriteReceiptAccountRecord,
    _TransitionAccountRC0,
    _ReconstructedTransitionAccountLanesRC0,
    _build_transition_account_rc0_from_reconstructed_lanes,
    _execution_contract_dict,
    capture_resolver_binding_account_record,
)
from lawvm.core.promotion_chain_carriers.transition_account_validation import (
    TRANSITION_ACCOUNT_VALIDATION_PROFILE_RC0,
    TransitionAccountValidationResultRC0,
    TransitionAccountValidationStatusRC0,
    occupancy_slot_identity_for_resolver_path,
)
from lawvm.core.promotion_chain_carriers.transition_account_reconstruction import (
    TRANSITION_ACCOUNT_RECONSTRUCTION_PROFILE_ID_RC0,
    TransitionAccountReconstructionResultRC0,
    TransitionAccountReconstructionStatusRC0,
    compare_transition_account_reconstruction_rc0,
)
from lawvm.core.promotion_chain_carriers.types import ProofCheckStatus
from lawvm.core.provenance import OperationSource
from lawvm.core.resolver_binding import (
    ResolverBinding,
    ResolverBindingStatus,
    binding_id_for,
)
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.stage_result import CoverageCertificate
from lawvm.core.tree_ops import resolve_required
from lawvm.core.write_receipt import (
    DivergenceKind,
    WriteReceipt,
    receipt_address_string,
)
from lawvm.finland.apply_op_closure_sweeps import (
    SCOPE_GAP_PRODUCER_GRAMMAR_NO_RECOVERY,
    SCOPE_GAP_SOURCE_ABSENT,
    ScopeConfidenceTotalityFacts,
    ScopeGapProvenance,
    scope_confidence_totality_finding_from_facts,
)
from lawvm.finland.apply_policy import observe_fi_section_occupancy
from lawvm.finland._receipt_path_norm import (
    fi_mutation_boundary_strip_prefix_for_ir_diff,
)
from lawvm.finland.execution_subject_adapter import (
    fi_composite_operation_projection,
)
from lawvm.finland.fi_section_apply_capture import FiSectionApplyExecutionInput
from lawvm.finland.fi_dry_run_admission_assessment import (
    FI_DRAFT_PROMOTION_PROFILE_ID,
)
from lawvm.finland.fi_candidate_apply_join import FiCandidateApplyJoin
from lawvm.finland.fi_dry_run_shadow import (
    _derive_closed_projection_denotation_from_projection,
)
from lawvm.finland.fi_substitutions_occurrence import (
    FI_DRAFT_AMENDING_WORK_ID,
    FI_DRAFT_TARGET_WORK_ID,
)
from lawvm.finland.statute import ReplayState
from lawvm.substrate.canonical_json import (
    CanonicalJsonError,
    canonical_json_bytes,
    nfc,
)
from lawvm.substrate.roots import leaf_hash

FI_DRAFT_TRANSITION_PRIMITIVE_RECONSTRUCTION_PROFILE_RC0 = (
    "fi.2000_1021.singleton_all_write_replace.transition_primitive.rc0"
)
FI_DRAFT_TRANSITION_RECONSTRUCTION_VERIFIER_PROTOCOL_RC0 = (
    "fi.2000_1021.transition_reconstruction_verifier.rc0"
)

_MANIFEST_SCHEMA = "lawvm.fi.pilot.transition_primitive_manifest.rc0"
_RECONSTRUCTION_VERIFICATION_SCHEMA_RC0 = (
    "lawvm.fi.transition_reconstruction_verification_result.rc0"
)
_RECONSTRUCTION_VERIFICATION_DOMAIN_RC0 = (
    "fi_transition_reconstruction_verification_result.rc0"
)
_RUNTIME_STATUTE_ID = "283/1995"
_REPLAY_MODE = "legal_pit"
_LEGAL_TARGET_PATH = (("section", "2"),)
_RESOLVER_TARGET_PATH = (("hcontainer", ""), ("section", "2"))
_RECEIPT_HELPER = "fi.apply.resolved_op_write"
_COVERAGE_UNIT = "account_local_execution_subject_members"
_OCCUPANCY_REASON_CODE = "fi_typed_occupancy_transition_validated"

_MAX_MANIFEST_BYTES = 512 * 1024
_MAX_MANIFEST_DEPTH = 96
_MAX_STRUCTURAL_TOKENS = 100_000
_MAX_STATE_NODES = 2_000
_MAX_VERIFICATION_DIAGNOSTIC = 400
_MAX_SOURCE_EXCERPT = 180

class FiTransitionPrimitiveErrorCodeRC0(StrEnum):
    """Closed reasons canonical FI primitive reconstruction cannot run."""

    MANIFEST_REJECTED = "MANIFEST_REJECTED"
    MANIFEST_PROFILE_UNSUPPORTED = "MANIFEST_PROFILE_UNSUPPORTED"
    MANIFEST_SCHEMA_UNSUPPORTED = "MANIFEST_SCHEMA_UNSUPPORTED"
    REQUESTED_PROFILE_UNSUPPORTED = "REQUESTED_PROFILE_UNSUPPORTED"
    VALIDATION_PROFILE_UNSUPPORTED = "VALIDATION_PROFILE_UNSUPPORTED"


_MANIFEST_ERROR_CODES = frozenset(
    {
        FiTransitionPrimitiveErrorCodeRC0.MANIFEST_REJECTED,
        FiTransitionPrimitiveErrorCodeRC0.MANIFEST_PROFILE_UNSUPPORTED,
        FiTransitionPrimitiveErrorCodeRC0.MANIFEST_SCHEMA_UNSUPPORTED,
    }
)
_PRIMITIVE_ERROR_STATUS = {
    FiTransitionPrimitiveErrorCodeRC0.MANIFEST_REJECTED: (
        TransitionAccountReconstructionStatusRC0.REJECTED
    ),
    FiTransitionPrimitiveErrorCodeRC0.MANIFEST_PROFILE_UNSUPPORTED: (
        TransitionAccountReconstructionStatusRC0.UNSUPPORTED
    ),
    FiTransitionPrimitiveErrorCodeRC0.MANIFEST_SCHEMA_UNSUPPORTED: (
        TransitionAccountReconstructionStatusRC0.UNSUPPORTED
    ),
    FiTransitionPrimitiveErrorCodeRC0.REQUESTED_PROFILE_UNSUPPORTED: (
        TransitionAccountReconstructionStatusRC0.UNSUPPORTED
    ),
    FiTransitionPrimitiveErrorCodeRC0.VALIDATION_PROFILE_UNSUPPORTED: (
        TransitionAccountReconstructionStatusRC0.UNSUPPORTED
    ),
}


class FiTransitionPrimitiveErrorRC0(ValueError):
    """Typed public-boundary failure from canonical primitive reconstruction."""

    def __init__(
        self,
        code: FiTransitionPrimitiveErrorCodeRC0,
        diagnostic: str,
        *,
        source_excerpt: str,
    ) -> None:
        if type(code) is not FiTransitionPrimitiveErrorCodeRC0:
            raise TypeError("primitive error code must be the exact RC0 enum")
        if code not in _MANIFEST_ERROR_CODES:
            raise ValueError("primitive reconstruction exception requires manifest code")
        if type(diagnostic) is not str or type(source_excerpt) is not str:
            raise TypeError(
                "primitive error diagnostic and source_excerpt must be exactly str"
            )
        bounded = nfc(diagnostic.strip())[:_MAX_VERIFICATION_DIAGNOSTIC]
        excerpt = nfc(source_excerpt.strip())[:_MAX_SOURCE_EXCERPT]
        if not bounded or not excerpt:
            raise ValueError(
                "primitive error diagnostic and source_excerpt must be non-empty"
            )
        self.code = code
        self.diagnostic = bounded
        self.source_excerpt = excerpt
        super().__init__(bounded)


@dataclass(frozen=True, slots=True)
class FiTransitionReconstructionVerificationResultRC0:
    """Total result for one exact FI primitive-byte reconstruction protocol.

    This is inert verification evidence. ``VERIFIED`` proves only that the
    pinned FI byte/denotation protocol freshly reconstructed the exact account
    already owned by the supplied neutral validation result.
    """

    verification_status: TransitionAccountReconstructionStatusRC0
    primitive_manifest_bytes: bytes = field(repr=False)
    validation_result: TransitionAccountValidationResultRC0 = field(repr=False)
    reconstruction_profile_id: str
    comparison_result: TransitionAccountReconstructionResultRC0 | None
    primitive_error_code: FiTransitionPrimitiveErrorCodeRC0 | None = None
    diagnostic: str = ""
    source_excerpt: str = ""
    reconstruction_verification_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    proves_independent_legal_interpretation: ClassVar[bool] = False
    proves_portable_reliance: ClassVar[bool] = False
    verifier_protocol_id: ClassVar[str] = (
        FI_DRAFT_TRANSITION_RECONSTRUCTION_VERIFIER_PROTOCOL_RC0
    )

    @property
    def proves_independent_reconstruction(self) -> bool:
        return (
            self.verification_status
            is TransitionAccountReconstructionStatusRC0.VERIFIED
        )

    @property
    def primitive_manifest_hash(self) -> str:
        return _primitive_manifest_hash(self.primitive_manifest_bytes)

    @property
    def validation_profile_id(self) -> str:
        return self.validation_result.validation_profile_id

    @property
    def proposed_account_root(self) -> str | None:
        return (
            self.comparison_result.proposed_account_root
            if self.comparison_result is not None
            else None
        )

    @property
    def reconstructed_account_root(self) -> str | None:
        comparison = self.comparison_result
        return comparison.reconstructed_account_root if comparison is not None else None

    def __post_init__(self) -> None:
        if (
            type(self.verification_status)
            is not TransitionAccountReconstructionStatusRC0
        ):
            raise TypeError("verification_status must be the exact RC0 enum")
        if type(self.primitive_manifest_bytes) is not bytes:
            raise TypeError("primitive_manifest_bytes must be exactly bytes")
        if type(self.validation_result) is not TransitionAccountValidationResultRC0:
            raise TypeError("validation_result must be exactly RC0")
        if (
            self.validation_result.validation_result_root
            != self.validation_result.recompute_validation_result_root()
        ):
            raise ValueError(
                "validation_result carries a stale validation result root"
            )
        if (
            type(self.reconstruction_profile_id) is not str
            or not self.reconstruction_profile_id
            or self.reconstruction_profile_id
            != nfc(self.reconstruction_profile_id.strip())
        ):
            raise ValueError(
                "reconstruction_profile_id must be non-empty canonical text"
            )
        if (
            self.primitive_error_code is not None
            and type(self.primitive_error_code)
            is not FiTransitionPrimitiveErrorCodeRC0
        ):
            raise TypeError("primitive_error_code must be exact RC0 or None")
        for field_name, value, limit in (
            ("diagnostic", self.diagnostic, _MAX_VERIFICATION_DIAGNOSTIC),
            ("source_excerpt", self.source_excerpt, _MAX_SOURCE_EXCERPT),
        ):
            if (
                type(value) is not str
                or value != nfc(value.strip())
                or len(value) > limit
            ):
                raise ValueError(f"{field_name} must be bounded canonical text")
        comparison = self.comparison_result
        if (
            self.verification_status
            is TransitionAccountReconstructionStatusRC0.VERIFIED
        ):
            if (
                type(comparison) is not TransitionAccountReconstructionResultRC0
                or comparison.reconstruction_status
                is not TransitionAccountReconstructionStatusRC0.VERIFIED
                or self.primitive_error_code is not None
                or self.diagnostic
                or self.source_excerpt
                or self.validation_profile_id
                != TRANSITION_ACCOUNT_VALIDATION_PROFILE_RC0
                or self.reconstruction_profile_id
                != FI_DRAFT_TRANSITION_PRIMITIVE_RECONSTRUCTION_PROFILE_RC0
            ):
                raise ValueError(
                    "VERIFIED requires pinned profiles and an exact core comparison"
                )
            account = self.validation_result.account
            if (
                self.validation_result.validation_status
                is not TransitionAccountValidationStatusRC0.VERIFIED
                or type(account) is not _TransitionAccountRC0
            ):
                raise ValueError(
                    "VERIFIED reconstruction requires the exact VERIFIED account"
                )
            proposed = _TransitionAccountRC0.from_canonical_bytes(
                account.to_canonical_bytes()
            )
            reconstructed = reconstruct_fi_2000_1021_transition_account_rc0(
                self.primitive_manifest_bytes
            )
            live = compare_transition_account_reconstruction_rc0(
                proposed_account=proposed,
                reconstructed_account=reconstructed,
                reconstruction_profile_id=(
                    TRANSITION_ACCOUNT_RECONSTRUCTION_PROFILE_ID_RC0
                ),
            )
            if live != comparison:
                raise ValueError(
                    "VERIFIED result does not reproduce from retained exact inputs"
                )
            self._seal_identity()
            return
        if comparison is not None:
            if type(comparison) is not TransitionAccountReconstructionResultRC0:
                raise TypeError("comparison_result must be exact RC0 or None")
            if comparison.reconstruction_status is not self.verification_status:
                raise ValueError("comparison and verification statuses disagree")
            if (
                self.primitive_error_code is not None
                or self.diagnostic
                or self.source_excerpt
            ):
                raise ValueError(
                    "core comparison non-success uses its core typed issues"
                )
            self._seal_identity()
            return
        if self.primitive_error_code is not None:
            if not self.diagnostic:
                raise ValueError("primitive error requires a diagnostic")
            expected_status = _PRIMITIVE_ERROR_STATUS[self.primitive_error_code]
            if self.verification_status is not expected_status:
                raise ValueError("primitive error code and status disagree")
            manifest_origin = self.primitive_error_code in _MANIFEST_ERROR_CODES
            if manifest_origin != bool(self.source_excerpt):
                raise ValueError(
                    "only manifest-origin errors require a source excerpt"
                )
            self._seal_identity()
            return
        expected = {
            TransitionAccountValidationStatusRC0.REJECTED: (
                TransitionAccountReconstructionStatusRC0.REJECTED
            ),
            TransitionAccountValidationStatusRC0.UNSUPPORTED: (
                TransitionAccountReconstructionStatusRC0.UNSUPPORTED
            ),
            TransitionAccountValidationStatusRC0.UNCHECKABLE: (
                TransitionAccountReconstructionStatusRC0.UNCHECKABLE
            ),
        }.get(self.validation_result.validation_status)
        if expected is not self.verification_status or self.diagnostic or self.source_excerpt:
            raise ValueError(
                "pre-comparison result must preserve its exact validation status"
            )
        self._seal_identity()

    def _identity_body(self) -> dict[str, JsonValue]:
        comparison = self.comparison_result
        comparison_body: JsonValue = None
        if comparison is not None:
            comparison_body = {
                "reconstruction_status": comparison.reconstruction_status.value,
                "proposed_account_root": comparison.proposed_account_root,
                "reconstructed_account_root": (
                    comparison.reconstructed_account_root
                ),
                "comparison_rule_id": comparison.comparison_rule_id,
                "reconstruction_profile_id": (
                    comparison.reconstruction_profile_id
                ),
                "issues": [
                    {
                        "code": issue.code.value,
                        "carrier_path": issue.carrier_path(),
                        "requested_profile_id": issue.requested_profile_id,
                    }
                    for issue in comparison.issues
                ],
            }
        return {
            "schema": _RECONSTRUCTION_VERIFICATION_SCHEMA_RC0,
            "authority_plane": "evidence",
            "authorizes_mutation": False,
            "replay_authorized": False,
            "proves_independent_legal_interpretation": False,
            "proves_portable_reliance": False,
            "verifier_protocol_id": self.verifier_protocol_id,
            "verification_status": self.verification_status.value,
            "primitive_manifest_hash": self.primitive_manifest_hash,
            "validation_result_root": self.validation_result.validation_result_root,
            "reconstruction_profile_id": self.reconstruction_profile_id,
            "comparison_result": comparison_body,
            "primitive_error_code": (
                self.primitive_error_code.value
                if self.primitive_error_code is not None
                else None
            ),
            "diagnostic": self.diagnostic,
            "source_excerpt": self.source_excerpt,
        }

    def _seal_identity(self) -> None:
        object.__setattr__(
            self,
            "reconstruction_verification_root",
            self.recompute_reconstruction_verification_root(),
        )

    def recompute_reconstruction_verification_root(self) -> str:
        """Recompute the exact FI result identity; never a reliance claim."""

        return leaf_hash(
            _RECONSTRUCTION_VERIFICATION_DOMAIN_RC0,
            self._identity_body(),
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            **self._identity_body(),
            "reconstruction_verification_root": (
                self.reconstruction_verification_root
            ),
        }

_TOP_LEVEL_KEYS = frozenset(
    {
        "before_state",
        "execution_contract",
        "execution_subject",
        "legal_operation",
        "profile_id",
        "resolver_source",
        "schema",
        "transition_context",
    }
)
_BEFORE_STATE_KEYS = frozenset(
    {"node_count", "schema", "snapshot_root", "tree"}
)
_RESOLVER_KEYS = frozenset(
    {
        "binding_id",
        "binding_status",
        "candidate_count",
        "detail",
        "fallback_rule_id",
        "fallback_used",
        "finding_refs",
        "op_label",
        "policy_id",
        "rejection_reasons",
        "rung_id",
        "target_path",
        "target_text",
    }
)
_LEGAL_OPERATION_KEYS = frozenset(
    {
        "action",
        "anchor",
        "applicability",
        "destination",
        "execution_authorization",
        "group_id",
        "insert_order",
        "move_destination",
        "op_id",
        "parse_witness",
        "parameter_update",
        "payload",
        "provenance_tags",
        "raw_text",
        "scope_confidence",
        "sequence",
        "snapshot_ownership",
        "source",
        "target",
        "target_version_dependency",
        "text_split",
        "text_patch",
        "range_migration",
        "witness_rule_id",
    }
)
_SOURCE_KEYS = frozenset(
    {
        "authority_layer",
        "branch_id",
        "commencement_source",
        "commencement_title",
        "corrected_by",
        "effective",
        "enacted",
        "expected_apply_count",
        "expires",
        "expires_original",
        "expiry_chain",
        "legal_status",
        "raw_text",
        "scenario_id",
        "source_anchor",
        "statute_id",
        "title",
    }
)
_ADDRESS_KEYS = frozenset({"ordinals", "path", "root", "special"})
_SUBJECT_KEYS = frozenset(
    {
        "atomic_group_id",
        "authority_plane",
        "authorizes_mutation",
        "execution_subject_root",
        "kind",
        "member_count",
        "member_root",
        "members",
        "record",
        "schema",
    }
)
_SUBJECT_MEMBER_KEYS = frozenset(
    {
        "authority_plane",
        "authority_regime",
        "authorizes_mutation",
        "branch_id",
        "candidate_claim_id",
        "candidate_id",
        "closed_executable_operation",
        "effective_time_scope",
        "expected_editorial_projection_paths",
        "expected_migration_paths",
        "expected_recovery_paths",
        "jurisdiction",
        "member_leaf_hash",
        "member_ordinal",
        "operation_materiality_commitment",
        "record",
        "resolver_binding_id",
        "schema",
        "target_region",
    }
)
_FORBIDDEN_KEYS = frozenset(
    {
        "_captured_content",
        "account_root",
        "category_roots",
        "preflight_output",
        "provisional_account_value",
        "shadow_output",
        "transition_account_root",
    }
)
_EXPECTED_CONTRACT: dict[str, JsonValue] = {
    "coverage": "exact",
    "insert_order": None,
    "occupancy": {
        "allowed_from": ["substantive", "tombstone"],
        "primary_expected_from": ["substantive"],
        "result": "substantive",
    },
    "placeholder": None,
}


@dataclass(frozen=True, slots=True)
class _SubjectFacts:
    execution_subject_root: str
    member_ordinal: int
    member_leaf_hash: str
    candidate_claim_id: str
    candidate_id: str
    operation_id: str
    resolver_binding_id: str
    jurisdiction: str


@dataclass(frozen=True, slots=True)
class _DecodedPrimitives:
    before_state: ImmutableIRStateSnapshot
    after_state: ImmutableIRStateSnapshot
    reconstructed_payload: ImmutableIRStateSnapshot
    transition_context_root: str
    subject: _SubjectFacts
    resolver_record: ResolverBindingAccountRecord
    legal_operation: LegalOperation
    execution_contract: ExecutionContract
    scope_confidence_finding: Finding


def _path_projection(
    path: tuple[tuple[str, str], ...],
) -> list[list[str]]:
    return [[kind, label] for kind, label in path]


def _resolver_projection(binding: ResolverBinding) -> dict[str, JsonValue]:
    projection: dict[str, JsonValue] = {
        "binding_id": binding.binding_id,
        "op_label": binding.op_label,
        "target_text": binding.target_text,
        "target_path": (
            _path_projection(binding.target_path)
            if binding.target_path is not None
            else None
        ),
        "binding_status": binding.binding_status,
        "policy_id": binding.policy_id,
        "rung_id": binding.rung_id,
        "candidate_count": binding.candidate_count,
        "fallback_used": binding.fallback_used,
        "fallback_rule_id": binding.fallback_rule_id,
        "rejection_reasons": list(binding.rejection_reasons),
        "finding_refs": list(binding.finding_refs),
        "detail": dict(binding.detail),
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


def build_fi_2000_1021_transition_primitive_manifest_rc0(
    *,
    observed_input: FiSectionApplyExecutionInput,
    join: FiCandidateApplyJoin,
    transition_context: TransitionContextDescriptorV2,
) -> bytes:
    """Detach exact pre-preflight canonical primitives into bounded bytes."""

    if type(observed_input) is not FiSectionApplyExecutionInput:
        raise TypeError(
            "observed_input must be exactly FiPilotSectionApplyExecutionInput"
        )
    if type(join) is not FiCandidateApplyJoin:
        raise TypeError("join must be exactly FiPilotCandidateApplyJoin")
    if type(transition_context) is not TransitionContextDescriptorV2:
        raise TypeError(
            "transition_context must be exactly TransitionContextDescriptorV2"
        )
    join.recompute_validation()
    if observed_input.capture != join.capture:
        raise ValueError("observed input and candidate join bind different captures")
    before_state = observed_input.capture.prefix_state
    checkpoint = transition_context.checkpoint
    if (
        before_state.snapshot_root != before_state.recompute_root()
        or transition_context.recompute_root()
        != transition_context.transition_context_root()
        or checkpoint.before_state_snapshot_root != before_state.snapshot_root
        or checkpoint.node_count != before_state.node_count
        or checkpoint.work_id != FI_DRAFT_TARGET_WORK_ID
        or transition_context.profile_id != FI_DRAFT_PROMOTION_PROFILE_ID
    ):
        raise ValueError(
            "before-state and transition context are outside the exact pilot"
        )
    # ReplayState.revision is an ambient process-fold ordinal, not intrinsic
    # legal-state identity (§2.8). The exact prefix tree is already bound by the
    # snapshot/checkpoint roots above, and the unpublished runner preserves the
    # captured non-negative revision. Do not make "first amendment in a fresh
    # process" a semantic precondition of this account-local transition.
    # Ambient replay/migration history seeds describe already-landed history,
    # not a lane emitted by this account-local transition.  The later neutral
    # validation still requires this transition's migration/no-op lanes empty.
    if (
        not observed_input.resolved_op.replay_requires_apply_pass
        or observed_input.path_hint is not None
        or observed_input.standalone_section_targets
        or observed_input.atomic_subsection_wave_authorization_present
        or observed_input.atomic_subsection_wave_block_present
    ):
        raise ValueError(
            "pre-account inputs are outside the singleton all-write frontier"
        )
    member = join.member
    resolver = join.resolver_record.binding
    subject = ExecutionSubjectDescriptor(
        kind=SubjectKind.SINGLE,
        members=(member,),
    )
    legal_operation = observed_input.resolved_op.op.lo
    intent = observed_input.resolved_op.intent
    contract = intent.contract if intent is not None else None
    if type(legal_operation) is not LegalOperation:
        raise TypeError("scheduled operation has no exact LegalOperation")
    if type(contract) is not ExecutionContract:
        raise TypeError("scheduled operation has no exact ExecutionContract")
    if (
        member.member_ordinal != 0
        or member.candidate_claim.target_address != _LEGAL_TARGET_PATH
        or resolver.target_path != _RESOLVER_TARGET_PATH
        or legal_operation.action is not StructuralAction.REPLACE
        or legal_operation.target.path != _LEGAL_TARGET_PATH
        or legal_operation.source is None
        or legal_operation.source.statute_id != FI_DRAFT_AMENDING_WORK_ID
        or _execution_contract_dict(contract) != _EXPECTED_CONTRACT
    ):
        raise ValueError("scheduled operation is outside the exact pilot profile")
    manifest: dict[str, JsonValue] = {
        "schema": _MANIFEST_SCHEMA,
        "profile_id": FI_DRAFT_TRANSITION_PRIMITIVE_RECONSTRUCTION_PROFILE_RC0,
        "before_state": {
            "schema": SCHEMA_IR_STATE_SNAPSHOT,
            "node_count": before_state.node_count,
            "snapshot_root": before_state.snapshot_root,
            "tree": before_state.canonical_projection(),
        },
        "execution_subject": subject.to_canonical_dict(),
        "transition_context": transition_context.to_canonical_dict(),
        "resolver_source": _resolver_projection(resolver),
        "legal_operation": cast(
            "JsonValue",
            fi_composite_operation_projection(legal_operation).selected_projection,
        ),
        "execution_contract": _execution_contract_dict(contract),
    }
    payload = canonical_json_bytes(manifest)
    if len(payload) > _MAX_MANIFEST_BYTES:
        raise ValueError("pilot primitive manifest exceeds its byte bound")
    return payload


def reconstruct_fi_2000_1021_transition_account_rc0(
    manifest_bytes: bytes,
) -> _TransitionAccountRC0:
    """Strictly decode primitive bytes and freshly reconstruct the inert RC0.

    Every malformed or semantically inconsistent byte payload is re-emitted as
    one typed boundary error with a bounded source-byte witness. The owned
    decode/denotation input boundaries convert their declared failure families;
    later account-construction defects fail loud.
    """

    if type(manifest_bytes) is not bytes:
        raise TypeError("primitive manifest must be exactly bytes")
    return _reconstruct_fi_2000_1021_transition_account_rc0(
        manifest_bytes
    )


def _primitive_input_error(
    payload: bytes,
    error: Exception,
) -> FiTransitionPrimitiveErrorRC0:
    return FiTransitionPrimitiveErrorRC0(
        FiTransitionPrimitiveErrorCodeRC0.MANIFEST_REJECTED,
        str(error).strip() or type(error).__name__,
        source_excerpt=repr(payload[:160]),
    )


def _reconstruct_fi_2000_1021_transition_account_rc0(
    manifest_bytes: bytes,
) -> _TransitionAccountRC0:
    """Decode one already exact-typed byte payload under the pinned protocol."""

    try:
        manifest = _decode_manifest_bytes(manifest_bytes)
        before_state = _decode_before_state(manifest["before_state"])
        subject_projection = cast("JsonValue", manifest["execution_subject"])
        subject_root = execution_subject_root_from_canonical_projection(
            subject_projection
        )
        subject, closed_projection = _subject_facts(
            manifest["execution_subject"],
            recomputed_root=subject_root,
        )
        context_root = transition_context_root_from_canonical_projection(
            cast("JsonValue", manifest["transition_context"])
        )
        legal_operation = _decode_legal_operation(manifest["legal_operation"])
        execution_contract = _decode_execution_contract(
            manifest["execution_contract"]
        )
        resolver_record = _decode_resolver(
            manifest["resolver_source"],
            subject=subject,
        )
    except FiTransitionPrimitiveErrorRC0:
        raise
    except (RecursionError, TypeError, ValueError) as error:
        raise _primitive_input_error(manifest_bytes, error) from error
    try:
        denotation = _derive_closed_projection_denotation_from_projection(
            projection=closed_projection,
            prefix_snapshot=before_state,
            target_path=_RESOLVER_TARGET_PATH,
        )
        scope_finding = _validate_closed_bindings_and_derive_finding(
            closed_projection=closed_projection,
            subject=subject,
            legal_operation=legal_operation,
            reconstructed_payload=denotation.reconstructed_payload_snapshot,
        )
    except ValueError as error:
        raise _primitive_input_error(manifest_bytes, error) from error
    decoded = _DecodedPrimitives(
        before_state=before_state,
        after_state=denotation.reconstructed_candidate_snapshot,
        reconstructed_payload=denotation.reconstructed_payload_snapshot,
        transition_context_root=context_root,
        subject=subject,
        resolver_record=resolver_record,
        legal_operation=legal_operation,
        execution_contract=execution_contract,
        scope_confidence_finding=scope_finding,
    )
    return _reconstruct_account(decoded)


def _primitive_manifest_hash(payload: bytes) -> str:
    return "sha256:" + hashlib.sha256(payload).hexdigest()


def _boundary_verification_result(
    *,
    verification_status: TransitionAccountReconstructionStatusRC0,
    primitive_manifest_bytes: bytes,
    validation_result: TransitionAccountValidationResultRC0,
    reconstruction_profile_id: str,
    primitive_error_code: FiTransitionPrimitiveErrorCodeRC0 | None = None,
    diagnostic: str = "",
    source_excerpt: str = "",
) -> FiTransitionReconstructionVerificationResultRC0:
    return FiTransitionReconstructionVerificationResultRC0(
        verification_status=verification_status,
        primitive_manifest_bytes=primitive_manifest_bytes,
        validation_result=validation_result,
        reconstruction_profile_id=reconstruction_profile_id,
        comparison_result=None,
        primitive_error_code=primitive_error_code,
        diagnostic=diagnostic,
        source_excerpt=source_excerpt,
    )


def verify_fi_2000_1021_transition_reconstruction_rc0(
    *,
    primitive_manifest_bytes: bytes,
    validation_result: TransitionAccountValidationResultRC0,
    reconstruction_profile_id: str = (
        FI_DRAFT_TRANSITION_PRIMITIVE_RECONSTRUCTION_PROFILE_RC0
    ),
) -> FiTransitionReconstructionVerificationResultRC0:
    """Totally verify one validated account against fresh FI primitive bytes.

    The boundary accepts no proposed account object and no callback. The
    neutral account is read only from the exact validation carrier, round-trips
    through its canonical byte decoder, and is compared with a fresh account
    reconstructed by the pinned FI denotation protocol.
    """

    if type(primitive_manifest_bytes) is not bytes:
        raise TypeError("primitive_manifest_bytes must be exactly bytes")
    if type(validation_result) is not TransitionAccountValidationResultRC0:
        raise TypeError(
            "validation_result must be exactly TransitionAccountValidationResultRC0"
        )
    if type(reconstruction_profile_id) is not str:
        raise TypeError("reconstruction_profile_id must be exactly str")
    profile_id = nfc(reconstruction_profile_id.strip())
    if not profile_id or profile_id != reconstruction_profile_id:
        raise ValueError(
            "reconstruction_profile_id must be non-empty canonical text"
        )

    validation_profile_id = validation_result.validation_profile_id
    if (
        profile_id
        != FI_DRAFT_TRANSITION_PRIMITIVE_RECONSTRUCTION_PROFILE_RC0
    ):
        return _boundary_verification_result(
            verification_status=TransitionAccountReconstructionStatusRC0.UNSUPPORTED,
            primitive_manifest_bytes=primitive_manifest_bytes,
            validation_result=validation_result,
            reconstruction_profile_id=profile_id,
            primitive_error_code=(
                FiTransitionPrimitiveErrorCodeRC0.REQUESTED_PROFILE_UNSUPPORTED
            ),
            diagnostic=(
                "unsupported FI primitive reconstruction profile: "
                f"{profile_id}"
            ),
        )

    if (
        validation_result.validation_status
        is not TransitionAccountValidationStatusRC0.VERIFIED
    ):
        verification_status = {
            TransitionAccountValidationStatusRC0.REJECTED: (
                TransitionAccountReconstructionStatusRC0.REJECTED
            ),
            TransitionAccountValidationStatusRC0.UNSUPPORTED: (
                TransitionAccountReconstructionStatusRC0.UNSUPPORTED
            ),
            TransitionAccountValidationStatusRC0.UNCHECKABLE: (
                TransitionAccountReconstructionStatusRC0.UNCHECKABLE
            ),
        }[validation_result.validation_status]
        return _boundary_verification_result(
            verification_status=verification_status,
            primitive_manifest_bytes=primitive_manifest_bytes,
            validation_result=validation_result,
            reconstruction_profile_id=profile_id,
        )

    if validation_profile_id != TRANSITION_ACCOUNT_VALIDATION_PROFILE_RC0:
        return _boundary_verification_result(
            verification_status=TransitionAccountReconstructionStatusRC0.UNSUPPORTED,
            primitive_manifest_bytes=primitive_manifest_bytes,
            validation_result=validation_result,
            reconstruction_profile_id=profile_id,
            primitive_error_code=(
                FiTransitionPrimitiveErrorCodeRC0.VALIDATION_PROFILE_UNSUPPORTED
            ),
            diagnostic=(
                "FI primitive reconstruction supports only the singleton "
                f"validation profile, got {validation_profile_id}"
            ),
        )

    account = validation_result.account
    if type(account) is not _TransitionAccountRC0:
        raise RuntimeError(
            "VERIFIED transition validation lost its exact neutral account"
        )
    proposed_account = _TransitionAccountRC0.from_canonical_bytes(
        account.to_canonical_bytes()
    )

    try:
        reconstructed_account = (
            reconstruct_fi_2000_1021_transition_account_rc0(
                primitive_manifest_bytes
            )
        )
    except FiTransitionPrimitiveErrorRC0 as error:
        return _boundary_verification_result(
            verification_status=_PRIMITIVE_ERROR_STATUS[error.code],
            primitive_manifest_bytes=primitive_manifest_bytes,
            validation_result=validation_result,
            reconstruction_profile_id=profile_id,
            primitive_error_code=error.code,
            diagnostic=error.diagnostic,
            source_excerpt=error.source_excerpt,
        )

    comparison = compare_transition_account_reconstruction_rc0(
        proposed_account=proposed_account,
        reconstructed_account=reconstructed_account,
        reconstruction_profile_id=(
            TRANSITION_ACCOUNT_RECONSTRUCTION_PROFILE_ID_RC0
        ),
    )
    return FiTransitionReconstructionVerificationResultRC0(
        verification_status=comparison.reconstruction_status,
        primitive_manifest_bytes=primitive_manifest_bytes,
        validation_result=validation_result,
        reconstruction_profile_id=profile_id,
        comparison_result=comparison,
    )


def _decode_manifest_bytes(payload: bytes) -> dict[str, object]:
    if type(payload) is not bytes:
        raise TypeError("primitive manifest must be exactly bytes")
    if not payload or len(payload) > _MAX_MANIFEST_BYTES:
        raise ValueError("primitive manifest is empty or exceeds its byte bound")
    try:
        text = payload.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ValueError("primitive manifest is not UTF-8") from error
    _bound_json_lexically(text)

    def _unique_object(
        pairs: list[tuple[str, object]],
    ) -> dict[str, object]:
        result: dict[str, object] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(
                    f"primitive manifest duplicates field {key!r}"
                )
            result[key] = value
        return result

    try:
        decoded = json.loads(
            text,
            object_pairs_hook=_unique_object,
            parse_float=_reject_float,
            parse_constant=_reject_constant,
        )
    except (RecursionError, ValueError) as error:
        raise ValueError("primitive manifest is not bounded JSON") from error
    if type(decoded) is not dict:
        raise ValueError("manifest must be an exact JSON object")
    raw_mapping = cast("dict[str, object]", decoded)
    try:
        canonical = canonical_json_bytes(cast("JsonValue", raw_mapping))
    except CanonicalJsonError as error:
        raise ValueError("primitive manifest contains noncanonical JSON") from error
    if canonical != payload:
        raise ValueError("primitive manifest bytes are not canonical")
    if "schema" not in raw_mapping or type(raw_mapping["schema"]) is not str:
        raise ValueError("primitive manifest requires a string schema")
    if raw_mapping["schema"] != _MANIFEST_SCHEMA:
        raise FiTransitionPrimitiveErrorRC0(
            FiTransitionPrimitiveErrorCodeRC0.MANIFEST_SCHEMA_UNSUPPORTED,
            (
                "primitive manifest schema is unsupported: "
                f"{raw_mapping['schema']!r}"
            ),
            source_excerpt=repr(payload[:160]),
        )
    if (
        "profile_id" not in raw_mapping
        or type(raw_mapping["profile_id"]) is not str
    ):
        raise ValueError("primitive manifest requires a string profile_id")
    if raw_mapping["profile_id"] != (
        FI_DRAFT_TRANSITION_PRIMITIVE_RECONSTRUCTION_PROFILE_RC0
    ):
        raise FiTransitionPrimitiveErrorRC0(
            FiTransitionPrimitiveErrorCodeRC0.MANIFEST_PROFILE_UNSUPPORTED,
            (
                "primitive manifest uses an unsupported profile; "
                f"profile_id={raw_mapping['profile_id']!r}"
            ),
            source_excerpt=repr(payload[:160]),
        )
    mapping = _mapping(raw_mapping, _TOP_LEVEL_KEYS, "manifest")
    _reject_forbidden_keys(mapping, path="manifest")
    return mapping


def _reject_float(_value: str) -> object:
    raise ValueError("primitive manifest forbids floating-point values")


def _reject_constant(_value: str) -> object:
    raise ValueError("primitive manifest forbids non-finite values")


def _bound_json_lexically(text: str) -> None:
    in_string = False
    escaped = False
    depth = 0
    tokens = 0
    for character in text:
        if in_string:
            if escaped:
                escaped = False
            elif character == "\\":
                escaped = True
            elif character == '"':
                in_string = False
            continue
        if character == '"':
            in_string = True
        elif character in "[{":
            depth += 1
            tokens += 1
            if depth > _MAX_MANIFEST_DEPTH:
                raise ValueError("primitive manifest exceeds its nesting bound")
        elif character in "]}":
            depth -= 1
            tokens += 1
            if depth < 0:
                raise ValueError("primitive manifest has unbalanced delimiters")
        elif character in ",:":
            tokens += 1
        if tokens > _MAX_STRUCTURAL_TOKENS:
            raise ValueError(
                "primitive manifest exceeds its structural-token bound"
            )
    if in_string or escaped or depth != 0:
        raise ValueError("primitive manifest is lexically incomplete")


def _reject_forbidden_keys(value: object, *, path: str) -> None:
    if type(value) is dict:
        for key, inner in cast("dict[str, object]", value).items():
            if key in _FORBIDDEN_KEYS:
                raise ValueError(
                    f"{path} contains forbidden account/producer field {key!r}"
                )
            _reject_forbidden_keys(inner, path=f"{path}.{key}")
    elif type(value) is list:
        for index, inner in enumerate(cast("list[object]", value)):
            _reject_forbidden_keys(inner, path=f"{path}[{index}]")


def _decode_before_state(value: object) -> ImmutableIRStateSnapshot:
    mapping = _mapping(value, _BEFORE_STATE_KEYS, "before_state")
    if mapping["schema"] != SCHEMA_IR_STATE_SNAPSHOT:
        raise ValueError("before_state has the wrong snapshot schema")
    node_count = _integer(
        mapping["node_count"],
        "before_state.node_count",
        minimum=1,
    )
    if node_count > _MAX_STATE_NODES:
        raise ValueError("before_state exceeds the pilot node bound")
    declared_root = _string(
        mapping["snapshot_root"],
        "before_state.snapshot_root",
        required=True,
    )
    tree = mapping["tree"]
    if type(tree) is not dict:
        raise TypeError("before_state.tree must be exactly an object")
    root = irnode_from_dict(cast("dict[str, object]", tree))
    snapshot = ImmutableIRStateSnapshot(exclusively_owned_root=root)
    if (
        snapshot.node_count != node_count
        or snapshot.snapshot_root != declared_root
        or canonical_json_bytes(snapshot.canonical_projection())
        != canonical_json_bytes(cast("JsonValue", tree))
    ):
        raise ValueError("before_state projection, count, or root is stale")
    return snapshot


def _subject_facts(
    value: object,
    *,
    recomputed_root: str,
) -> tuple[_SubjectFacts, JsonValue]:
    subject = _mapping(value, _SUBJECT_KEYS, "execution_subject")
    members = _list(subject["members"], "execution_subject.members")
    if (
        subject["kind"] != SubjectKind.SINGLE.value
        or subject["atomic_group_id"] is not None
        or subject["member_count"] != 1
        or len(members) != 1
    ):
        raise ValueError("execution subject is outside the singleton profile")
    member = _mapping(
        members[0],
        _SUBJECT_MEMBER_KEYS,
        "execution_subject.members[0]",
    )
    ordinal = _integer(
        member["member_ordinal"],
        "execution_subject.members[0].member_ordinal",
        minimum=0,
    )
    if ordinal != 0:
        raise ValueError("execution subject member ordinal is not zero")
    closed = member["closed_executable_operation"]
    if type(closed) is not dict:
        raise TypeError("closed executable operation must be exactly an object")
    identity = _mapping_unknown(
        cast("dict[str, object]", closed).get("operation_identity"),
        "closed operation operation_identity",
    )
    operation_id = _string(
        identity.get("op_id"),
        "closed operation operation_identity.op_id",
        required=True,
    )
    return (
        _SubjectFacts(
            execution_subject_root=recomputed_root,
            member_ordinal=ordinal,
            member_leaf_hash=_string(
                member["member_leaf_hash"],
                "execution_subject.members[0].member_leaf_hash",
                required=True,
            ),
            candidate_claim_id=_string(
                member["candidate_claim_id"],
                "execution_subject.members[0].candidate_claim_id",
                required=True,
            ),
            candidate_id=_string(
                member["candidate_id"],
                "execution_subject.members[0].candidate_id",
                required=True,
            ),
            operation_id=operation_id,
            resolver_binding_id=_string(
                member["resolver_binding_id"],
                "execution_subject.members[0].resolver_binding_id",
                required=True,
            ),
            jurisdiction=_string(
                member["jurisdiction"],
                "execution_subject.members[0].jurisdiction",
                required=True,
            ),
        ),
        cast("JsonValue", closed),
    )


def _decode_resolver(
    value: object,
    *,
    subject: _SubjectFacts,
) -> ResolverBindingAccountRecord:
    mapping = _mapping(value, _RESOLVER_KEYS, "resolver_source")
    target_path = _path(
        mapping["target_path"],
        "resolver_source.target_path",
    )
    status = _string(
        mapping["binding_status"],
        "resolver_source.binding_status",
        required=True,
    )
    if (
        target_path != _RESOLVER_TARGET_PATH
        or status != "resolved"
        or mapping["policy_id"] != "fi.section_ladder.v0"
        or mapping["rung_id"] != "scoped_find"
        or mapping["candidate_count"] is not None
        or mapping["fallback_used"] is not False
        or mapping["fallback_rule_id"] is not None
        or mapping["rejection_reasons"] != []
        or mapping["finding_refs"] != []
        or mapping["detail"] != {}
    ):
        raise ValueError("resolver source is outside the exact pilot profile")
    binding = ResolverBinding(
        binding_id=_string(
            mapping["binding_id"],
            "resolver_source.binding_id",
            required=True,
        ),
        op_label=_string(
            mapping["op_label"],
            "resolver_source.op_label",
            required=True,
        ),
        target_text=_string(
            mapping["target_text"],
            "resolver_source.target_text",
            required=True,
        ),
        target_path=target_path,
        binding_status=cast("ResolverBindingStatus", status),
        policy_id="fi.section_ladder.v0",
        rung_id="scoped_find",
    )
    if binding.binding_id != binding_id_for(
        op_label=binding.op_label,
        target_text=binding.target_text,
        rung_id=binding.rung_id,
        target_path=binding.target_path,
    ):
        raise ValueError("resolver binding identity is stale")
    if binding.binding_id != subject.resolver_binding_id:
        raise ValueError("resolver binding differs from the execution subject")
    if canonical_json_bytes(_resolver_projection(binding)) != canonical_json_bytes(
        cast("JsonValue", mapping)
    ):
        raise ValueError("resolver source differs from its typed reconstruction")
    return capture_resolver_binding_account_record(
        ResolverBindingAccountRecord(
            member_ordinal=subject.member_ordinal,
            subject_leaf_hash=subject.member_leaf_hash,
            binding=binding,
        )
    )


def _decode_execution_contract(value: object) -> ExecutionContract:
    if value != _EXPECTED_CONTRACT:
        raise ValueError("execution contract is outside the exact pilot profile")
    return ExecutionContract(
        occupancy=OccupancyPolicy(
            primary_expected_from=frozenset({OccupancyClass.SUBSTANTIVE}),
            allowed_from=frozenset(
                {OccupancyClass.SUBSTANTIVE, OccupancyClass.TOMBSTONE}
            ),
            result=OccupancyClass.SUBSTANTIVE,
        ),
        coverage=CoverageMode.EXACT,
    )


def _decode_legal_operation(value: object) -> LegalOperation:
    mapping = _mapping(value, _LEGAL_OPERATION_KEYS, "legal_operation")
    if (
        mapping["action"] != StructuralAction.REPLACE.value
        or mapping["sequence"] != 0
        or mapping["anchor"] is not None
        or mapping["destination"] is not None
        or mapping["execution_authorization"] is not None
        or mapping["group_id"] is not None
        or mapping["move_destination"] is not None
        or mapping["scope_confidence"] is not None
        or mapping["target_version_dependency"] is not None
        or mapping["text_split"] is not None
        or mapping["parameter_update"] is not None
        or mapping["insert_order"] is not None
        or mapping["range_migration"] is not None
        or mapping["text_patch"] is not None
        or mapping["applicability"] != []
        or mapping["provenance_tags"] != []
    ):
        raise ValueError("legal operation is outside the exact pilot profile")
    target = _decode_address(mapping["target"], "legal_operation.target")
    if target.path != _LEGAL_TARGET_PATH or target.special is not None:
        raise ValueError("legal operation has the wrong exact target")
    payload = _decode_ir_node(mapping["payload"], "legal_operation.payload")
    if payload.kind is not IRNodeKind.SECTION or payload.label != "2":
        raise ValueError("legal operation payload is not section 2")
    source = _decode_operation_source(mapping["source"])
    witness_value = mapping["parse_witness"]
    if type(witness_value) is not dict:
        raise TypeError("legal_operation.parse_witness must be exactly an object")
    witness = parse_witness_from_dict(
        cast("ParseWitnessProjection", witness_value)
    )
    operation = LegalOperation(
        op_id=_string(
            mapping["op_id"],
            "legal_operation.op_id",
            required=True,
        ),
        sequence=0,
        action=StructuralAction.REPLACE,
        target=target,
        payload=payload,
        source=source,
        witness_rule_id=_string(
            mapping["witness_rule_id"],
            "legal_operation.witness_rule_id",
            required=True,
        ),
        parse_witness=witness,
        raw_text=_string(
            mapping["raw_text"],
            "legal_operation.raw_text",
            required=False,
        ),
        snapshot_ownership=_string(
            mapping["snapshot_ownership"],
            "legal_operation.snapshot_ownership",
            required=True,
        ),
    )
    if canonical_json_bytes(fi_composite_operation_projection(operation).selected_projection) != (
        canonical_json_bytes(cast("JsonValue", mapping))
    ):
        raise ValueError("legal operation differs from its typed reconstruction")
    return operation


def _decode_operation_source(value: object) -> OperationSource:
    mapping = _mapping(value, _SOURCE_KEYS, "legal_operation.source")
    if (
        mapping["statute_id"] != FI_DRAFT_AMENDING_WORK_ID
        or mapping["expiry_chain"] != []
        or mapping["source_anchor"] is not None
        or mapping["expected_apply_count"] != 1
    ):
        raise ValueError("operation source is outside the exact pilot profile")
    return OperationSource(
        statute_id=FI_DRAFT_AMENDING_WORK_ID,
        title=_string(
            mapping["title"],
            "legal_operation.source.title",
            required=True,
        ),
        enacted=_string(
            mapping["enacted"],
            "legal_operation.source.enacted",
            required=True,
        ),
        effective=_string(
            mapping["effective"],
            "legal_operation.source.effective",
            required=True,
        ),
        expires=_string(
            mapping["expires"],
            "legal_operation.source.expires",
            required=False,
        ),
        expires_original=_string(
            mapping["expires_original"],
            "legal_operation.source.expires_original",
            required=False,
        ),
        raw_text=_string(
            mapping["raw_text"],
            "legal_operation.source.raw_text",
            required=True,
        ),
        corrected_by=_string(
            mapping["corrected_by"],
            "legal_operation.source.corrected_by",
            required=False,
        ),
        commencement_source=_string(
            mapping["commencement_source"],
            "legal_operation.source.commencement_source",
            required=False,
        ),
        commencement_title=_string(
            mapping["commencement_title"],
            "legal_operation.source.commencement_title",
            required=False,
        ),
        authority_layer=cast(
            "AuthorityLayer",
            _string(
                mapping["authority_layer"],
                "legal_operation.source.authority_layer",
                required=True,
            ),
        ),
        legal_status=cast(
            "LegalStatus",
            _string(
                mapping["legal_status"],
                "legal_operation.source.legal_status",
                required=True,
            ),
        ),
        branch_id=_string(
            mapping["branch_id"],
            "legal_operation.source.branch_id",
            required=False,
        ),
        scenario_id=_string(
            mapping["scenario_id"],
            "legal_operation.source.scenario_id",
            required=False,
        ),
        expected_apply_count=1,
    )


def _decode_address(value: object, path: str) -> LegalAddress:
    mapping = _mapping(value, _ADDRESS_KEYS, path)
    ordinal_values = _list(mapping["ordinals"], f"{path}.ordinals")
    ordinals: list[tuple[int, int]] = []
    for index, item in enumerate(ordinal_values):
        pair = _list(item, f"{path}.ordinals[{index}]")
        if len(pair) != 2:
            raise ValueError(f"{path}.ordinals[{index}] is not an integer pair")
        ordinals.append(
            (
                _integer(pair[0], f"{path}.ordinals[{index}][0]", minimum=0),
                _integer(pair[1], f"{path}.ordinals[{index}][1]", minimum=1),
            )
        )
    if mapping["special"] is not None or mapping["root"] is not None:
        raise ValueError(f"{path} carries unsupported facet/root semantics")
    return LegalAddress(
        path=_path(mapping["path"], f"{path}.path"),
        ordinals=tuple(ordinals),
    )


def _decode_ir_node(value: object, path: str) -> IRNode:
    if type(value) is not dict:
        raise TypeError(f"{path} must be exactly an object")
    node = irnode_from_dict(cast("dict[str, object]", value))
    if canonical_json_bytes(node.to_jsonable_dict()) != canonical_json_bytes(
        cast("JsonValue", value)
    ):
        raise ValueError(f"{path} differs from its typed reconstruction")
    return node


def _validate_closed_bindings_and_derive_finding(
    *,
    closed_projection: JsonValue,
    subject: _SubjectFacts,
    legal_operation: LegalOperation,
    reconstructed_payload: ImmutableIRStateSnapshot,
) -> Finding:
    operation = _mapping_unknown(closed_projection, "closed operation")
    identity = _mapping_unknown(
        operation.get("operation_identity"),
        "closed operation operation_identity",
    )
    action = _mapping_unknown(
        operation.get("execution_action"),
        "closed operation execution_action",
    )
    target = _mapping_unknown(
        operation.get("resolved_target"),
        "closed operation resolved_target",
    )
    boundary = _mapping_unknown(
        operation.get("mutation_boundary_binding"),
        "closed operation mutation_boundary_binding",
    )
    source_slice = _mapping_unknown(
        operation.get("source_execution_slice"),
        "closed operation source_execution_slice",
    )
    provenance = _mapping_unknown(
        operation.get("execution_provenance"),
        "closed operation execution_provenance",
    )
    resolved_target = _decode_address(
        target.get("address"),
        "closed operation resolved_target.address",
    )
    op_type = _string(
        action.get("action"),
        "closed operation execution_action.action",
        required=True,
    )
    target_kind = _string(
        target.get("target_unit_kind"),
        "closed operation resolved_target.target_unit_kind",
        required=True,
    )
    source_statute = _string(
        source_slice.get("source_statute"),
        "closed operation source_execution_slice.source_statute",
        required=True,
    )
    legal_projection_hash = fi_composite_operation_projection(
        legal_operation
    ).selected_hash
    if (
        identity.get("op_id") != subject.operation_id
        or identity.get("amendment_op_id") != subject.operation_id
        or identity.get("legal_operation_id") != subject.operation_id
        or legal_operation.op_id != subject.operation_id
        or boundary.get("legal_operation_projection_hash")
        != legal_projection_hash
        or op_type != "REPLACE"
        or target_kind != "section"
        or target.get("effective_special_mode") is not None
        or resolved_target != legal_operation.target
        or source_statute != FI_DRAFT_AMENDING_WORK_ID
        or legal_operation.source is None
        or legal_operation.source.statute_id != source_statute
        or operation.get("scope_confidence") is not None
        or provenance != {"variant": "none"}
        or ImmutableIRStateSnapshot(
            exclusively_owned_root=cast(IRNode, legal_operation.payload)
        ).snapshot_root
        != reconstructed_payload.snapshot_root
    ):
        raise ValueError(
            "closed operation, subject, legal operation, or payload contradict"
        )
    finding = scope_confidence_totality_finding_from_facts(
        ScopeConfidenceTotalityFacts(
            scope_confidence_present=False,
            provenance=ScopeGapProvenance(
                producer_family=SCOPE_GAP_PRODUCER_GRAMMAR_NO_RECOVERY,
                frontend_path="grammar",
                scope_source=SCOPE_GAP_SOURCE_ABSENT,
            ),
            op_id=subject.operation_id,
            op_type=op_type,
            target_unit_kind=target_kind,
            target_norm=resolved_target.path[-1][1],
            source_statute=source_statute,
            legal_operation_present=True,
            canonical_operation_id=legal_operation.op_id,
            bound_source_statute=legal_operation.source.statute_id,
            canonical_target=legal_operation.target,
            resolved_target=resolved_target,
        )
    )
    if finding is None:
        raise ValueError("closed scope-confidence facts produced no finding")
    return finding


def _reconstruct_account(primitives: _DecodedPrimitives) -> _TransitionAccountRC0:
    subject = primitives.subject
    before_tree = primitives.before_state.to_ir_node()
    after_tree = primitives.after_state.to_ir_node()
    target_before = resolve_required(before_tree, _RESOLVER_TARGET_PATH)
    target_after = resolve_required(after_tree, _RESOLVER_TARGET_PATH)
    subject_record = ClosedOperationSubjectRecord(
        member_ordinal=subject.member_ordinal,
        member_leaf_hash=subject.member_leaf_hash,
        candidate_claim_id=subject.candidate_claim_id,
        candidate_id=subject.candidate_id,
        op_id_trace=subject.operation_id,
        resolver_binding_id=subject.resolver_binding_id,
    )
    receipt_key = receipt_address_string(_LEGAL_TARGET_PATH)
    receipt = WriteReceipt(
        op_id=subject.operation_id,
        helper=_RECEIPT_HELPER,
        action=StructuralAction.REPLACE.value,
        bound_target_path=_LEGAL_TARGET_PATH,
        landed_primary_path=_LEGAL_TARGET_PATH,
        replaced_paths=(_LEGAL_TARGET_PATH,),
        pre_hashes={receipt_key: structural_subtree_hash(target_before)},
        post_hashes={receipt_key: structural_subtree_hash(target_after)},
        divergence_kind=DivergenceKind.EXACT_MATCH,
        source_anchor=None,
    )
    receipt_record = WriteReceiptAccountRecord(
        member_ordinal=subject.member_ordinal,
        receipt_ordinal=0,
        subject_leaf_hash=subject.member_leaf_hash,
        receipt=receipt,
    )
    strip_root_prefix = fi_mutation_boundary_strip_prefix_for_ir_diff(
        before_tree,
        after_tree,
    )
    audit = build_observed_write_audit(
        before_tree,
        after_tree,
        receipt,
        strip_root_prefix=strip_root_prefix,
    )
    if audit.audit_status != "clean":
        raise ValueError("fresh observed-write audit is not clean")
    audit_record = ObservedWriteAuditAccountRecord(
        member_ordinal=subject.member_ordinal,
        receipt_ordinal=0,
        subject_leaf_hash=subject.member_leaf_hash,
        audit=audit,
    )
    operation_projection_hash = fi_composite_operation_projection(
        primitives.legal_operation
    ).selected_hash
    boundary_proof = build_per_op_transition_boundary_proof(
        before=before_tree,
        after=after_tree,
        before_state_root=primitives.before_state.snapshot_root,
        after_state_root=primitives.after_state.snapshot_root,
        operation=primitives.legal_operation,
        operation_id=primitives.legal_operation.op_id,
        operation_projection_hash=operation_projection_hash,
        jurisdiction=subject.jurisdiction,
        strip_root_prefix=strip_root_prefix,
    )
    if boundary_proof.boundary_proof_status != "proved":
        raise ValueError("fresh mutation-boundary proof is not proved")
    boundary_record = MutationBoundaryProofAccountRecord(
        member_ordinal=subject.member_ordinal,
        apply_sequence_ordinal=0,
        subject_leaf_hash=subject.member_leaf_hash,
        proof=boundary_proof,
    )
    observed_occupancy = observe_fi_section_occupancy(
        ReplayState(ir=primitives.before_state.to_ir_node()),
        _RESOLVER_TARGET_PATH,
    )
    resulting_occupancy = validate_transition(
        OccupancyAction.REPLACE,
        observed_occupancy,
    )
    contract = primitives.execution_contract
    if (
        observed_occupancy not in contract.occupancy.allowed_from
        or resulting_occupancy is not contract.occupancy.result
    ):
        raise ValueError("live occupancy contradicts the execution contract")
    slot_identity = occupancy_slot_identity_for_resolver_path(
        _RESOLVER_TARGET_PATH
    )
    occupancy_record = OccupancyProofRecord(
        member_ordinal=subject.member_ordinal,
        subject_leaf_hash=subject.member_leaf_hash,
        slot_identity=slot_identity,
        observed_before=SlotState(
            identity=slot_identity,
            occupancy=observed_occupancy,
        ),
        intended_action=OccupancyAction.REPLACE,
        contract=contract,
        validated_transition=OccupancyTransition(
            from_state=observed_occupancy,
            to_state=resulting_occupancy,
            action=OccupancyAction.REPLACE,
        ),
        disposition=ProofCheckStatus.CLEAN,
        reason_code=_OCCUPANCY_REASON_CODE,
    )
    accepted = AcceptedAccountItem(
        member_ordinal=subject.member_ordinal,
        subject_leaf_hash=subject.member_leaf_hash,
    )
    coverage = CoverageCertificate(
        unit=_COVERAGE_UNIT,
        total=1,
        owned=1,
        benign=0,
        residual=0,
        violation=0,
        totality_claimed=True,
    )
    account = _build_transition_account_rc0_from_reconstructed_lanes(
        _ReconstructedTransitionAccountLanesRC0(
            execution_subject_root=subject.execution_subject_root,
            transition_context_root=primitives.transition_context_root,
            before_state_root=primitives.before_state.snapshot_root,
            after_state_root=primitives.after_state.snapshot_root,
            closed_operation_subjects=(subject_record,),
            resolver_bindings=(primitives.resolver_record,),
            write_receipts=(receipt_record,),
            observed_write_audits=(audit_record,),
            mutation_boundary_proofs=(boundary_record,),
            occupancy_proofs=(occupancy_record,),
            migrations=(),
            findings=(primitives.scope_confidence_finding,),
            accepted_items=(accepted,),
            rejected_items=(),
            residuals=(),
            coverage=coverage,
            authorized_noops=(),
        )
    )
    if account.recompute_root() != account.transition_account_root:
        raise ValueError("fresh reconstructed account carries a stale root")
    return account


def _mapping(
    value: object,
    expected_keys: frozenset[str],
    path: str,
) -> dict[str, object]:
    mapping = _mapping_unknown(value, path)
    actual = frozenset(mapping)
    if actual != expected_keys:
        raise ValueError(
            f"{path} has missing fields {sorted(expected_keys - actual)} "
            f"or unknown fields {sorted(actual - expected_keys)}"
        )
    return mapping


def _mapping_unknown(value: object, path: str) -> dict[str, object]:
    if type(value) is not dict:
        raise TypeError(f"{path} must be exactly an object")
    return cast("dict[str, object]", value)


def _list(value: object, path: str) -> list[object]:
    if type(value) is not list:
        raise TypeError(f"{path} must be exactly an array")
    return cast("list[object]", value)


def _string(value: object, path: str, *, required: bool) -> str:
    if type(value) is not str:
        raise TypeError(f"{path} must be exactly string")
    if value != value.strip() or value != nfc(value) or (required and not value):
        raise ValueError(f"{path} must be canonical NFC text")
    return value


def _integer(value: object, path: str, *, minimum: int) -> int:
    if type(value) is not int or value < minimum:
        raise ValueError(f"{path} must be an exact integer >= {minimum}")
    return value


def _path(value: object, path: str) -> tuple[tuple[str, str], ...]:
    values = _list(value, path)
    result: list[tuple[str, str]] = []
    for index, item in enumerate(values):
        pair = _list(item, f"{path}[{index}]")
        if len(pair) != 2:
            raise ValueError(f"{path}[{index}] must contain exactly two strings")
        result.append(
            (
                _string(pair[0], f"{path}[{index}][0]", required=True),
                _string(pair[1], f"{path}[{index}][1]", required=False),
            )
        )
    if not result:
        raise ValueError(f"{path} must not be empty")
    return tuple(result)
