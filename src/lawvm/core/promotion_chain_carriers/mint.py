"""Pure dossier verifier and execution-permit minter; no replay/apply imports."""

from enum import StrEnum

from typing import TypeVar

from .dossier import PromotionDossier, validate_first_link_bindings, _CARRIER_RECONSTRUCTION_FAILURES
from .evidence import AdjudicationDecision, AuthorizationAssessment, DryRunTransitionProof
from .hashing import (
    JsonValue,
    _require_enum,
    canonical_json_hash,
)
from .permit import (
    PermitMintResult,
    _dependency_dicts,
    _rejected,
)
from .types import (
    _PERMIT_ELIGIBLE_ADJUDICATION_STATUSES,
    AdjudicationStatus,
    AssessmentStatus,
    DependencyHead,
    DependencyStatus,
    DeterminismStatus,
    DryRunStatus,
    PermitConsumptionSemantics,
    PermitMintRejectionCode,
    PromotionResidual,
    ProofCheckStatus,
)

T = TypeVar("T")

def _public_dossier_shape_mismatch(dossier: PromotionDossier) -> str:
    """Return the first malformed public carrier path without dispatching values."""

    def _check_string_fields(path: str, pairs: tuple[tuple[str, str], ...]) -> str:
        for name, value in pairs:
            if type(value) is not str:
                return f"{path}.{name}"
        return ""

    def _string_tuple(path: str, value: JsonValue) -> str:
        if type(value) is not tuple:
            return path
        for index, item in enumerate(value):
            if type(item) is not str:
                return f"{path}[{index}]"
        return ""

    def _registered(value: JsonValue, enum_type: type[StrEnum]) -> bool:
        if type(value) is not enum_type:
            return False
        raw_value = value._value_
        return type(raw_value) is str and enum_type._value2member_map_.get(raw_value) is value

    def _dependency(path: str, value: JsonValue) -> str:
        if type(value) is not DependencyHead:
            return path
        bad = _check_string_fields(
            path,
            (
                ("dependency_id", value.dependency_id),
                ("head_hash", value.head_hash),
                ("superseded_by_head", value.superseded_by_head),
            ),
        )
        if bad:
            return bad
        if not _registered(value.dependency_status, DependencyStatus):
            return f"{path}.dependency_status"
        return ""

    bad = _check_string_fields(
        "promotion_dossier",
        (
            ("policy_id", dossier.policy_id),
            ("profile_id", dossier.profile_id),
            ("policy_profile_fingerprint", dossier.policy_profile_fingerprint),
            ("checker_id", dossier.checker_id),
            ("code_id", dossier.code_id),
            ("authority_regime", dossier.authority_regime),
            ("jurisdiction", dossier.jurisdiction),
            ("source_witness_set_id", dossier.source_witness_set_id),
            ("candidate_set_id", dossier.candidate_set_id),
            ("candidate_claim_id", dossier.candidate_claim_id),
            ("assessment_id", dossier.assessment_id),
            ("dry_run_proof_id", dossier.dry_run_proof_id),
            ("adjudication_decision_id", dossier.adjudication_decision_id),
            ("promotion_dossier_root", dossier.promotion_dossier_root),
        ),
    )
    if bad:
        return bad
    bad = _string_tuple("promotion_dossier.finding_ids", dossier.finding_ids)
    if bad:
        return bad
    if type(dossier.allowed_adjudication_statuses) is not tuple:
        return "promotion_dossier.allowed_adjudication_statuses"
    for index, status in enumerate(dossier.allowed_adjudication_statuses):
        if not _registered(status, AdjudicationStatus):
            return f"promotion_dossier.allowed_adjudication_statuses[{index}]"
    if type(dossier.dependencies) is not tuple:
        return "promotion_dossier.dependencies"
    for index, item in enumerate(dossier.dependencies):
        bad = _dependency(f"promotion_dossier.dependencies[{index}]", item)
        if bad:
            return bad

    assessment = dossier.authorization_assessment
    if assessment is not None:
        if type(assessment) is not AuthorizationAssessment:
            return "promotion_dossier.authorization_assessment"
        bad = _check_string_fields(
            "authorization_assessment",
            (
                ("candidate_claim_id", assessment.candidate_claim_id),
                ("policy_id", assessment.policy_id),
                ("profile_id", assessment.profile_id),
                ("policy_profile_fingerprint", assessment.policy_profile_fingerprint),
                ("strict_disposition", assessment.strict_disposition),
                ("permissive_disposition", assessment.permissive_disposition),
                ("safe_default", assessment.safe_default),
                ("evidence_bundle_root", assessment.evidence_bundle_root),
                ("assessment_id", assessment.assessment_id),
            ),
        )
        if bad:
            return bad
        if not _registered(assessment.authorization_status, AssessmentStatus):
            return "authorization_assessment.authorization_status"
        for path_suffix, tuple_value in (
            ("satisfied_clauses", assessment.satisfied_clauses),
            ("unsatisfied_clauses", assessment.unsatisfied_clauses),
            ("forbidden_proof_clauses", assessment.forbidden_proof_clauses),
            ("forbidden_shortcuts", assessment.forbidden_shortcuts),
        ):
            bad = _string_tuple(f"authorization_assessment.{path_suffix}", tuple_value)
            if bad:
                return bad

    proof = dossier.dry_run_transition_proof
    if proof is not None:
        if type(proof) is not DryRunTransitionProof:
            return "promotion_dossier.dry_run_transition_proof"
        bad = _check_string_fields(
            "dry_run_transition_proof",
            (
                ("candidate_claim_id", proof.candidate_claim_id),
                ("assessment_id", proof.assessment_id),
                ("policy_id", proof.policy_id),
                ("profile_id", proof.profile_id),
                ("policy_profile_fingerprint", proof.policy_profile_fingerprint),
                ("before_state_root", proof.before_state_root),
                ("after_state_root", proof.after_state_root),
                ("resolver_binding", proof.resolver_binding),
                ("candidate_resolution_proof_root", proof.candidate_resolution_proof_root),
                ("observed_write_audit_root", proof.observed_write_audit_root),
                ("deterministic_runner_id", proof.deterministic_runner_id),
                ("determinism_proof_root", proof.determinism_proof_root),
                ("predicted_receipt_set_root", proof.predicted_receipt_set_root),
                ("dry_run_proof_id", proof.dry_run_proof_id),
            ),
        )
        if bad:
            return bad
        for path_suffix, tuple_value in (
            ("predicted_write_receipt_ids", proof.predicted_write_receipt_ids),
            ("predicted_migration_ids", proof.predicted_migration_ids),
            ("predicted_finding_ids", proof.predicted_finding_ids),
            ("rejected_item_ids", proof.rejected_item_ids),
        ):
            bad = _string_tuple(f"dry_run_transition_proof.{path_suffix}", tuple_value)
            if bad:
                return bad
        for path_suffix, enum_value, enum_type in (
            ("mutation_boundary_status", proof.mutation_boundary_status, ProofCheckStatus),
            ("occupancy_status", proof.occupancy_status, ProofCheckStatus),
            ("conservation_status", proof.conservation_status, ProofCheckStatus),
            ("determinism_status", proof.determinism_status, DeterminismStatus),
            ("phase_status", proof.phase_status, DryRunStatus),
        ):
            if not _registered(enum_value, enum_type):
                return f"dry_run_transition_proof.{path_suffix}"
        if type(proof.determinism_execution_count) is not int:
            return "dry_run_transition_proof.determinism_execution_count"
        if type(proof.checker_equivalent_proof) is not bool:
            return "dry_run_transition_proof.checker_equivalent_proof"

    decision = dossier.adjudication_decision
    if decision is not None:
        if type(decision) is not AdjudicationDecision:
            return "promotion_dossier.adjudication_decision"
        bad = _check_string_fields(
            "adjudication_decision",
            (
                ("candidate_claim_id", decision.candidate_claim_id),
                ("dry_run_proof_id", decision.dry_run_proof_id),
                ("policy_id", decision.policy_id),
                ("authority_regime", decision.authority_regime),
                ("adjudicator_id", decision.adjudicator_id),
                ("protocol_id", decision.protocol_id),
                ("adjudication_decision_id", decision.adjudication_decision_id),
            ),
        )
        if bad:
            return bad
        if not _registered(decision.resolution_status, AdjudicationStatus):
            return "adjudication_decision.resolution_status"
        for path_suffix, tuple_value in (
            ("comparison_manifestation_ids", decision.comparison_manifestation_ids),
            ("finding_ids", decision.finding_ids),
        ):
            bad = _string_tuple(f"adjudication_decision.{path_suffix}", tuple_value)
            if bad:
                return bad
        if type(decision.dependency_heads) is not tuple:
            return "adjudication_decision.dependency_heads"
        for index, item in enumerate(decision.dependency_heads):
            bad = _dependency(f"adjudication_decision.dependency_heads[{index}]", item)
            if bad:
                return bad
    return ""


