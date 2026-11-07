"""Reduced primitive-byte reconstruction pins for the FI 2000/1021 RC0."""

import inspect
import json
import subprocess
import sys
from dataclasses import dataclass, fields, replace
from pathlib import Path
from typing import Callable, Protocol, cast

import pytest

import tests.test_fi_candidate_account as draft_fixture_module
import lawvm.finland.fi_dry_run_shadow as repeated_shadow_module
import lawvm.finland.fi_transition_reconstruction as reconstruction_module
from lawvm.core.promotion_chain_carriers.commitments import (
    TransitionContextDescriptorV2,
    transition_context_root_from_canonical_projection,
)
from lawvm.core.promotion_chain_carriers.execution_subject import (
    execution_subject_root_from_canonical_projection,
)
from lawvm.core.promotion_chain_carriers.transition_account import (
    _TransitionAccountRC0,
)
from lawvm.core.promotion_chain_carriers.transition_account_reconstruction import (
    TRANSITION_ACCOUNT_RECONSTRUCTION_PROFILE_ID_RC0,
    TransitionAccountReconstructionIssueCodeRC0,
    TransitionAccountReconstructionStatusRC0,
    compare_transition_account_reconstruction_rc0,
)
from lawvm.core.promotion_chain_carriers.transition_account_validation import (
    TransitionAccountPreflightRejectionCode,
    TransitionAccountPreflightResult,
    TransitionAccountValidationResultRC0,
    TransitionAccountValidationStatusRC0,
)
from lawvm.finland.fi_section_apply_capture import (
    FiSectionApplyCaptureRejected,
    FiSectionApplyExecutionInput,
)
from lawvm.finland.fi_candidate_apply_join import FiCandidateApplyJoin
from lawvm.finland.fi_dry_run_shadow import (
    FiDryRunTransitionVerified,
    FiRepeatedShadowRejected,
    verify_fi_draft_dry_run_transition,
)
from lawvm.finland.fi_transition_reconstruction import (
    FI_DRAFT_TRANSITION_PRIMITIVE_RECONSTRUCTION_PROFILE_RC0,
    FiTransitionPrimitiveErrorCodeRC0,
    FiTransitionPrimitiveErrorRC0,
    FiTransitionReconstructionVerificationResultRC0,
    build_fi_2000_1021_transition_primitive_manifest_rc0,
    reconstruct_fi_2000_1021_transition_account_rc0,
    verify_fi_2000_1021_transition_reconstruction_rc0,
)
from lawvm.finland.process_pipeline import process_muutoslaki
from lawvm.finland.process_result_builder import ProcessAmendmentSinks
from lawvm.substrate.canonical_json import JsonValue, canonical_json_bytes

@dataclass(frozen=True, slots=True)
class _RealManifestWitness:
    manifest: bytes
    observed_input: FiSectionApplyExecutionInput
    join: FiCandidateApplyJoin
    verification: FiDryRunTransitionVerified
    proposed_account: _TransitionAccountRC0


@dataclass(frozen=True, slots=True)
class _TamperCase:
    path: tuple[str | int, ...]
    replacement: object


class _WrappedPreparation(Protocol):
    @property
    def __wrapped__(self) -> Callable[[], None]: ...


@pytest.fixture(scope="module")
def real_manifest_witness() -> _RealManifestWitness:
    prepare = cast(
        "_WrappedPreparation",
        draft_fixture_module._prepare_eligible_pilot_inputs,
    )
    prepare.__wrapped__()
    request = draft_fixture_module._request()
    join_results: list[
        FiCandidateApplyJoin | FiSectionApplyCaptureRejected
    ] = []
    verification_results: list[
        FiDryRunTransitionVerified
        | FiRepeatedShadowRejected
        | TransitionAccountPreflightResult
    ] = []
    process_muutoslaki(
        request,
        ProcessAmendmentSinks(
            draft_candidate_apply_joins_out=join_results,
            draft_repeated_shadows_out=verification_results,
        ),
    )
    assert len(join_results) == len(verification_results) == 1
    join = join_results[0]
    verification = verification_results[0]
    assert type(join) is FiCandidateApplyJoin
    assert type(verification) is FiDryRunTransitionVerified
    observed_input = verification.observed_input
    assert type(observed_input) is FiSectionApplyExecutionInput

    validation = verification.transition_account_validation
    assert (
        validation.validation_status
        is TransitionAccountValidationStatusRC0.VERIFIED
    )
    assert type(validation.account) is _TransitionAccountRC0
    proposed = _TransitionAccountRC0.from_canonical_bytes(
        validation.account.to_canonical_bytes()
    )
    assert proposed is not validation.account
    assert (
        verification.transition_account_reconstruction.verification_status
        is TransitionAccountReconstructionStatusRC0.VERIFIED
    )
    return _RealManifestWitness(
        manifest=verification.transition_primitive_manifest,
        observed_input=observed_input,
        join=join,
        verification=verification,
        proposed_account=proposed,
    )


