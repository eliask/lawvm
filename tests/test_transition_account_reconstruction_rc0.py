"""Hostile pins for the private, non-authorizing RC0 reconstruction algebra."""

from __future__ import annotations

import hashlib
from dataclasses import replace
from typing import cast

import pytest

from lawvm.core.promotion_chain_carriers import transition_account
from lawvm.core.promotion_chain_carriers.transition_account import (
    TransitionAccountLeafKind,
    _TransitionAccountRC0,
)
from lawvm.core.promotion_chain_carriers.transition_account_reconstruction import (
    TRANSITION_ACCOUNT_RECONSTRUCTION_COMPARISON_RULE_ID_RC0,
    TRANSITION_ACCOUNT_RECONSTRUCTION_PROFILE_ID_RC0,
    TransitionAccountReconstructionIssueCodeRC0,
    TransitionAccountReconstructionIssueRC0,
    TransitionAccountReconstructionResultRC0,
    TransitionAccountReconstructionStatusRC0,
    compare_transition_account_reconstruction_rc0,
)


def _hash(value: str) -> str:
    return "sha256:" + hashlib.sha256(value.encode("utf-8")).hexdigest()


def _account(seed: str) -> _TransitionAccountRC0:
    return _TransitionAccountRC0(
        execution_subject_root=_hash(f"{seed}:subject"),
        transition_context_root=_hash(f"{seed}:context"),
        category_roots=tuple(
            (kind.value, _hash(f"{seed}:{kind.value}"))
            for kind in TransitionAccountLeafKind
        ),
    )


def _decoded_account(seed: str) -> _TransitionAccountRC0:
    source = _account(seed)
    return _TransitionAccountRC0.from_canonical_bytes(
        source.to_canonical_bytes()
    )


def test_private_rc0_rename_preserves_codec_and_stays_out_of_public_surface() -> None:
    value = _account("rename")
    payload = value.to_canonical_bytes()

    assert _TransitionAccountRC0.from_canonical_bytes(payload) == value
    assert not hasattr(transition_account, "_TransitionAccountContentValueRC0")
    assert "_TransitionAccountRC0" not in transition_account.__all__
    assert value.schema == "lawvm.transition_account_content.rc0"


def test_distinct_equal_accounts_are_verified_only_by_final_exact_comparison() -> None:
    proposed = _decoded_account("equal")
    reconstructed = _account("equal")

    assert proposed is not reconstructed
    assert proposed == reconstructed

    result = compare_transition_account_reconstruction_rc0(
        proposed_account=proposed,
        reconstructed_account=reconstructed,
    )

    assert (
        result.reconstruction_status
        is TransitionAccountReconstructionStatusRC0.VERIFIED
    )
    assert result.issues == ()
    assert result.proposed_account_root == proposed.transition_account_root
    assert (
        result.reconstructed_account_root
        == reconstructed.transition_account_root
    )
    assert (
        result.comparison_rule_id
        == TRANSITION_ACCOUNT_RECONSTRUCTION_COMPARISON_RULE_ID_RC0
    )
    assert (
        result.reconstruction_profile_id
        == TRANSITION_ACCOUNT_RECONSTRUCTION_PROFILE_ID_RC0
    )
    assert result.authorizes_mutation is False
    assert result.proves_validation is False
    assert result.proves_independent_reconstruction is False


def test_mismatched_accounts_are_rejected_with_one_exact_issue() -> None:
    result = compare_transition_account_reconstruction_rc0(
        proposed_account=_decoded_account("proposed"),
        reconstructed_account=_account("reconstructed"),
    )

    assert (
        result.reconstruction_status
        is TransitionAccountReconstructionStatusRC0.REJECTED
    )
    assert tuple(issue.code for issue in result.issues) == (
        TransitionAccountReconstructionIssueCodeRC0.ACCOUNT_MISMATCH,
    )
    assert result.issues[0].carrier_path == "transition_account"
    assert result.proposed_account_root != result.reconstructed_account_root