def _is_public_runtime_type_mismatch(path: str) -> bool:
    if path in (
        "promotion_dossier.authorization_assessment",
        "promotion_dossier.dry_run_transition_proof",
        "promotion_dossier.adjudication_decision",
    ):
        return True
    if path.endswith(
        (
            ".authorization_status",
            ".mutation_boundary_status",
            ".occupancy_status",
            ".conservation_status",
            ".determinism_status",
            ".phase_status",
            ".resolution_status",
            ".dependency_status",
        )
    ):
        return True
    if path.startswith("promotion_dossier.allowed_adjudication_statuses["):
        return True
    return (
        path.startswith("promotion_dossier.dependencies[") or path.startswith("adjudication_decision.dependency_heads[")
    ) and path.endswith("]")


def mint_execution_permit(
    dossier: PromotionDossier,
    *,
    issued_at: str,
    expires_at: str = "",
    consumption_semantics: PermitConsumptionSemantics = (PermitConsumptionSemantics.SINGLE_USE),
) -> PermitMintResult:
    """Typed-total public boundary for the rejection-only structural minter."""

    if type(dossier) is not PromotionDossier:
        if isinstance(dossier, PromotionDossier):
            return _rejected(
                PermitMintRejectionCode.CARRIER_RUNTIME_TYPE_MISMATCH,
                "promotion dossier must have its exact registered runtime type",
                carrier="promotion_dossier",
                expected=PromotionDossier.__name__,
                actual="non_exact_promotion_dossier_type",
            )
        raise TypeError("dossier must be PromotionDossier")
    if type(consumption_semantics) is not PermitConsumptionSemantics:
        return _rejected(
            PermitMintRejectionCode.CARRIER_FIELD_INVALID,
            "consumption semantics must be an exact registered enum member",
            carrier="consumption_semantics",
            expected="registered_PermitConsumptionSemantics",
            actual="unregistered_enum_member",
        )
    try:
        raw_consumption_semantics = consumption_semantics._value_
    except AttributeError:
        raw_consumption_semantics = None
    if (
        type(raw_consumption_semantics) is not str
        or PermitConsumptionSemantics._value2member_map_.get(raw_consumption_semantics) is not consumption_semantics
    ):
        return _rejected(
            PermitMintRejectionCode.CARRIER_FIELD_INVALID,
            "consumption semantics must be an exact registered enum member",
            carrier="consumption_semantics",
            expected="registered_PermitConsumptionSemantics",
            actual="unregistered_enum_member",
        )
    try:
        malformed_path = _public_dossier_shape_mismatch(dossier)
        if malformed_path:
            return _rejected(
                PermitMintRejectionCode.CARRIER_RUNTIME_TYPE_MISMATCH
                if _is_public_runtime_type_mismatch(malformed_path)
                else PermitMintRejectionCode.CARRIER_FIELD_INVALID,
                "promotion dossier graph violates its exact public carrier shape",
                carrier=malformed_path,
                expected="exact_registered_carrier_field",
                actual="malformed_carrier_field",
            )
        residuals = dossier.residuals
        if type(residuals) is not tuple:
            return _rejected(
                PermitMintRejectionCode.CARRIER_FIELD_INVALID,
                "dossier residual container must be an exact tuple",
                carrier="promotion_dossier.residuals",
                expected="tuple",
                actual="unexpected_runtime_type",
            )
        for index, residual in enumerate(residuals):
            if type(residual) is not PromotionResidual:
                return _rejected(
                    PermitMintRejectionCode.CARRIER_FIELD_INVALID,
                    "dossier residual must have its exact registered runtime type",
                    carrier=f"promotion_dossier.residuals[{index}]",
                    expected=PromotionResidual.__name__,
                    actual="unexpected_runtime_type",
                )
            for field_name, value, exact_type in (
                ("code", residual.code, str),
                ("blocking", residual.blocking, bool),
                ("open", residual.open, bool),
                ("subject_id", residual.subject_id, str),
                ("detail_hash", residual.detail_hash, str),
                ("residual_id", residual.residual_id, str),
            ):
                if type(value) is not exact_type:
                    return _rejected(
                        PermitMintRejectionCode.CARRIER_FIELD_INVALID,
                        "dossier residual scalar must have its exact runtime type",
                        carrier=(f"promotion_dossier.residuals[{index}].{field_name}"),
                        expected=exact_type.__name__,
                        actual="unexpected_runtime_type",
                    )
        return _mint_execution_permit_unchecked(
            dossier,
            issued_at=issued_at,
            expires_at=expires_at,
            consumption_semantics=consumption_semantics,
        )
    except _CARRIER_RECONSTRUCTION_FAILURES:  # lawvm-failloud: malformed public dossier becomes CARRIER_FIELD_INVALID
        # Named malformed-carrier boundary: an exact carrier can be corrupted
        # after construction. Never render the exception or hostile field.
        return _rejected(
            PermitMintRejectionCode.CARRIER_FIELD_INVALID,
            "promotion dossier graph could not be validated",
            carrier="promotion_dossier",
            expected="closed_reconstructable_carrier_graph",
            actual="malformed_carrier_graph",
        )