def _decoded_manifest(payload: bytes) -> dict[str, object]:
    value = json.loads(payload)
    assert type(value) is dict
    return cast("dict[str, object]", value)


def test_process_local_repeatability_has_one_aggregate_identity_not_run_ids(
    real_manifest_witness: _RealManifestWitness,
) -> None:
    verification = real_manifest_witness.verification

    assert (
        verification.checked_repeatability_evidence_root
        == verification.recompute_checked_repeatability_evidence_root()
    )
    assert verification.emits_portable_dry_run_proof is False
    assert verification.proves_runner_provenance is False
    assert verification.proves_target_work_selection is True
    assert verification.proves_temporal_selection is True
    assert verification.proves_independent_verification is False
    assert {
        item.name for item in fields(FiDryRunTransitionVerified)
    }.isdisjoint({"first_execution_id", "second_execution_id", "run_ids"})

    tampered = replace(verification)
    object.__setattr__(
        tampered,
        "checked_repeatability_evidence_root",
        verification.transition_account_validation.validation_result_root,
    )
    with pytest.raises(
        ValueError,
        match="checked-repeatability evidence root differs",
    ):
        tampered.recompute_validation()

    semantic_tamper = replace(verification)
    object.__setattr__(
        semantic_tamper,
        "second_checks",
        semantic_tamper.first_checks,
    )
    with pytest.raises(ValueError, match="distinct checked objects"):
        semantic_tamper.recompute_checked_repeatability_evidence_root()


def _canonical_mutation(
    payload: bytes,
    mutation: Callable[[dict[str, object]], None],
) -> bytes:
    value = _decoded_manifest(payload)
    mutation(value)
    return canonical_json_bytes(cast("JsonValue", value))


def _recursive_keys(value: object) -> set[str]:
    if type(value) is dict:
        mapping = cast("dict[str, object]", value)
        return set(mapping).union(
            *(_recursive_keys(inner) for inner in mapping.values()),
        )
    if type(value) is list:
        return set().union(
            *(_recursive_keys(inner) for inner in cast("list[object]", value)),
        )
    return set()


def _replace_nested(
    manifest: dict[str, object],
    path: tuple[str | int, ...],
    replacement: object,
) -> None:
    cursor: object = manifest
    for step in path[:-1]:
        if type(step) is str:
            assert type(cursor) is dict
            cursor = cast("dict[str, object]", cursor)[step]
        else:
            assert type(cursor) is list
            cursor = cast("list[object]", cursor)[cast(int, step)]
    leaf = path[-1]
    if type(leaf) is str:
        assert type(cursor) is dict
        cast("dict[str, object]", cursor)[leaf] = replacement
    else:
        assert type(cursor) is list
        cast("list[object]", cursor)[cast(int, leaf)] = replacement


def test_manifest_contains_only_reduced_pre_account_primitives(
    real_manifest_witness: _RealManifestWitness,
) -> None:
    witness = real_manifest_witness
    manifest = _decoded_manifest(witness.manifest)
    forbidden = {
        "_captured_content",
        "account_root",
        "category_roots",
        "preflight_output",
        "provisional_account_value",
        "shadow_output",
        "transition_account_root",
    }

    assert witness.manifest == canonical_json_bytes(cast("JsonValue", manifest))
    assert set(manifest) == {
        "before_state",
        "execution_contract",
        "execution_subject",
        "legal_operation",
        "profile_id",
        "resolver_source",
        "schema",
        "transition_context",
    }
    assert not forbidden.intersection(_recursive_keys(manifest))
    assert "availability" not in manifest
    assert "candidate_claim" not in manifest
    assert "selection" not in manifest
    assert "source_references" not in manifest
    assert "closed_operation" not in manifest
    assert list(
        inspect.signature(
            build_fi_2000_1021_transition_primitive_manifest_rc0
        ).parameters
    ) == ["observed_input", "join", "transition_context"]
    assert manifest["profile_id"] == (
        FI_DRAFT_TRANSITION_PRIMITIVE_RECONSTRUCTION_PROFILE_RC0
    )

    before_state = cast("dict[str, object]", manifest["before_state"])
    assert before_state["snapshot_root"] == (
        witness.observed_input.capture.prefix_state.snapshot_root
    )
    assert before_state["tree"] == (
        witness.observed_input.capture.prefix_state.canonical_projection()
    )
    subject = cast("dict[str, object]", manifest["execution_subject"])
    members = cast("list[dict[str, object]]", subject["members"])
    closed_projection = cast(
        "JsonValue",
        members[0]["closed_executable_operation"],
    )
    assert canonical_json_bytes(closed_projection).decode("utf-8") == (
        witness.observed_input.capture.closed_operation_canonical_json
    )
    assert execution_subject_root_from_canonical_projection(
        cast("JsonValue", subject)
    ) == witness.proposed_account.execution_subject_root
    context = cast("dict[str, object]", manifest["transition_context"])
    assert transition_context_root_from_canonical_projection(
        cast("JsonValue", context)
    ) == witness.proposed_account.transition_context_root