def test_comparison_rejects_wrong_exact_account_types_and_stale_roots() -> None:
    proposed = _decoded_account("exact-type")
    reconstructed = _account("exact-type")

    class AccountSubclass(_TransitionAccountRC0):
        pass

    subclass = AccountSubclass(
        execution_subject_root=reconstructed.execution_subject_root,
        transition_context_root=reconstructed.transition_context_root,
        category_roots=reconstructed.category_roots,
    )
    with pytest.raises(
        TypeError,
        match="reconstructed_account must be exactly _TransitionAccountRC0",
    ):
        compare_transition_account_reconstruction_rc0(
            proposed_account=proposed,
            reconstructed_account=subclass,
        )

    with pytest.raises(
        TypeError,
        match="proposed_account must be exactly _TransitionAccountRC0",
    ):
        compare_transition_account_reconstruction_rc0(
            proposed_account=cast(_TransitionAccountRC0, object()),
            reconstructed_account=reconstructed,
        )

    object.__setattr__(
        reconstructed,
        "transition_account_root",
        _hash("stale-root"),
    )
    with pytest.raises(
        ValueError,
        match="stale transition-account root",
    ):
        compare_transition_account_reconstruction_rc0(
            proposed_account=proposed,
            reconstructed_account=reconstructed,
        )


def test_missing_accounts_use_only_explicit_uncheckable_paths() -> None:
    both_missing = compare_transition_account_reconstruction_rc0(
        proposed_account=None,
        reconstructed_account=None,
    )
    assert (
        both_missing.reconstruction_status
        is TransitionAccountReconstructionStatusRC0.UNCHECKABLE
    )
    assert tuple(issue.code for issue in both_missing.issues) == (
        TransitionAccountReconstructionIssueCodeRC0.PROPOSED_ACCOUNT_MISSING,
        TransitionAccountReconstructionIssueCodeRC0.RECONSTRUCTED_ACCOUNT_MISSING,
    )
    assert tuple(issue.carrier_path for issue in both_missing.issues) == (
        "proposed_account",
        "reconstructed_account",
    )

    proposed = _decoded_account("missing")
    missing_reconstruction = (
        TransitionAccountReconstructionResultRC0.uncheckable_missing(
            proposed_account=proposed,
            reconstructed_account=None,
        )
    )
    assert (
        missing_reconstruction.reconstruction_status
        is TransitionAccountReconstructionStatusRC0.UNCHECKABLE
    )
    assert tuple(issue.code for issue in missing_reconstruction.issues) == (
        TransitionAccountReconstructionIssueCodeRC0.RECONSTRUCTED_ACCOUNT_MISSING,
    )
    assert missing_reconstruction.proposed_account_root is not None
    assert missing_reconstruction.reconstructed_account_root is None

    with pytest.raises(
        ValueError,
        match="requires at least one absent account",
    ):
        TransitionAccountReconstructionResultRC0.uncheckable_missing(
            proposed_account=proposed,
            reconstructed_account=_account("missing"),
        )


def test_same_instance_is_uncheckable_not_reconstruction_verification() -> None:
    account = _decoded_account("same-instance")
    result = compare_transition_account_reconstruction_rc0(
        proposed_account=account,
        reconstructed_account=account,
    )

    assert (
        result.reconstruction_status
        is TransitionAccountReconstructionStatusRC0.UNCHECKABLE
    )
    assert tuple(issue.code for issue in result.issues) == (
        TransitionAccountReconstructionIssueCodeRC0.RECONSTRUCTED_ACCOUNT_NOT_DISTINCT,
    )
    assert result.proposed_account_root == result.reconstructed_account_root


