"""Production-path guard-liveness tests for the independent CNF checker."""

from dataclasses import replace
from types import SimpleNamespace
from typing import cast

import pytest

from lawvm.core.cnf_checker import (
    CNFExpectedUniverse,
    CNFIndependentCheckCode,
    CNFIndependentCheckResult,
    CNFIndependentCheckStatus,
    check_cnf_projection_against_expected,
)
from lawvm.core.cnf_foundation import (
    CNFDisposition,
    CNFIntrinsicIdentity,
    CNFProfile,
    CNFSelectedState,
    CNFSelectedStateContext,
    CNFStateUnit,
    CNFStatus,
    check_cnf_projection,
    project_selected_state,
)
from lawvm.core.public_claim_evaluation import (
    AtomicClaimKind,
    ClaimContext,
    ContextBinding,
    ContextKind,
    EvaluationVerdict,
    EvaluatorPolicyBinding,
    PublicClaimEvaluationError,
    evaluate_cnf_projection_fact,
)
from lawvm.substrate.roots import leaf_hash

def _root(domain: str, value: str = "x") -> str:
    return leaf_hash(domain, value)


def _bundle(units: tuple[CNFStateUnit, ...] | None = None):
    profile = CNFProfile.conservative()
    context = CNFSelectedStateContext(
        jurisdiction="zz",
        frontend_id="synthetic",
        work_id="zz:work",
        as_of="2025-01-01",
        applicability_id="all",
        language="und",
        branch_id="main",
        selected_source_id="source:1",
        history_head=_root("history"),
        source_account_head=_root("source-account"),
        transition_account_head=_root("transition-account"),
    )
    selected = CNFSelectedState(
        context=context,
        context_root=context.context_root(),
        profile_id=profile.profile_id,
        profile_root=profile.profile_root(),
        legal_state_root=_root("legal-state"),
        units=units
        if units is not None
        else (
            CNFStateUnit.build(
                identity=CNFIntrinsicIdentity("entity:one", "inc:one"),
                kind="section",
                label="1",
                order_key="1",
                text_payload="typed state",
            ),
        ),
    )
    return project_selected_state(selected, profile), selected, profile


def _projection():
    projection, _selected, profile = _bundle()
    return projection, profile


def _expected(projection):
    body = {
        "schema": "lawvm.cnf.independent_expected_universe.v1",
        "context_root": projection.context_root,
        "profile_root": projection.profile_root,
        "selected_state_root": projection.selected_state_root,
        "status": projection.status,
        "input_unit_hashes": [item.input_unit_hash for item in projection.dispositions],
        "disposition_hashes": [item.disposition_hash() for item in projection.dispositions],
        "output_unit_hashes": [item.output_unit_hash() for item in projection.projected_units],
        "witness_ids": [item.witness_id() for item in projection.witnesses],
        "residual_ids": [item.residual_id for item in projection.residuals],
        "account_root": projection.account_root,
        "cnf_root": projection.cnf_root(),
    }
    return CNFExpectedUniverse(
        context_root=projection.context_root,
        profile_root=projection.profile_root,
        selected_state_root=projection.selected_state_root,
        status=projection.status,
        input_unit_hashes=tuple(body["input_unit_hashes"]),
        disposition_hashes=tuple(body["disposition_hashes"]),
        output_unit_hashes=tuple(body["output_unit_hashes"]),
        witness_ids=tuple(body["witness_ids"]),
        residual_ids=tuple(body["residual_ids"]),
        account_root=projection.account_root,
        cnf_root=projection.cnf_root(),
        expected_universe_root=leaf_hash("lawvm.cnf.independent_expected_universe.v1", body),
    )


def test_independent_checker_is_live_on_constructive_production_path() -> None:
    projection, _profile = _projection()
    result = check_cnf_projection_against_expected(projection, _expected(projection))
    assert result.status is CNFIndependentCheckStatus.VERIFIED
    assert result.valid()
    assert result.authorizes_mutation is False


def test_expected_universe_mutation_is_not_hidden_by_recomputed_population() -> None:
    projection, _profile = _projection()
    expected = _expected(projection)
    tampered = replace(expected, expected_universe_root=_root("forged-universe"))
    result = check_cnf_projection_against_expected(projection, tampered)
    assert result.status is CNFIndependentCheckStatus.MISMATCH
    assert result.has_code(CNFIndependentCheckCode.EXPECTED_UNIVERSE_ROOT_MISMATCH)


def test_checker_result_maps_through_public_claim_adapter_without_authority() -> None:
    projection, _profile = _projection()
    check = check_cnf_projection_against_expected(projection, _expected(projection))
    context = ClaimContext(
        ContextKind.WORK_TEXT_STATE,
        (ContextBinding("subject_root", _root("subject")),),
    )
    evaluator = EvaluatorPolicyBinding(
        AtomicClaimKind.PROJECTION_DERIVATION_VERIFIED,
        "lawvm.test.cnf-checker:v1",
        _root("cnf-checker-contract"),
    )
    result = evaluate_cnf_projection_fact(context, evaluator, check)
    # A checker result has no public-claim crosswalk binding for the exact
    # selected-state/profile/contract context yet; it is not a computed public
    # proposition even when the independent population comparison matches.
    assert result.verdict is EvaluationVerdict.NOT_COMPUTED
    assert "cnf_checker_result_owner_missing" in result.reason_codes
    assert result.authorizes_mutation is False