def test_manifest_identity_ignores_ambient_replay_revision(
    real_manifest_witness: _RealManifestWitness,
) -> None:
    witness = real_manifest_witness
    revised_capture = replace(
        witness.observed_input.capture,
        prefix_revision=witness.observed_input.capture.prefix_revision + 7,
    )
    revised_input = replace(
        witness.observed_input,
        capture=revised_capture,
    )
    revised_join = replace(
        witness.join,
        capture=revised_capture,
    )

    assert revised_join.candidate_resolution_proof_root != (
        witness.join.candidate_resolution_proof_root
    )
    assert build_fi_2000_1021_transition_primitive_manifest_rc0(
        observed_input=revised_input,
        join=revised_join,
        transition_context=witness.verification.transition_context,
    ) == witness.manifest


def test_decoder_reconstructs_fresh_exact_validated_account(
    real_manifest_witness: _RealManifestWitness,
) -> None:
    witness = real_manifest_witness
    first = reconstruct_fi_2000_1021_transition_account_rc0(witness.manifest)
    second = reconstruct_fi_2000_1021_transition_account_rc0(witness.manifest)

    assert first is not second
    assert first is not witness.proposed_account
    assert first == second == witness.proposed_account
    assert first.recompute_root() == first.transition_account_root
    comparison = compare_transition_account_reconstruction_rc0(
        proposed_account=witness.proposed_account,
        reconstructed_account=first,
    )
    assert (
        comparison.reconstruction_status
        is TransitionAccountReconstructionStatusRC0.VERIFIED
    )
    assert comparison.issues == ()


def test_total_verifier_owns_validated_account_decode_and_fresh_reconstruction(
    real_manifest_witness: _RealManifestWitness,
) -> None:
    witness = real_manifest_witness
    result = verify_fi_2000_1021_transition_reconstruction_rc0(
        primitive_manifest_bytes=witness.manifest,
        validation_result=witness.verification.transition_account_validation,
    )

    assert type(result) is FiTransitionReconstructionVerificationResultRC0
    assert (
        result.verification_status
        is TransitionAccountReconstructionStatusRC0.VERIFIED
    )
    assert result.proves_independent_reconstruction is True
    assert result.authorizes_mutation is False
    assert result.replay_authorized is False
    assert result.proves_independent_legal_interpretation is False
    assert result.proves_portable_reliance is False
    assert result.primitive_error_code is None
    assert result.diagnostic == ""
    assert result.source_excerpt == ""
    assert result.comparison_result is not None
    assert (
        result.reconstruction_verification_root
        == result.recompute_reconstruction_verification_root()
    )
    assert (
        result.to_canonical_dict()["validation_result_root"]
        == result.validation_result.validation_result_root
    )
    assert (
        result.proposed_account_root
        == result.reconstructed_account_root
        == witness.proposed_account.transition_account_root
    )
    assert list(
        inspect.signature(
            verify_fi_2000_1021_transition_reconstruction_rc0
        ).parameters
    ) == [
        "primitive_manifest_bytes",
        "validation_result",
        "reconstruction_profile_id",
    ]


