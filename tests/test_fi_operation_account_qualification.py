"""Production FI actual-operation account qualification witnesses."""

from __future__ import annotations

from typing import cast

import pytest

from tests.test_fi_promotion_occupancy import _single_batch_inputs

from lawvm.core.operation_account_checker import OperationAccountCheckCode
from lawvm.finland.operation_account_qualification import (
    FiOperationAccountBlockerCode,
    FiOperationAccountQualificationStatus,
    qualify_fi_operation_accounts,
)
from lawvm.finland.promotion_apply_batch import (
    FiPromotionApplyBatchClosed,
    finalize_fi_promotion_apply_batch,
)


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
    report = qualify_fi_operation_accounts(_closed_batch())

    assert report.status is FiOperationAccountQualificationStatus.BLOCKED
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


def test_fi_report_requires_closed_batch_subject() -> None:
    # A missing after-state is not representable by a normal closed occurrence;
    # the adapter refuses an untyped/non-closed subject rather than
    # manufacturing a partial account row.
    with pytest.raises(TypeError):
        qualify_fi_operation_accounts(cast(FiPromotionApplyBatchClosed, object()))