def test_unsupported_profile_has_an_explicit_non_comparing_path() -> None:
    unsupported_profile = "lawvm.transition_account_reconstruction.unknown.rc9"
    result = compare_transition_account_reconstruction_rc0(
        proposed_account=None,
        reconstructed_account=None,
        reconstruction_profile_id=unsupported_profile,
    )

    assert (
        result.reconstruction_status
        is TransitionAccountReconstructionStatusRC0.UNSUPPORTED
    )
    assert result.proposed_account_root is None
    assert result.reconstructed_account_root is None
    assert tuple(issue.code for issue in result.issues) == (
        TransitionAccountReconstructionIssueCodeRC0.RECONSTRUCTION_PROFILE_UNSUPPORTED,
    )
    assert result.issues[0].requested_profile_id == unsupported_profile
    assert result.issues[0].carrier_path == "reconstruction_profile_id"

    assert (
        TransitionAccountReconstructionResultRC0.unsupported_profile(
            unsupported_profile
        )
        == result
    )
    with pytest.raises(
        ValueError,
        match="cannot name the supported RC0 profile",
    ):
        TransitionAccountReconstructionResultRC0.unsupported_profile(
            TRANSITION_ACCOUNT_RECONSTRUCTION_PROFILE_ID_RC0
        )


def test_issue_and_result_constructors_reject_malformed_exact_types() -> None:
    root = _account("constructor").transition_account_root
    mismatch = TransitionAccountReconstructionIssueRC0(
        code=TransitionAccountReconstructionIssueCodeRC0.ACCOUNT_MISMATCH
    )

    with pytest.raises(TypeError, match="issue code must be the exact RC0 enum"):
        TransitionAccountReconstructionIssueRC0(
            code=cast(
                TransitionAccountReconstructionIssueCodeRC0,
                "ACCOUNT_MISMATCH",
            ),
        )
    with pytest.raises(
        ValueError,
        match="only unsupported-profile issues",
    ):
        TransitionAccountReconstructionIssueRC0(
            code=TransitionAccountReconstructionIssueCodeRC0.ACCOUNT_MISMATCH,
            requested_profile_id="lawvm.unexpected.profile.rc0",
        )
    with pytest.raises(TypeError, match="status must be the exact RC0 enum"):
        TransitionAccountReconstructionResultRC0(
            reconstruction_status=cast(
                TransitionAccountReconstructionStatusRC0,
                "VERIFIED",
            ),
            proposed_account_root=root,
            reconstructed_account_root=root,
            issues=(),
        )
    with pytest.raises(TypeError, match="exact tuple of RC0 issues"):
        TransitionAccountReconstructionResultRC0(
            reconstruction_status=(
                TransitionAccountReconstructionStatusRC0.VERIFIED
            ),
            proposed_account_root=root,
            reconstructed_account_root=root,
            issues=cast(
                tuple[TransitionAccountReconstructionIssueRC0, ...],
                [],
            ),
        )
    with pytest.raises(ValueError, match="VERIFIED requires equal present roots"):
        TransitionAccountReconstructionResultRC0(
            reconstruction_status=(
                TransitionAccountReconstructionStatusRC0.VERIFIED
            ),
            proposed_account_root=root,
            reconstructed_account_root=root,
            issues=(mismatch,),
        )
    with pytest.raises(
        ValueError,
        match="REJECTED requires unequal present roots",
    ):
        TransitionAccountReconstructionResultRC0(
            reconstruction_status=(
                TransitionAccountReconstructionStatusRC0.REJECTED
            ),
            proposed_account_root=root,
            reconstructed_account_root=root,
            issues=(mismatch,),
        )

    verified = TransitionAccountReconstructionResultRC0(
        reconstruction_status=(
            TransitionAccountReconstructionStatusRC0.VERIFIED
        ),
        proposed_account_root=root,
        reconstructed_account_root=root,
        issues=(),
    )
    with pytest.raises(ValueError, match="wrong RC0 rule"):
        replace(verified, comparison_rule_id="lawvm.forged.rule.rc0")
    with pytest.raises(ValueError, match="wrong RC0 profile"):
        replace(verified, reconstruction_profile_id="lawvm.forged.profile.rc0")