def test_total_verifier_rejects_nonnull_target_version_dependency(
    real_manifest_witness: _RealManifestWitness,
) -> None:
    manifest = _decoded_manifest(real_manifest_witness.manifest)
    legal_operation_value = manifest["legal_operation"]
    assert type(legal_operation_value) is dict
    legal_operation = cast("dict[str, object]", legal_operation_value)
    legal_operation["target_version_dependency"] = {
        "source_statute_id": "2000/1021",
        "target": {"path": [["section", "2"]]},
        "rule_id": "forged",
        "source_span": None,
    }
    result = verify_fi_2000_1021_transition_reconstruction_rc0(
        primitive_manifest_bytes=canonical_json_bytes(
            cast("JsonValue", manifest)
        ),
        validation_result=(
            real_manifest_witness.verification.transition_account_validation
        ),
    )

    assert (
        result.verification_status
        is TransitionAccountReconstructionStatusRC0.REJECTED
    )
    assert (
        result.primitive_error_code
        is FiTransitionPrimitiveErrorCodeRC0.MANIFEST_REJECTED
    )
    assert "outside the exact pilot profile" in result.diagnostic


def test_total_verifier_rejects_nonnull_text_split(
    real_manifest_witness: _RealManifestWitness,
) -> None:
    manifest = _decoded_manifest(real_manifest_witness.manifest)
    legal_operation_value = manifest["legal_operation"]
    assert type(legal_operation_value) is dict
    legal_operation = cast("dict[str, object]", legal_operation_value)
    legal_operation["text_split"] = {"source_rule_id": "forged"}
    result = verify_fi_2000_1021_transition_reconstruction_rc0(
        primitive_manifest_bytes=canonical_json_bytes(
            cast("JsonValue", manifest)
        ),
        validation_result=(
            real_manifest_witness.verification.transition_account_validation
        ),
    )

    assert (
        result.verification_status
        is TransitionAccountReconstructionStatusRC0.REJECTED
    )
    assert (
        result.primitive_error_code
        is FiTransitionPrimitiveErrorCodeRC0.MANIFEST_REJECTED
    )
    assert "outside the exact pilot profile" in result.diagnostic


def test_total_verifier_accounts_malformed_manifest_with_source_witness(
    real_manifest_witness: _RealManifestWitness,
) -> None:
    malformed = b'{"schema":'
    result = verify_fi_2000_1021_transition_reconstruction_rc0(
        primitive_manifest_bytes=malformed,
        validation_result=(
            real_manifest_witness.verification.transition_account_validation
        ),
    )

    assert (
        result.verification_status
        is TransitionAccountReconstructionStatusRC0.REJECTED
    )
    assert result.proves_independent_reconstruction is False
    assert (
        result.primitive_error_code
        is FiTransitionPrimitiveErrorCodeRC0.MANIFEST_REJECTED
    )
    assert result.source_excerpt == repr(malformed)
    assert result.reconstructed_account_root is None
    assert result.comparison_result is None
    different_malformed = verify_fi_2000_1021_transition_reconstruction_rc0(
        primitive_manifest_bytes=b'{"different":',
        validation_result=(
            real_manifest_witness.verification.transition_account_validation
        ),
    )
    assert (
        different_malformed.reconstruction_verification_root
        != result.reconstruction_verification_root
    )
    object.__setattr__(
        result,
        "reconstruction_verification_root",
        different_malformed.reconstruction_verification_root,
    )
    assert (
        result.reconstruction_verification_root
        != result.recompute_reconstruction_verification_root()
    )


def test_total_verifier_preserves_validation_and_profile_non_success(
    real_manifest_witness: _RealManifestWitness,
) -> None:
    uncheckable_validation = (
        TransitionAccountValidationResultRC0.uncheckable_required_primitive(
            carrier_path="before_state",
            detail="required state snapshot absent",
        )
    )
    uncheckable = verify_fi_2000_1021_transition_reconstruction_rc0(
        primitive_manifest_bytes=real_manifest_witness.manifest,
        validation_result=uncheckable_validation,
    )
    unsupported = verify_fi_2000_1021_transition_reconstruction_rc0(
        primitive_manifest_bytes=real_manifest_witness.manifest,
        validation_result=(
            real_manifest_witness.verification.transition_account_validation
        ),
        reconstruction_profile_id="fi.unsupported.transition_reconstruction.rc9",
    )

    assert (
        uncheckable.verification_status
        is TransitionAccountReconstructionStatusRC0.UNCHECKABLE
    )
    assert uncheckable.primitive_error_code is None
    assert uncheckable.validation_result is uncheckable_validation
    assert uncheckable.comparison_result is None
    assert (
        unsupported.verification_status
        is TransitionAccountReconstructionStatusRC0.UNSUPPORTED
    )
    assert (
        unsupported.primitive_error_code
        is FiTransitionPrimitiveErrorCodeRC0.REQUESTED_PROFILE_UNSUPPORTED
    )


