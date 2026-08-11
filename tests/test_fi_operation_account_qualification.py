"""Production FI actual-operation account qualification witnesses."""

from __future__ import annotations

from typing import cast

import pytest

from tests.test_fi_operation_outcome_qualification import (
    _single_shadow_request,
    _state,
    _subsection_repeal_rop,
)
from tests.test_fi_promotion_occupancy import _single_batch_inputs

from lawvm.core.operation_account_checker import OperationAccountCheckCode
from lawvm.core.occupancy import OccupancyClass
from lawvm.finland.apply_resolved_op import run_fi_promotion_shadow_batch
from lawvm.finland.operation_account_qualification import (
    FiOperationAccountBlockerCode,
    FiOperationAccountQualificationStatus,
    FiOperationAccountQualificationReport,
    qualify_fi_operation_accounts,
)
from lawvm.finland.operation_outcome_qualification import (
    FiOperationOutcomeQualificationReport,
)
from lawvm.finland.execution_subject_reconcile import FiClaimActionFamily
from lawvm.finland.promotion_apply_batch import (
    FiPromotionApplyBatchClosed,
    finalize_fi_promotion_apply_batch,
)
from lawvm.finland.promotion_shadow_batch import FiPromotionShadowExecuted
from lawvm.substrate.roots import leaf_hash


def _closed_batch() -> FiPromotionApplyBatchClosed:
    subject, population, resolver_evidence, occurrence = _single_batch_inputs()
    result = finalize_fi_promotion_apply_batch(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        expected_batch_before=occurrence.before_state,
        occurrences=(occurrence,),
        terminal_residuals=(),
    )
    assert type(result) is FiPromotionApplyBatchClosed
    return result


def test_real_fi_apply_occurrence_is_checked_from_snapshots_and_receipt() -> None:
    batch = _closed_batch()
    report = qualify_fi_operation_accounts(batch)

    assert report.status is FiOperationAccountQualificationStatus.BLOCKED
    assert report.outcome_report_bound
    assert report.outcome_report is not None
    assert report.outcome_report_status == "qualified"
    assert report.outcome_report_root == report.outcome_report.report_root
    assert batch.operation_outcome_qualification.report_root == report.outcome_report_root
    assert batch.operation_account_qualification.report_root == report.report_root
    assert report.authorizes_mutation is False
    assert report.replay_authorized is False
    assert report.grants_execution_permit is False
    assert len(report.rows) == 1
    row = report.rows[0]
    # The FI fixture's operation source does not carry a stable source anchor;
    # the independent checker preserves that identity gap instead of inventing
    # an effect/occurrence identity from the operation id.
    assert row.checker_status.value == "uncheckable"
    assert OperationAccountCheckCode.IDENTITY_UNRESOLVED in row.residual_codes
    assert row.blocker_codes == (FiOperationAccountBlockerCode.CHECKER_RESIDUAL,)
    assert row.before_state_root
    assert row.after_state_root
    assert row.receipt_op_id == row.operation_id


def test_non_landed_account_retains_outcome_owner_and_account_fact_blocker() -> None:
    request = _single_shadow_request(
        state=_state(occupancy=OccupancyClass.ABSENT),
        rop=_subsection_repeal_rop(),
        family=FiClaimActionFamily.REPEAL,
    )
    result = run_fi_promotion_shadow_batch(request)
    assert type(result) is FiPromotionShadowExecuted
    batch = result.batch_result
    assert type(batch) is FiPromotionApplyBatchClosed

    report = qualify_fi_operation_accounts(batch)

    assert report.outcome_report_bound
    assert report.outcome_report_status == "qualified"
    assert report.rows[0].blocker_codes == (
        FiOperationAccountBlockerCode.NON_LANDED_ACCOUNT_FACTS_OWNER_MISSING,
    )


def test_account_report_rejects_unbound_outcome_crosswalk() -> None:
    account_report = qualify_fi_operation_accounts(_closed_batch())
    outcome_report = account_report.outcome_report
    assert outcome_report is not None
    unbound = FiOperationOutcomeQualificationReport(
        execution_subject_root=outcome_report.execution_subject_root,
        rows=outcome_report.rows,
    )

    with pytest.raises(
        ValueError,
        match="must be bound to a production FI batch",
    ):
        FiOperationAccountQualificationReport(
            execution_subject_root=account_report.execution_subject_root,
            rows=account_report.rows,
            _outcome_report=unbound,
        )


def test_account_report_rejects_foreign_outcome_subject() -> None:
    account_report = qualify_fi_operation_accounts(_closed_batch())
    outcome_report = account_report.outcome_report
    assert outcome_report is not None
    object.__setattr__(
        outcome_report,
        "execution_subject_root",
        leaf_hash("test.fi.account.outcome.foreign", "subject"),
    )
    object.__setattr__(
        outcome_report,
        "report_root",
        outcome_report.recompute_report_root(),
    )

    with pytest.raises(ValueError, match="different execution subject"):
        FiOperationAccountQualificationReport(
            execution_subject_root=account_report.execution_subject_root,
            rows=account_report.rows,
            _outcome_report=outcome_report,
        )


def test_account_report_rejects_stale_outcome_root() -> None:
    account_report = qualify_fi_operation_accounts(_closed_batch())
    outcome_report = account_report.outcome_report
    assert outcome_report is not None
    object.__setattr__(
        outcome_report,
        "report_root",
        leaf_hash("test.fi.account.outcome.stale", "root"),
    )

    with pytest.raises(ValueError, match="root does not match"):
        FiOperationAccountQualificationReport(
            execution_subject_root=account_report.execution_subject_root,
            rows=account_report.rows,
            _outcome_report=outcome_report,
        )


def test_account_adapter_rejects_supplied_outcome_report_for_other_batch() -> None:
    account_report = qualify_fi_operation_accounts(_closed_batch())
    outcome_report = account_report.outcome_report
    assert outcome_report is not None
    object.__setattr__(
        outcome_report,
        "report_root",
        leaf_hash("test.fi.account.outcome.foreign-batch", "root"),
    )

    with pytest.raises(
        ValueError,
        match="does not reproduce the exact FI batch outcomes",
    ):
        qualify_fi_operation_accounts(
            _closed_batch(), outcome_report=outcome_report
        )


def test_fi_report_requires_closed_batch_subject() -> None:
    # A missing after-state is not representable by a normal closed occurrence;
    # the adapter refuses an untyped/non-closed subject rather than
    # manufacturing a partial account row.
    with pytest.raises(TypeError):
        qualify_fi_operation_accounts(cast(FiPromotionApplyBatchClosed, object()))