def _mint_execution_permit_unchecked(
    dossier: PromotionDossier,
    *,
    issued_at: str,
    expires_at: str = "",
    consumption_semantics: PermitConsumptionSemantics = (PermitConsumptionSemantics.SINGLE_USE),
) -> PermitMintResult:
    """Run the full structural dossier check chain; REJECTION-ONLY for now.

    The minter is total: it returns ``PermitMintResult`` for every typed dossier
    and never ``None``.  It performs no apply/replay call and publishes no state.

    It runs every structural/binding/conservation check in order (so a caller can
    see EXACTLY which link is incomplete), but it does NOT currently mint a permit:
    producer self-verification is not independent verification, so until an
    independent ``PROMOTION_VERIFIER_V0`` over the closed transition-account
    vocabulary exists, a structurally-complete dossier returns a typed
    ``VERIFIER_ABSENT`` rejection rather than an :class:`ExecutionPermit` (sol
    dup-fork adjudication 2026-07-16 §3; normative rule §7). The four-root/no-status
    permit redesign and the verifier land next in the consolidation.
    """

    _require_enum(
        consumption_semantics,
        PermitConsumptionSemantics,
        "consumption_semantics",
    )

    missing = dossier.missing_carriers()
    if missing:
        return _rejected(
            PermitMintRejectionCode.MISSING_CARRIER,
            "promotion dossier is missing one or more required carriers",
            carrier=",".join(missing),
            expected="source_witness_set,candidate_set,candidate_claim,authorization_assessment,dry_run_transition_proof,adjudication_decision",
            actual=",".join(dossier._present_carriers()),
        )

    source_witness_set = dossier.source_witness_set
    candidate_set = dossier.candidate_set
    claim = dossier.candidate_claim
    assessment = dossier.authorization_assessment
    proof = dossier.dry_run_transition_proof
    decision = dossier.adjudication_decision
    if (
        source_witness_set is None
        or candidate_set is None
        or claim is None
        or assessment is None
        or proof is None
        or decision is None
    ):
        raise AssertionError("dossier missing-carrier check failed to narrow carriers")

    for carrier_name, carrier, exact_type in (
        ("authorization_assessment", assessment, AuthorizationAssessment),
        ("dry_run_transition_proof", proof, DryRunTransitionProof),
        ("adjudication_decision", decision, AdjudicationDecision),
    ):
        if type(carrier) is not exact_type:
            return _rejected(
                PermitMintRejectionCode.CARRIER_RUNTIME_TYPE_MISMATCH,
                "promotion carrier must have its exact registered runtime type",
                carrier=carrier_name,
                expected=exact_type.__name__,
                actual=type(carrier).__name__,
            )
    sequence_fields = (
        ("allowed_adjudication_statuses", dossier.allowed_adjudication_statuses),
        ("dependencies", dossier.dependencies),
        ("residuals", dossier.residuals),
        ("finding_ids", dossier.finding_ids),
        ("adjudication_decision.dependency_heads", decision.dependency_heads),
        ("adjudication_decision.finding_ids", decision.finding_ids),
        ("dry_run_transition_proof.predicted_finding_ids", proof.predicted_finding_ids),
    )
    for field_name, value in sequence_fields:
        if type(value) is not tuple:
            return _rejected(
                PermitMintRejectionCode.CARRIER_FIELD_INVALID
                if field_name == "residuals"
                else PermitMintRejectionCode.CARRIER_RUNTIME_TYPE_MISMATCH,
                "promotion carrier sequence must be an exact tuple",
                carrier=field_name,
                expected="tuple",
                actual=type(value).__name__,
            )
    for index, finding_id in enumerate(dossier.finding_ids):
        if type(finding_id) is not str:
            return _rejected(
                PermitMintRejectionCode.CARRIER_FIELD_INVALID,
                "dossier finding id must be an exact string",
                carrier=f"finding_ids[{index}]",
                expected="str",
                actual=type(finding_id).__name__,
            )
    if len(dossier.finding_ids) != len(set(dossier.finding_ids)):
        return _rejected(
            PermitMintRejectionCode.CARRIER_FIELD_INVALID,
            "dossier finding ids must be normalized and unique",
            carrier="finding_ids",
            expected="unique_finding_ids",
            actual="duplicate_finding_id",
        )
    enum_fields = (
        (
            "authorization_assessment.authorization_status",
            assessment.authorization_status,
            AssessmentStatus,
        ),
        ("dry_run_transition_proof.phase_status", proof.phase_status, DryRunStatus),
        (
            "dry_run_transition_proof.mutation_boundary_status",
            proof.mutation_boundary_status,
            ProofCheckStatus,
        ),
        (
            "dry_run_transition_proof.occupancy_status",
            proof.occupancy_status,
            ProofCheckStatus,
        ),
        (
            "dry_run_transition_proof.conservation_status",
            proof.conservation_status,
            ProofCheckStatus,
        ),
        (
            "dry_run_transition_proof.determinism_status",
            proof.determinism_status,
            DeterminismStatus,
        ),
        (
            "adjudication_decision.resolution_status",
            decision.resolution_status,
            AdjudicationStatus,
        ),
    )
    for field_name, value, exact_type in enum_fields:
        if type(value) is not exact_type:
            return _rejected(
                PermitMintRejectionCode.CARRIER_RUNTIME_TYPE_MISMATCH,
                "promotion status must use its registered enum",
                carrier=field_name,
                expected=exact_type.__name__,
                actual=type(value).__name__,
            )
    for index, status in enumerate(dossier.allowed_adjudication_statuses):
        if type(status) is not AdjudicationStatus:
            return _rejected(
                PermitMintRejectionCode.CARRIER_RUNTIME_TYPE_MISMATCH,
                "allowed adjudication status must use the registered enum",
                carrier=f"allowed_adjudication_statuses[{index}]",
                expected=AdjudicationStatus.__name__,
                actual=type(status).__name__,
            )
    if len(dossier.allowed_adjudication_statuses) != len(set(dossier.allowed_adjudication_statuses)):
        return _rejected(
            PermitMintRejectionCode.CARRIER_FIELD_INVALID,
            "allowed adjudication statuses must be unique",
            carrier="allowed_adjudication_statuses",
            expected="unique_registered_statuses",
            actual="duplicate_status",
        )
    typed_dependency_groups = (
        ("dependencies", dossier.dependencies),
        ("adjudication_decision.dependency_heads", decision.dependency_heads),
    )
    for group_name, dependencies in typed_dependency_groups:
        for index, dependency in enumerate(dependencies):
            if type(dependency) is not DependencyHead:
                return _rejected(
                    PermitMintRejectionCode.CARRIER_RUNTIME_TYPE_MISMATCH,
                    "dependency head must have its exact registered runtime type",
                    carrier=f"{group_name}[{index}]",
                    expected=DependencyHead.__name__,
                    actual=type(dependency).__name__,
                )
            if type(dependency.dependency_status) is not DependencyStatus:
                return _rejected(
                    PermitMintRejectionCode.CARRIER_RUNTIME_TYPE_MISMATCH,
                    "dependency status must use the registered dependency enum",
                    carrier=f"{group_name}[{index}].dependency_status",
                    expected=DependencyStatus.__name__,
                    actual=type(dependency.dependency_status).__name__,
                )
            for field_name, value in (
                ("dependency_id", dependency.dependency_id),
                ("head_hash", dependency.head_hash),
                ("superseded_by_head", dependency.superseded_by_head),
            ):
                if type(value) is not str:
                    return _rejected(
                        PermitMintRejectionCode.CARRIER_FIELD_INVALID,
                        "dependency scalar field must be an exact string",
                        carrier=f"{group_name}[{index}].{field_name}",
                        expected="str",
                        actual=type(value).__name__,
                    )
        dependency_ids = tuple(item.dependency_id for item in dependencies)
        if len(dependency_ids) != len(set(dependency_ids)):
            return _rejected(
                PermitMintRejectionCode.DEPENDENCY_MULTIPLICITY,
                "dependency sequence contains duplicate dependency ids",
                carrier=group_name,
                expected="unique_dependency_ids",
                actual=",".join(dependency_ids),
            )
    for index, residual in enumerate(dossier.residuals):
        if type(residual) is not PromotionResidual:
            return _rejected(
                PermitMintRejectionCode.CARRIER_FIELD_INVALID,
                "dossier residual must have its exact registered runtime type",
                carrier=f"residuals[{index}]",
                expected=PromotionResidual.__name__,
                actual=type(residual).__name__,
            )
        for field_name, exact_type, value in (
            ("code", str, residual.code),
            ("blocking", bool, residual.blocking),
            ("open", bool, residual.open),
            ("subject_id", str, residual.subject_id),
            ("detail_hash", str, residual.detail_hash),
            ("residual_id", str, residual.residual_id),
        ):
            if type(value) is not exact_type:
                return _rejected(
                    PermitMintRejectionCode.CARRIER_FIELD_INVALID,
                    "dossier residual scalar field has an invalid runtime shape",
                    carrier=f"residuals[{index}].{field_name}",
                    expected=exact_type.__name__,
                    actual=type(value).__name__,
                )
    dossier_residual_ids = tuple(residual.residual_id for residual in dossier.residuals)
    if len(dossier_residual_ids) != len(set(dossier_residual_ids)):
        return _rejected(
            PermitMintRejectionCode.DOSSIER_RESIDUAL_MULTIPLICITY,
            "promotion dossier contains duplicate residual ids",
            carrier="residuals",
            expected="unique_residual_ids",
            actual=",".join(dossier_residual_ids),
        )

    # Reconstruct the dossier after the precise type/multiplicity checks above.
    # This owns scalar normalization and canonical sequence order at the same
    # hostile-input boundary as the downstream carrier rebuild below.
    try:
        rebuilt_dossier = PromotionDossier(
            policy_id=dossier.policy_id,
            profile_id=dossier.profile_id,
            policy_profile_fingerprint=dossier.policy_profile_fingerprint,
            checker_id=dossier.checker_id,
            code_id=dossier.code_id,
            authority_regime=dossier.authority_regime,
            jurisdiction=dossier.jurisdiction,
            source_witness_set=dossier.source_witness_set,
            candidate_set=dossier.candidate_set,
            candidate_claim=dossier.candidate_claim,
            authorization_assessment=dossier.authorization_assessment,
            dry_run_transition_proof=dossier.dry_run_transition_proof,
            adjudication_decision=dossier.adjudication_decision,
            source_witness_set_id=dossier.source_witness_set_id,
            candidate_set_id=dossier.candidate_set_id,
            candidate_claim_id=dossier.candidate_claim_id,
            assessment_id=dossier.assessment_id,
            dry_run_proof_id=dossier.dry_run_proof_id,
            adjudication_decision_id=dossier.adjudication_decision_id,
            residuals=dossier.residuals,
            finding_ids=dossier.finding_ids,
            dependencies=dossier.dependencies,
            revocation_heads=dossier.revocation_heads,
            residual_dispositions=dossier.residual_dispositions,
            allowed_adjudication_statuses=dossier.allowed_adjudication_statuses,
        )
    except _CARRIER_RECONSTRUCTION_FAILURES:  # lawvm-failloud: dossier reconstruction failure becomes CARRIER_FIELD_INVALID
        return _rejected(
            PermitMintRejectionCode.CARRIER_FIELD_INVALID,
            "promotion dossier field does not satisfy its constructor contract",
            carrier="promotion_dossier",
            expected="constructor_normalized_typed_fields",
            actual="invalid_field",
        )
    if rebuilt_dossier != dossier:
        return _rejected(
            PermitMintRejectionCode.CARRIER_FIELD_INVALID,
            "promotion dossier is not in constructor-normalized form",
            carrier="promotion_dossier",
            expected="constructor_normalized_typed_fields",
            actual="non_normalized_field",
        )

    def _normalized_fields_match(original: T, rebuilt: T) -> bool:
        return type(original) is type(rebuilt) and original == rebuilt

    normalized_fields_match = _normalized_fields_match

    # Named hostile-input boundary: reconstruct every downstream carrier from
    # its live primitives so constructor-level scalar/hash/set invariants are
    # re-established before any recompute or status decision. Any field failure
    # becomes one typed diagnostic; caught exceptions are deliberately not
    # rendered because an invalid value may have a raising ``__str__``.
    try:
        rebuilt_dependencies = tuple(
            DependencyHead(
                dependency_id=item.dependency_id,
                head_hash=item.head_hash,
                dependency_status=item.dependency_status,
                superseded_by_head=item.superseded_by_head,
            )
            for item in dossier.dependencies
        )
        rebuilt_residuals = tuple(
            PromotionResidual(
                code=item.code,
                blocking=item.blocking,
                open=item.open,
                subject_id=item.subject_id,
                detail_hash=item.detail_hash,
            )
            for item in dossier.residuals
        )
        rebuilt_assessment = AuthorizationAssessment(
            candidate_claim_id=assessment.candidate_claim_id,
            policy_id=assessment.policy_id,
            profile_id=assessment.profile_id,
            policy_profile_fingerprint=assessment.policy_profile_fingerprint,
            authorization_status=assessment.authorization_status,
            strict_disposition=assessment.strict_disposition,
            permissive_disposition=assessment.permissive_disposition,
            safe_default=assessment.safe_default,
            evidence_bundle_root=assessment.evidence_bundle_root,
            satisfied_clauses=assessment.satisfied_clauses,
            unsatisfied_clauses=assessment.unsatisfied_clauses,
            forbidden_proof_clauses=assessment.forbidden_proof_clauses,
            forbidden_shortcuts=assessment.forbidden_shortcuts,
        )
        rebuilt_proof = DryRunTransitionProof(
            candidate_claim_id=proof.candidate_claim_id,
            assessment_id=proof.assessment_id,
            policy_id=proof.policy_id,
            profile_id=proof.profile_id,
            policy_profile_fingerprint=proof.policy_profile_fingerprint,
            before_state_root=proof.before_state_root,
            after_state_root=proof.after_state_root,
            resolver_binding=proof.resolver_binding,
            candidate_resolution_proof_root=proof.candidate_resolution_proof_root,
            predicted_write_receipt_ids=proof.predicted_write_receipt_ids,
            observed_write_audit_root=proof.observed_write_audit_root,
            mutation_boundary_status=proof.mutation_boundary_status,
            occupancy_status=proof.occupancy_status,
            conservation_status=proof.conservation_status,
            deterministic_runner_id=proof.deterministic_runner_id,
            determinism_status=proof.determinism_status,
            determinism_proof_root=proof.determinism_proof_root,
            determinism_execution_count=proof.determinism_execution_count,
            checker_equivalent_proof=proof.checker_equivalent_proof,
            phase_status=proof.phase_status,
            predicted_migration_ids=proof.predicted_migration_ids,
            predicted_finding_ids=proof.predicted_finding_ids,
            rejected_item_ids=proof.rejected_item_ids,
        )
        rebuilt_decision = AdjudicationDecision(
            candidate_claim_id=decision.candidate_claim_id,
            dry_run_proof_id=decision.dry_run_proof_id,
            policy_id=decision.policy_id,
            authority_regime=decision.authority_regime,
            resolution_status=decision.resolution_status,
            comparison_manifestation_ids=decision.comparison_manifestation_ids,
            adjudicator_id=decision.adjudicator_id,
            protocol_id=decision.protocol_id,
            finding_ids=decision.finding_ids,
            dependency_heads=decision.dependency_heads,
        )
    except _CARRIER_RECONSTRUCTION_FAILURES:  # lawvm-failloud: downstream reconstruction failure becomes CARRIER_FIELD_INVALID
        return _rejected(
            PermitMintRejectionCode.CARRIER_FIELD_INVALID,
            "downstream carrier field does not satisfy its constructor contract",
            carrier="downstream_carrier_graph",
            expected="constructor_normalized_typed_fields",
            actual="invalid_field",
        )
    # Derived commitment ids are recomputed by constructors. Check them before
    # the whole-carrier equality walk so a forged cached id reports
    # CARRIER_HASH_MISMATCH rather than a generic non-normalized-field miss.
    # When constructor-normalized inputs differ (e.g. duplicate receipt collapse),
    # skip dry-run derived-id checks and let the field-normalization walk own it.
    dry_run_inputs_normalized = (
        proof.predicted_write_receipt_ids == rebuilt_proof.predicted_write_receipt_ids
    )
    derived_commitments = (
        (
            "authorization_assessment.assessment_id",
            assessment.assessment_id,
            rebuilt_assessment.assessment_id,
        ),
        (
            "dry_run_transition_proof.predicted_receipt_set_root",
            proof.predicted_receipt_set_root,
            rebuilt_proof.predicted_receipt_set_root,
        ),
        (
            "dry_run_transition_proof.dry_run_proof_id",
            proof.dry_run_proof_id,
            rebuilt_proof.dry_run_proof_id,
        ),
        (
            "adjudication_decision.adjudication_decision_id",
            decision.adjudication_decision_id,
            rebuilt_decision.adjudication_decision_id,
        ),
    )
    for carrier_name, carried, rebuilt in derived_commitments:
        if (
            not dry_run_inputs_normalized
            and carrier_name.startswith("dry_run_transition_proof.")
        ):
            continue
        if type(carried) is not str or carried != rebuilt:
            return _rejected(
                PermitMintRejectionCode.CARRIER_HASH_MISMATCH,
                "derived carrier commitment differs from constructor recomputation",
                carrier=carrier_name,
                expected=rebuilt,
                actual=(carried if type(carried) is str else type(carried).__name__),
            )
    normalized_pairs = (
        ("authorization_assessment", assessment, rebuilt_assessment),
        ("dry_run_transition_proof", proof, rebuilt_proof),
        ("adjudication_decision", decision, rebuilt_decision),
    )
    if (
        not all(normalized_fields_match(original, rebuilt) for _, original, rebuilt in normalized_pairs)
        or any(
            not normalized_fields_match(original, rebuilt)
            for original, rebuilt in zip(dossier.dependencies, rebuilt_dependencies, strict=True)
        )
        or any(
            not normalized_fields_match(original, rebuilt)
            for original, rebuilt in zip(dossier.residuals, rebuilt_residuals, strict=True)
        )
    ):
        return _rejected(
            PermitMintRejectionCode.CARRIER_FIELD_INVALID,
            "downstream carrier graph is not in constructor-normalized form",
            carrier="downstream_carrier_graph",
            expected="constructor_normalized_typed_fields",
            actual="non_normalized_field",
        )
    assessment = rebuilt_assessment
    proof = rebuilt_proof
    decision = rebuilt_decision

    # Exact-type and live first-link validation runs before any overridable
    # first-link carrier method is invoked by the general carrier loop below.
    first_link = validate_first_link_bindings(dossier)
    if not first_link.valid:
        if first_link.rejection_code is None:
            raise AssertionError("invalid first-link result lacks a rejection code")
        return _rejected(
            first_link.rejection_code,
            first_link.reason,
            carrier=first_link.carrier,
            expected=first_link.expected,
            actual=first_link.actual,
        )

    if dossier.promotion_dossier_root != dossier.recompute_root():
        return _rejected(
            PermitMintRejectionCode.CARRIER_HASH_MISMATCH,
            "promotion dossier root does not match its canonical content",
            carrier="promotion_dossier",
            expected=dossier.recompute_root(),
            actual=dossier.promotion_dossier_root,
        )

    carrier_checks = (
        (
            "source_witness_set",
            source_witness_set.source_witness_set_id,
            source_witness_set.recompute_id(),
            dossier.source_witness_set_id,
        ),
        (
            "candidate_set",
            candidate_set.candidate_set_hash,
            candidate_set.recompute_hash(),
            dossier.candidate_set_id,
        ),
        (
            "candidate_claim",
            claim.candidate_claim_id,
            claim.recompute_id(),
            dossier.candidate_claim_id,
        ),
        (
            "authorization_assessment",
            assessment.assessment_id,
            assessment.recompute_id(),
            dossier.assessment_id,
        ),
        (
            "dry_run_transition_proof",
            proof.dry_run_proof_id,
            proof.recompute_id(),
            dossier.dry_run_proof_id,
        ),
        (
            "adjudication_decision",
            decision.adjudication_decision_id,
            decision.recompute_id(),
            dossier.adjudication_decision_id,
        ),
    )
    for carrier_name, carried_id, recomputed_id, dossier_id in carrier_checks:
        if carried_id != recomputed_id:
            return _rejected(
                PermitMintRejectionCode.CARRIER_HASH_MISMATCH,
                f"{carrier_name} id does not match its canonical content",
                carrier=carrier_name,
                expected=recomputed_id,
                actual=carried_id,
            )
        if dossier_id != recomputed_id:
            return _rejected(
                PermitMintRejectionCode.CARRIER_HASH_MISMATCH,
                f"dossier reference does not match the {carrier_name} content id",
                carrier=carrier_name,
                expected=recomputed_id,
                actual=dossier_id,
            )

    if proof.predicted_receipt_set_root != proof.recompute_predicted_receipt_set_root():
        return _rejected(
            PermitMintRejectionCode.CARRIER_HASH_MISMATCH,
            "predicted receipt-set root does not match predicted receipt ids",
            carrier="dry_run_transition_proof.predicted_receipt_set_root",
            expected=proof.recompute_predicted_receipt_set_root(),
            actual=proof.predicted_receipt_set_root,
        )

    bindings: tuple[tuple[str, str, str], ...] = (
        (
            "assessment.candidate_claim_id",
            claim.candidate_claim_id,
            assessment.candidate_claim_id,
        ),
        (
            "proof.candidate_claim_id",
            claim.candidate_claim_id,
            proof.candidate_claim_id,
        ),
        ("proof.assessment_id", assessment.assessment_id, proof.assessment_id),
        (
            "decision.candidate_claim_id",
            claim.candidate_claim_id,
            decision.candidate_claim_id,
        ),
        (
            "decision.dry_run_proof_id",
            proof.dry_run_proof_id,
            decision.dry_run_proof_id,
        ),
        ("assessment.policy_id", dossier.policy_id, assessment.policy_id),
        ("proof.policy_id", dossier.policy_id, proof.policy_id),
        ("decision.policy_id", dossier.policy_id, decision.policy_id),
        ("assessment.profile_id", dossier.profile_id, assessment.profile_id),
        ("proof.profile_id", dossier.profile_id, proof.profile_id),
        (
            "assessment.policy_profile_fingerprint",
            dossier.policy_profile_fingerprint,
            assessment.policy_profile_fingerprint,
        ),
        (
            "proof.policy_profile_fingerprint",
            dossier.policy_profile_fingerprint,
            proof.policy_profile_fingerprint,
        ),
        (
            "claim.authority_regime",
            dossier.authority_regime,
            claim.authority_regime,
        ),
        (
            "decision.authority_regime",
            dossier.authority_regime,
            decision.authority_regime,
        ),
        ("claim.jurisdiction", dossier.jurisdiction, claim.jurisdiction),
    )
    for binding_name, expected, actual in bindings:
        if expected != actual:
            return _rejected(
                PermitMintRejectionCode.CARRIER_BINDING_MISMATCH,
                f"promotion-chain binding mismatch at {binding_name}",
                carrier=binding_name,
                expected=expected,
                actual=actual,
            )

    if _dependency_dicts(dossier.dependencies) != _dependency_dicts(decision.dependency_heads):
        return _rejected(
            PermitMintRejectionCode.CARRIER_BINDING_MISMATCH,
            "dossier dependency heads differ from adjudication dependency heads",
            carrier="dependencies",
            expected=canonical_json_hash(list(_dependency_dicts(decision.dependency_heads))),
            actual=canonical_json_hash(list(_dependency_dicts(dossier.dependencies))),
        )

    for residual in dossier.residuals:
        recomputed_residual_id = residual.recompute_id()
        if residual.residual_id != recomputed_residual_id:
            return _rejected(
                PermitMintRejectionCode.CARRIER_HASH_MISMATCH,
                "promotion residual id does not match its canonical content",
                carrier="promotion_residual",
                expected=recomputed_residual_id,
                actual=residual.residual_id,
            )
    dossier_residual_ids = {residual.residual_id for residual in dossier.residuals}
    omitted_claim_residuals = tuple(sorted(set(claim.residual_ids) - dossier_residual_ids))
    if omitted_claim_residuals:
        return _rejected(
            PermitMintRejectionCode.CARRIER_BINDING_MISMATCH,
            "promotion dossier omits residuals committed by the candidate claim",
            carrier="residuals",
            expected=",".join(claim.residual_ids),
            actual=",".join(sorted(dossier_residual_ids)),
            residual_ids=omitted_claim_residuals,
        )
    unverified_dossier_residual_ids = tuple(
        residual.residual_id for residual in dossier.residuals if not residual.is_open_blocking
    )
    if unverified_dossier_residual_ids:
        # Residual content is evidence, while blocking/open are producer-authored
        # dispositions. Until the independent verifier owns a residual-policy
        # registry, no dossier residual may be treated as closed or nonblocking.
        return _rejected(
            PermitMintRejectionCode.UNVERIFIED_RESIDUAL_DISPOSITION,
            "dossier residual disposition has not been independently verified",
            carrier="promotion_dossier.residuals",
            expected="independently_verified_residual_disposition",
            actual=",".join(unverified_dossier_residual_ids),
            residual_ids=unverified_dossier_residual_ids,
        )

    expected_finding_ids = set(proof.predicted_finding_ids) | set(decision.finding_ids)
    omitted_findings = tuple(sorted(expected_finding_ids - set(dossier.finding_ids)))
    if omitted_findings:
        return _rejected(
            PermitMintRejectionCode.CARRIER_BINDING_MISMATCH,
            "promotion dossier omits findings emitted by an earlier chain carrier",
            carrier="finding_ids",
            expected=",".join(sorted(expected_finding_ids)),
            actual=",".join(dossier.finding_ids),
        )

    blocking = tuple(residual.residual_id for residual in dossier.residuals if residual.is_open_blocking)
    if blocking:
        return _rejected(
            PermitMintRejectionCode.BLOCKING_RESIDUAL,
            "promotion dossier contains an open blocking residual",
            carrier="residuals",
            residual_ids=blocking,
        )

    retracted = tuple(
        dependency.dependency_id
        for dependency in dossier.dependencies
        if dependency.dependency_status is DependencyStatus.RETRACTED
    )
    if retracted:
        return _rejected(
            PermitMintRejectionCode.RETRACTED_DEPENDENCY,
            "promotion dossier depends on a retracted dependency head",
            carrier="dependencies",
            dependency_ids=retracted,
        )
    superseded = tuple(
        dependency.dependency_id
        for dependency in dossier.dependencies
        if dependency.dependency_status is DependencyStatus.SUPERSEDED
    )
    if superseded:
        return _rejected(
            PermitMintRejectionCode.SUPERSEDED_DEPENDENCY,
            "promotion dossier depends on a superseded dependency head",
            carrier="dependencies",
            dependency_ids=superseded,
        )

    if assessment.authorization_status is not AssessmentStatus.ELIGIBLE_FOR_DRY_RUN:
        return _rejected(
            PermitMintRejectionCode.ASSESSMENT_NOT_ELIGIBLE,
            "authorization assessment is not eligible for dry run",
            carrier="authorization_assessment.authorization_status",
            expected=AssessmentStatus.ELIGIBLE_FOR_DRY_RUN.value,
            actual=assessment.authorization_status.value,
        )

    if proof.phase_status is not DryRunStatus.PROVED:
        return _rejected(
            PermitMintRejectionCode.DRY_RUN_NOT_PROVED,
            "dry-run transition proof is not proved",
            carrier="dry_run_transition_proof.phase_status",
            expected=DryRunStatus.PROVED.value,
            actual=proof.phase_status.value,
        )
    check_statuses = (
        ("mutation_boundary_status", proof.mutation_boundary_status),
        ("occupancy_status", proof.occupancy_status),
        ("conservation_status", proof.conservation_status),
    )
    for field_name, status in check_statuses:
        if status is not ProofCheckStatus.CLEAN:
            return _rejected(
                PermitMintRejectionCode.DRY_RUN_CHECK_NOT_CLEAN,
                f"dry-run {field_name} is not clean",
                carrier=f"dry_run_transition_proof.{field_name}",
                expected=ProofCheckStatus.CLEAN.value,
                actual=status.value,
            )
    determinism_complete = proof.determinism_status is DeterminismStatus.PROVED and (
        proof.determinism_execution_count >= 2 or proof.checker_equivalent_proof
    )
    if not determinism_complete:
        return _rejected(
            PermitMintRejectionCode.DETERMINISM_NOT_PROVED,
            "dry-run determinism proof is incomplete",
            carrier="dry_run_transition_proof.determinism",
            expected="proved with >=2 executions or checker-equivalent proof",
            actual=(
                f"status={proof.determinism_status.value};"
                f"executions={proof.determinism_execution_count};"
                f"checker_equivalent={proof.checker_equivalent_proof}"
            ),
        )

    if decision.resolution_status is AdjudicationStatus.REJECTED:
        return _rejected(
            PermitMintRejectionCode.ADJUDICATION_REJECTED,
            "adjudication decision rejects the candidate transition",
            carrier="adjudication_decision.resolution_status",
            expected="policy-allowed adjudication status",
            actual=decision.resolution_status.value,
        )
    if decision.resolution_status not in _PERMIT_ELIGIBLE_ADJUDICATION_STATUSES:
        return _rejected(
            PermitMintRejectionCode.ADJUDICATION_NOT_ALLOWED,
            "adjudication status is not permit-eligible",
            carrier="adjudication_decision.resolution_status",
            expected=",".join(sorted(status.value for status in _PERMIT_ELIGIBLE_ADJUDICATION_STATUSES)),
            actual=decision.resolution_status.value,
        )
    if decision.resolution_status not in dossier.allowed_adjudication_statuses:
        return _rejected(
            PermitMintRejectionCode.ADJUDICATION_NOT_ALLOWED,
            "adjudication status is not allowed by the dossier policy",
            carrier="adjudication_decision.resolution_status",
            expected=",".join(status.value for status in dossier.allowed_adjudication_statuses),
            actual=decision.resolution_status.value,
        )

    # REJECTION-ONLY (sol dup-fork adjudication 2026-07-16 §3 step 1). Every
    # structural check above has passed, but no INDEPENDENT verifier over the
    # closed transition-account vocabulary exists yet. This minter is the carrier
    # producer, and producer self-verification is NOT independent verification
    # (PROMOTION_CHAIN_AUTHORIZATION_SUBJECT.md §7). Until PROMOTION_VERIFIER_V0
    # supplies a typed, content-addressed verification result that the minter
    # recomputes, a structurally-complete dossier yields VERIFIER_ABSENT — never a
    # permit. The four-root/no-status ExecutionPermit redesign and the independent
    # verifier land next in the consolidation; do NOT re-enable minting without
    # both. `issued_at`/`expires_at` remain in the signature for that seam.
    return _rejected(
        PermitMintRejectionCode.VERIFIER_ABSENT,
        "no independent PROMOTION_VERIFIER_V0 exists; permit minting is "
        "rejection-only until an independent verifier over the closed "
        "transition-account vocabulary is supplied and its result recomputed",
        carrier="promotion_verifier",
        expected="independent typed verification result",
        actual="verifier_absent",
    )