def test_public_cnf_adapter_rejects_forged_verified_result_without_context_owner() -> None:
    # A directly constructed VERIFIED checker carrier is still only a producer
    # observation.  A minimal public context supplies no exact
    # selected-state/profile/checker crosswalk, so the adapter must retain a
    # typed NOT_COMPUTED result rather than establish the public atom.
    check = CNFIndependentCheckResult(
        status=CNFIndependentCheckStatus.VERIFIED,
        issues=(),
        expected_universe_root=_root("forged-expected-universe"),
        actual_universe_root=_root("forged-actual-universe"),
        expected_account_root=_root("forged-expected-account"),
        actual_account_root=_root("forged-actual-account"),
        expected_cnf_root=_root("forged-expected-cnf"),
        actual_cnf_root=_root("forged-actual-cnf"),
    )
    context = ClaimContext(
        ContextKind.WORK_TEXT_STATE,
        (ContextBinding("subject_root", _root("subject")),),
    )
    evaluator = EvaluatorPolicyBinding(
        AtomicClaimKind.PROJECTION_DERIVATION_VERIFIED,
        "lawvm.test.cnf-checker:v1",
        _root("cnf-checker-contract"),
    )

    result = evaluate_cnf_projection_fact(context, evaluator, check)

    assert result.verdict is EvaluationVerdict.NOT_COMPUTED
    assert result.reason_codes == ("cnf_checker_result_owner_missing",)
    assert result.authorizes_mutation is False


def test_public_adapter_rejects_stale_independent_check_result_root() -> None:
    projection, _profile = _projection()
    check = check_cnf_projection_against_expected(projection, _expected(projection))
    object.__setattr__(check, "status", CNFIndependentCheckStatus.MISMATCH)
    context = ClaimContext(
        ContextKind.WORK_TEXT_STATE,
        (ContextBinding("subject_root", _root("subject")),),
    )
    evaluator = EvaluatorPolicyBinding(
        AtomicClaimKind.PROJECTION_DERIVATION_VERIFIED,
        "lawvm.test.cnf-checker:v1",
        _root("cnf-checker-contract"),
    )
    result = evaluate_cnf_projection_fact(context, evaluator, check)
    assert result.verdict is EvaluationVerdict.INVALID
    assert result.reason_codes == ("cnf_check_result_root_mismatch",)


def test_public_cnf_adapter_enforces_exact_context_and_evaluator_waists() -> None:
    projection, _profile = _projection()
    check = check_cnf_projection_against_expected(projection, _expected(projection))
    context = ClaimContext(
        ContextKind.WORK_TEXT_STATE,
        (ContextBinding("subject_root", _root("subject")),),
    )
    evaluator = EvaluatorPolicyBinding(
        AtomicClaimKind.PROJECTION_DERIVATION_VERIFIED,
        "lawvm.test.cnf-checker:v1",
        _root("cnf-checker-contract"),
    )

    with pytest.raises(PublicClaimEvaluationError, match="exactly ClaimContext"):
        evaluate_cnf_projection_fact(
            cast(ClaimContext, SimpleNamespace(context_id=context.context_id)),
            evaluator,
            check,
        )
    with pytest.raises(
        PublicClaimEvaluationError,
        match="exactly EvaluatorPolicyBinding",
    ):
        evaluate_cnf_projection_fact(
            context,
            cast(
                EvaluatorPolicyBinding,
                SimpleNamespace(atom=evaluator.atom),
            ),
            check,
        )


def test_forged_blocked_status_without_blocking_population_is_not_valid() -> None:
    """Status blocked, null cnf_root, retained dispositions, and no residuals.

    That shape is not a producer blocked account. The in-process checker
    already rejects it. The independent checker must not report it valid.
    """

    projection, selected, profile = _bundle()
    assert projection.status == CNFStatus.COMPLETE.value
    assert projection.cnf_root() is not None
    assert projection.residuals == ()
    assert all(
        record.disposition != CNFDisposition.BLOCKED.value
        for record in projection.dispositions
    )
    forged_account = replace(
        projection.account,
        status=CNFStatus.BLOCKED.value,
        cnf_root=None,
    )
    forged = replace(
        projection,
        status=CNFStatus.BLOCKED.value,
        account=forged_account,
    )
    in_process = check_cnf_projection(forged, selected, profile)
    independent = check_cnf_projection_against_expected(forged, _expected(forged))
    assert in_process.valid() is False
    assert "CNF.ACCOUNT_ROOT_MISMATCH" in {item.code for item in in_process.issues}
    assert independent.valid() is False
    assert independent.status is CNFIndependentCheckStatus.MISMATCH
    assert independent.has_code(CNFIndependentCheckCode.ACCOUNT_ROOT_MISMATCH)
    assert independent.has_code(CNFIndependentCheckCode.CNF_ROOT_MISMATCH)

    clean = check_cnf_projection(projection, selected, profile)
    agreed = check_cnf_projection_against_expected(projection, _expected(projection))
    assert clean.valid() is True
    assert clean.blocked() is False
    assert agreed.status is CNFIndependentCheckStatus.VERIFIED
    assert agreed.valid() is True


def test_real_blocked_projection_stays_blocked_on_both_checkers() -> None:
    projection, selected, profile = _bundle(
        (
            CNFStateUnit.build(
                identity=CNFIntrinsicIdentity("unknown", "inc:unknown"),
                kind="unowned-kind",
                label="1",
                order_key="1",
            ),
        )
    )
    assert projection.status == CNFStatus.BLOCKED.value
    assert projection.cnf_root() is None
    assert projection.residuals
    assert any(
        record.disposition == CNFDisposition.BLOCKED.value
        for record in projection.dispositions
    )
    in_process = check_cnf_projection(projection, selected, profile)
    independent = check_cnf_projection_against_expected(projection, _expected(projection))
    assert in_process.valid() is True
    assert in_process.blocked() is True
    assert independent.status is CNFIndependentCheckStatus.BLOCKED
    assert independent.valid() is True
    assert independent.issues == ()