def test_total_verifier_rejects_fresh_account_mismatch(
    real_manifest_witness: _RealManifestWitness,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    proposed = real_manifest_witness.proposed_account
    roots = list(proposed.category_roots)
    key, _root = roots[-1]
    roots[-1] = (key, proposed.execution_subject_root)
    mismatched = _TransitionAccountRC0(
        execution_subject_root=proposed.execution_subject_root,
        transition_context_root=proposed.transition_context_root,
        category_roots=tuple(roots),
    )

    def mismatched_reconstruction(_manifest: bytes) -> _TransitionAccountRC0:
        return mismatched

    monkeypatch.setattr(
        reconstruction_module,
        "reconstruct_fi_2000_1021_transition_account_rc0",
        mismatched_reconstruction,
    )
    result = verify_fi_2000_1021_transition_reconstruction_rc0(
        primitive_manifest_bytes=real_manifest_witness.manifest,
        validation_result=(
            real_manifest_witness.verification.transition_account_validation
        ),
    )

    assert (
        result.verification_status
        is TransitionAccountReconstructionStatusRC0.REJECTED
    )
    assert result.primitive_error_code is None
    assert result.comparison_result is not None
    assert tuple(
        issue.code for issue in result.comparison_result.issues
    ) == (TransitionAccountReconstructionIssueCodeRC0.ACCOUNT_MISMATCH,)


def test_verified_result_cannot_be_forged_from_unretained_inputs(
    real_manifest_witness: _RealManifestWitness,
) -> None:
    witness = real_manifest_witness
    live = verify_fi_2000_1021_transition_reconstruction_rc0(
        primitive_manifest_bytes=witness.manifest,
        validation_result=witness.verification.transition_account_validation,
    )
    assert live.comparison_result is not None

    with pytest.raises(FiTransitionPrimitiveErrorRC0):
        FiTransitionReconstructionVerificationResultRC0(
            verification_status=TransitionAccountReconstructionStatusRC0.VERIFIED,
            primitive_manifest_bytes=b'{"schema":"forged"}',
            validation_result=witness.verification.transition_account_validation,
            reconstruction_profile_id=(
                FI_DRAFT_TRANSITION_PRIMITIVE_RECONSTRUCTION_PROFILE_RC0
            ),
            comparison_result=live.comparison_result,
        )


def test_reconstruction_result_rejects_stale_validation_identity(
    real_manifest_witness: _RealManifestWitness,
) -> None:
    validation = replace(
        real_manifest_witness.verification.transition_account_validation
    )
    object.__setattr__(
        validation,
        "validation_result_root",
        real_manifest_witness.proposed_account.transition_account_root,
    )
    with pytest.raises(ValueError, match="stale validation result root"):
        verify_fi_2000_1021_transition_reconstruction_rc0(
            primitive_manifest_bytes=real_manifest_witness.manifest,
            validation_result=validation,
        )


@pytest.mark.parametrize(
    ("status", "error_code", "source_excerpt"),
    [
        (
            TransitionAccountReconstructionStatusRC0.REJECTED,
            FiTransitionPrimitiveErrorCodeRC0.REQUESTED_PROFILE_UNSUPPORTED,
            "",
        ),
        (
            TransitionAccountReconstructionStatusRC0.UNSUPPORTED,
            FiTransitionPrimitiveErrorCodeRC0.MANIFEST_REJECTED,
            "manifest bytes",
        ),
        (
            TransitionAccountReconstructionStatusRC0.UNCHECKABLE,
            FiTransitionPrimitiveErrorCodeRC0.MANIFEST_SCHEMA_UNSUPPORTED,
            "manifest bytes",
        ),
        (
            TransitionAccountReconstructionStatusRC0.UNSUPPORTED,
            FiTransitionPrimitiveErrorCodeRC0.VALIDATION_PROFILE_UNSUPPORTED,
            "not a manifest witness",
        ),
    ],
)
def test_result_rejects_forged_primitive_error_status_or_origin(
    real_manifest_witness: _RealManifestWitness,
    status: TransitionAccountReconstructionStatusRC0,
    error_code: FiTransitionPrimitiveErrorCodeRC0,
    source_excerpt: str,
) -> None:
    with pytest.raises(ValueError):
        FiTransitionReconstructionVerificationResultRC0(
            verification_status=status,
            primitive_manifest_bytes=real_manifest_witness.manifest,
            validation_result=(
                real_manifest_witness.verification.transition_account_validation
            ),
            reconstruction_profile_id=(
                FI_DRAFT_TRANSITION_PRIMITIVE_RECONSTRUCTION_PROFILE_RC0
            ),
            comparison_result=None,
            primitive_error_code=error_code,
            diagnostic="forged primitive boundary result",
            source_excerpt=source_excerpt,
        )


@pytest.mark.parametrize(
    ("field_name", "replacement", "expected_code"),
    [
        (
            "schema",
            "lawvm.fi.pilot.transition_primitive_manifest.rc999",
            FiTransitionPrimitiveErrorCodeRC0.MANIFEST_SCHEMA_UNSUPPORTED,
        ),
        (
            "profile_id",
            "fi.unsupported.transition_primitive.rc999",
            FiTransitionPrimitiveErrorCodeRC0.MANIFEST_PROFILE_UNSUPPORTED,
        ),
    ],
)
def test_total_verifier_types_unsupported_manifest_protocols(
    real_manifest_witness: _RealManifestWitness,
    field_name: str,
    replacement: str,
    expected_code: FiTransitionPrimitiveErrorCodeRC0,
) -> None:
    def alter_protocol(manifest: dict[str, object]) -> None:
        manifest[field_name] = replacement
        manifest["future_schema_field"] = {"shape": "not-rc0"}

    payload = _canonical_mutation(
        real_manifest_witness.manifest,
        alter_protocol,
    )
    result = verify_fi_2000_1021_transition_reconstruction_rc0(
        primitive_manifest_bytes=payload,
        validation_result=(
            real_manifest_witness.verification.transition_account_validation
        ),
    )

    assert (
        result.verification_status
        is TransitionAccountReconstructionStatusRC0.UNSUPPORTED
    )
    assert result.primitive_error_code is expected_code
    assert result.source_excerpt == repr(payload[:160])


def test_total_verifier_does_not_swallow_internal_type_error(
    real_manifest_witness: _RealManifestWitness,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def defective_reconstruction(_manifest: bytes) -> _TransitionAccountRC0:
        raise TypeError("internal reconstruction defect")

    monkeypatch.setattr(
        reconstruction_module,
        "reconstruct_fi_2000_1021_transition_account_rc0",
        defective_reconstruction,
    )

    with pytest.raises(TypeError, match="internal reconstruction defect"):
        verify_fi_2000_1021_transition_reconstruction_rc0(
            primitive_manifest_bytes=real_manifest_witness.manifest,
            validation_result=(
                real_manifest_witness.verification.transition_account_validation
            ),
        )


def test_total_verifier_preserves_excerpt_when_diagnostic_is_long(
    real_manifest_witness: _RealManifestWitness,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    excerpt = "source-byte-witness"

    def rejected_reconstruction(_manifest: bytes) -> _TransitionAccountRC0:
        raise FiTransitionPrimitiveErrorRC0(
            FiTransitionPrimitiveErrorCodeRC0.MANIFEST_REJECTED,
            "x" * 1_000,
            source_excerpt=excerpt,
        )

    monkeypatch.setattr(
        reconstruction_module,
        "reconstruct_fi_2000_1021_transition_account_rc0",
        rejected_reconstruction,
    )
    result = verify_fi_2000_1021_transition_reconstruction_rc0(
        primitive_manifest_bytes=real_manifest_witness.manifest,
        validation_result=(
            real_manifest_witness.verification.transition_account_validation
        ),
    )

    assert (
        result.verification_status
        is TransitionAccountReconstructionStatusRC0.REJECTED
    )
    assert (
        result.primitive_error_code
        is FiTransitionPrimitiveErrorCodeRC0.MANIFEST_REJECTED
    )
    assert len(result.diagnostic) == 400
    assert result.source_excerpt == excerpt


def test_production_verifier_detaches_manifest_before_shadow_execution(
    real_manifest_witness: _RealManifestWitness,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    witness = real_manifest_witness
    request = draft_fixture_module._request()
    agreement = witness.verification.agreement
    events: list[str] = []
    live_builder = (
        reconstruction_module.build_fi_2000_1021_transition_primitive_manifest_rc0
    )

    def observed_builder(
        *,
        observed_input: FiSectionApplyExecutionInput,
        join: FiCandidateApplyJoin,
        transition_context: TransitionContextDescriptorV2,
    ) -> bytes:
        events.append("manifest")
        return live_builder(
            observed_input=observed_input,
            join=join,
            transition_context=transition_context,
        )

    def observed_runner(**_kwargs: object):
        assert events == ["manifest"]
        events.append("shadow")
        return agreement

    monkeypatch.setattr(
        reconstruction_module,
        "build_fi_2000_1021_transition_primitive_manifest_rc0",
        observed_builder,
    )
    monkeypatch.setattr(
        repeated_shadow_module,
        "_invoke_registered_fi_draft_runner",
        observed_runner,
    )
    result = verify_fi_draft_dry_run_transition(
        observed_input=witness.observed_input,
        join=witness.join,
        authorization_assessment=agreement.authorization_assessment,
        assessment_policy=agreement.assessment_policy,
        context=request.ctx,
        amendment_id=request.amendment_id,
        replay_mode=request.replay_mode,
        strict_profile=request.strict_profile,
        transition_context=witness.verification.transition_context,
        selection=witness.verification.selection,
    )

    assert type(result) is FiDryRunTransitionVerified
    assert events[0:2] == ["manifest", "shadow"]
    assert result.transition_primitive_manifest == witness.manifest


def test_production_verifier_accounts_manifest_failure_before_shadow(
    real_manifest_witness: _RealManifestWitness,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    witness = real_manifest_witness
    request = draft_fixture_module._request()
    agreement = witness.verification.agreement

    def failing_builder(
        *,
        observed_input: FiSectionApplyExecutionInput,
        join: FiCandidateApplyJoin,
        transition_context: TransitionContextDescriptorV2,
    ) -> bytes:
        assert observed_input is witness.observed_input
        assert join is witness.join
        assert transition_context is witness.verification.transition_context
        raise ValueError("named primitive manifest failure")

    def forbidden_runner(**_kwargs: object):
        raise AssertionError("shadow runner must not execute after manifest failure")

    monkeypatch.setattr(
        reconstruction_module,
        "build_fi_2000_1021_transition_primitive_manifest_rc0",
        failing_builder,
    )
    monkeypatch.setattr(
        repeated_shadow_module,
        "_invoke_registered_fi_draft_runner",
        forbidden_runner,
    )
    result = verify_fi_draft_dry_run_transition(
        observed_input=witness.observed_input,
        join=witness.join,
        authorization_assessment=agreement.authorization_assessment,
        assessment_policy=agreement.assessment_policy,
        context=request.ctx,
        amendment_id=request.amendment_id,
        replay_mode=request.replay_mode,
        strict_profile=request.strict_profile,
        transition_context=witness.verification.transition_context,
        selection=witness.verification.selection,
    )

    assert type(result) is TransitionAccountPreflightResult
    assert (
        result.rejection.code
        is TransitionAccountPreflightRejectionCode.INPUT_SHAPE_INVALID
    )
    assert result.rejection.carrier_path == "transition_primitive_manifest"
    assert "named primitive manifest failure" in result.rejection.message


def test_manifest_reconstructs_in_a_fresh_process(
    real_manifest_witness: _RealManifestWitness,
    tmp_path: Path,
) -> None:
    manifest_path = tmp_path / "fi-transition-primitives.json"
    manifest_path.write_bytes(real_manifest_witness.manifest)
    script = (
        "from pathlib import Path\n"
        "import sys\n"
        "from lawvm.finland.fi_transition_reconstruction import "
        "reconstruct_fi_2000_1021_transition_account_rc0\n"
        "value = reconstruct_fi_2000_1021_transition_account_rc0("
        "Path(sys.argv[1]).read_bytes())\n"
        "print(value.transition_account_root)\n"
    )

    completed = subprocess.run(
        [sys.executable, "-c", script, str(manifest_path)],
        check=True,
        capture_output=True,
        text=True,
    )

    assert completed.stdout.strip() == (
        real_manifest_witness.proposed_account.transition_account_root
    )


@pytest.mark.parametrize(
    "corrupt",
    [
        lambda payload: b'{"before_state":{},' + payload[1:],
        lambda payload: payload + b"\n",
        lambda _payload: b"\xff",
        lambda _payload: b"x" * (513 * 1024),
    ],
)
def test_decoder_strictly_rejects_hostile_bytes(
    real_manifest_witness: _RealManifestWitness,
    corrupt: Callable[[bytes], bytes],
) -> None:
    with pytest.raises((TypeError, ValueError)):
        reconstruct_fi_2000_1021_transition_account_rc0(
            corrupt(real_manifest_witness.manifest)
        )


def test_decoder_rejects_missing_unknown_and_forbidden_fields(
    real_manifest_witness: _RealManifestWitness,
) -> None:
    def remove_schema(manifest: dict[str, object]) -> None:
        del manifest["schema"]

    def add_unknown(manifest: dict[str, object]) -> None:
        manifest["unknown"] = "value"

    def add_forbidden(manifest: dict[str, object]) -> None:
        manifest["shadow_output"] = {}

    for mutation in (remove_schema, add_unknown, add_forbidden):
        with pytest.raises((TypeError, ValueError)):
            reconstruct_fi_2000_1021_transition_account_rc0(
                _canonical_mutation(real_manifest_witness.manifest, mutation)
            )


@pytest.mark.parametrize(
    "case",
    [
        _TamperCase(
            path=("before_state", "snapshot_root"),
            replacement="sha256:" + ("0" * 64),
        ),
        _TamperCase(
            path=("execution_subject", "execution_subject_root"),
            replacement="sha256:" + ("1" * 64),
        ),
        _TamperCase(
            path=("execution_subject", "members", 0, "member_leaf_hash"),
            replacement="sha256:" + ("2" * 64),
        ),
        _TamperCase(
            path=("transition_context", "transition_context_root"),
            replacement="sha256:" + ("3" * 64),
        ),
        _TamperCase(
            path=("resolver_source", "binding_id"),
            replacement="rb:" + ("4" * 24),
        ),
        _TamperCase(
            path=("legal_operation", "op_id"),
            replacement="op_1",
        ),
        _TamperCase(
            path=(
                "execution_contract",
                "occupancy",
                "allowed_from",
            ),
            replacement=["substantive"],
        ),
        _TamperCase(
            path=(
                "execution_subject",
                "members",
                0,
                "closed_executable_operation",
                "execution_action",
                "action",
            ),
            replacement="INSERT",
        ),
        _TamperCase(
            path=("legal_operation", "payload", "text"),
            replacement="tampered section payload",
        ),
    ],
)
def test_decoder_rejects_load_bearing_semantic_tampering(
    real_manifest_witness: _RealManifestWitness,
    case: _TamperCase,
) -> None:
    def tamper(manifest: dict[str, object]) -> None:
        _replace_nested(manifest, case.path, case.replacement)

    with pytest.raises((TypeError, ValueError)):
        reconstruct_fi_2000_1021_transition_account_rc0(
            _canonical_mutation(real_manifest_witness.manifest, tamper)
        )


def test_profile_and_unavailable_paths_use_core_status_algebra(
    real_manifest_witness: _RealManifestWitness,
) -> None:
    witness = real_manifest_witness

    def alter_profile(manifest: dict[str, object]) -> None:
        manifest["profile_id"] = "fi.unsupported.transition_primitive"

    with pytest.raises(ValueError, match="unsupported profile"):
        reconstruct_fi_2000_1021_transition_account_rc0(
            _canonical_mutation(witness.manifest, alter_profile)
        )

    unavailable = compare_transition_account_reconstruction_rc0(
        proposed_account=witness.proposed_account,
        reconstructed_account=None,
    )
    assert (
        unavailable.reconstruction_status
        is TransitionAccountReconstructionStatusRC0.UNCHECKABLE
    )
    assert tuple(issue.code for issue in unavailable.issues) == (
        TransitionAccountReconstructionIssueCodeRC0.RECONSTRUCTED_ACCOUNT_MISSING,
    )

    unsupported = compare_transition_account_reconstruction_rc0(
        proposed_account=None,
        reconstructed_account=None,
        reconstruction_profile_id="lawvm.unsupported.reconstruction.profile",
    )
    assert (
        unsupported.reconstruction_status
        is TransitionAccountReconstructionStatusRC0.UNSUPPORTED
    )
    assert unsupported.reconstruction_profile_id == (
        TRANSITION_ACCOUNT_RECONSTRUCTION_PROFILE_ID_RC0
    )


def test_core_comparison_rejects_a_distinct_mismatched_account(
    real_manifest_witness: _RealManifestWitness,
) -> None:
    proposed = real_manifest_witness.proposed_account
    roots = list(proposed.category_roots)
    key, _root = roots[-1]
    roots[-1] = (key, proposed.execution_subject_root)
    mismatched = _TransitionAccountRC0(
        execution_subject_root=proposed.execution_subject_root,
        transition_context_root=proposed.transition_context_root,
        category_roots=tuple(roots),
    )

    comparison = compare_transition_account_reconstruction_rc0(
        proposed_account=proposed,
        reconstructed_account=mismatched,
    )
    assert (
        comparison.reconstruction_status
        is TransitionAccountReconstructionStatusRC0.REJECTED
    )
    assert tuple(issue.code for issue in comparison.issues) == (
        TransitionAccountReconstructionIssueCodeRC0.ACCOUNT_MISMATCH,
    )
