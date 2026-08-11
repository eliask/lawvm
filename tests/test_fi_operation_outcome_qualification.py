"""Production-path FI terminal-outcome conservation witnesses."""

from __future__ import annotations

from dataclasses import replace as dc_replace
from typing import cast

import pytest

from tests.test_fi_promotion_occupancy import (
    _single_batch_inputs,
    _single_shadow_request,
    _state,
    _subsection_repeal_rop,
)

from lawvm.core.occupancy import OccupancyClass
from lawvm.finland.apply_resolved_op import run_fi_promotion_shadow_batch
from lawvm.finland.execution_subject_reconcile import FiClaimActionFamily
from lawvm.finland.operation_outcome_qualification import (
    FiOperationOutcomeDisposition,
    FiOperationOutcomeQualificationError,
    FiOperationOutcomeQualificationReport,
    FiOperationOutcomeSubtype,
    FiOperationOutcomeResidualCode,
    qualify_fi_operation_outcomes,
)
from lawvm.finland.promotion_apply_batch import FiPromotionApplyBatchClosed
from lawvm.finland.promotion_apply_occurrence import (
    FiFailedApplyRecord,
    FiPromotionApplyAudit,
    FiPromotionApplyOccurrence,
    FiPromotionApplyExceptionPhase,
    FiPromotionApplyTerminalStatus,
)
from lawvm.finland.promotion_shadow_batch import FiPromotionShadowExecuted
from lawvm.substrate.roots import leaf_hash


def _closed_batch() -> FiPromotionApplyBatchClosed:
    subject, population, resolver_evidence, occurrence = _single_batch_inputs()
    from lawvm.finland.promotion_apply_batch import finalize_fi_promotion_apply_batch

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


def test_live_apply_batch_closes_landed_outcome_without_authority() -> None:
    report = qualify_fi_operation_outcomes(_closed_batch(), strict=True)

    assert report.qualified
    assert report.status == "qualified"
    row = report.rows[0]
    assert row.terminal_status is FiPromotionApplyTerminalStatus.APPLIED
    assert row.member_ordinal == 0
    assert row.apply_sequence_ordinal == 0
    assert row.subject_leaf_hash.startswith("sha256:")
    assert row.disposition is FiOperationOutcomeDisposition.APPLIED
    assert row.subtype is FiOperationOutcomeSubtype.LANDED
    assert row.residuals == ()
    assert report.authorizes_mutation is False
    assert report.replay_authorized is False
    assert report.grants_execution_permit is False


def test_live_no_apply_pass_requires_the_exact_typed_noop_observation() -> None:
    request = _single_shadow_request(
        state=_state(occupancy=OccupancyClass.ABSENT),
        rop=_subsection_repeal_rop(),
        family=FiClaimActionFamily.REPEAL,
    )
    result = run_fi_promotion_shadow_batch(request)
    assert type(result) is FiPromotionShadowExecuted
    batch = result.batch_result
    assert type(batch) is FiPromotionApplyBatchClosed

    report = qualify_fi_operation_outcomes(batch, strict=True)

    row = report.rows[0]
    assert row.terminal_status is FiPromotionApplyTerminalStatus.NO_APPLY_PASS
    assert row.disposition is FiOperationOutcomeDisposition.DECLARED_NOOP
    assert row.subtype is FiOperationOutcomeSubtype.DECLARED_NOOP
    assert row.residuals == ()


def test_failed_and_exception_terminals_are_conserved_as_rejections() -> None:
    base = _closed_batch()
    occurrence = base.ordered_occurrences[0]
    audit = cast(FiPromotionApplyAudit, occurrence.apply_audit)
    failed_audit = dc_replace(
        audit,
        disposition=FiPromotionApplyTerminalStatus.APPLY_FAILED,
    )
    failed_record = FiFailedApplyRecord(
        amendment_id="synthetic/failed",
        description="typed failed candidate",
        reason="target rejected",
        target_section="1",
        target_unit_kind="section",
        target_chapter="",
        target_part="",
        target_subsection="",
        target_item="",
        reason_code="synthetic_target_rejected",
        target_statute_id="synthetic/failed",
    )
    failed_occurrence = dc_replace(
        occurrence,
        terminal_status=FiPromotionApplyTerminalStatus.APPLY_FAILED,
        apply_audit=failed_audit,
        state_identity_changed=False,
        landed_write_evidence=None,
        failed_records=(failed_record,),
    )
    exception_occurrence = dc_replace(
        occurrence,
        terminal_status=FiPromotionApplyTerminalStatus.APPLY_EXCEPTION,
        apply_audit=None,
        state_identity_changed=False,
        landed_write_evidence=None,
        exception_phase=FiPromotionApplyExceptionPhase.POST_WRITE_AUDIT,
        exception_type="ValueError",
        exception_diagnostic="synthetic terminal exception",
    )
    failed_report = qualify_fi_operation_outcomes(
        dc_replace(base, ordered_occurrences=(failed_occurrence,)), strict=True
    )
    exception_report = qualify_fi_operation_outcomes(
        dc_replace(base, ordered_occurrences=(exception_occurrence,)), strict=True
    )

    failed_row = failed_report.rows[0]
    assert failed_row.disposition is FiOperationOutcomeDisposition.REJECTED
    assert failed_row.subtype is FiOperationOutcomeSubtype.FAILED_CANDIDATE_WRITE
    assert failed_row.failed_record_count == 1
    exception_row = exception_report.rows[0]
    assert exception_row.disposition is FiOperationOutcomeDisposition.REJECTED
    assert exception_row.subtype is FiOperationOutcomeSubtype.UNCHECKABLE
    assert exception_row.exception_type == "ValueError"
    assert failed_report.qualified
    assert exception_report.qualified


def test_missing_noop_witness_is_blocked_and_strict_rejected() -> None:
    base = _closed_batch()
    occurrence = base.ordered_occurrences[0]
    audit = cast(FiPromotionApplyAudit, occurrence.apply_audit)
    no_op_audit = dc_replace(
        audit,
        disposition=FiPromotionApplyTerminalStatus.NO_APPLY_PASS,
    )
    missing = dc_replace(
        occurrence,
        terminal_status=FiPromotionApplyTerminalStatus.NO_APPLY_PASS,
        apply_audit=no_op_audit,
        state_identity_changed=False,
        landed_write_evidence=None,
        idempotent_no_write_observation=None,
    )
    batch = dc_replace(base, ordered_occurrences=(missing,))

    report = qualify_fi_operation_outcomes(batch)
    assert not report.qualified
    assert report.status == "blocked"
    assert report.rows[0].residuals[0].code is (
        FiOperationOutcomeResidualCode.IDEMPOTENT_NOOP_WITNESS_MISSING
    )
    with pytest.raises(FiOperationOutcomeQualificationError, match="idempotent_noop_witness_missing"):
        qualify_fi_operation_outcomes(batch, strict=True)


def test_outcome_adapter_rejects_non_closed_batch_subject() -> None:
    with pytest.raises(TypeError):
        qualify_fi_operation_outcomes(cast(FiPromotionApplyBatchClosed, object()))


def test_outcome_adapter_rejects_unowned_occurrence_shape_and_subject_binding() -> None:
    base = _closed_batch()
    with pytest.raises(FiOperationOutcomeQualificationError, match="exact tuple"):
        qualify_fi_operation_outcomes(
            dc_replace(
                base,
                ordered_occurrences=cast(
                    tuple[FiPromotionApplyOccurrence, ...], (object(),)
                ),
            )
        )

    occurrence = base.ordered_occurrences[0]
    object.__setattr__(
        occurrence,
        "execution_subject_root",
        leaf_hash("test.outcome.foreign-subject", "foreign"),
    )
    with pytest.raises(
        FiOperationOutcomeQualificationError,
        match="different execution subject",
    ):
        qualify_fi_operation_outcomes(base)


def test_applied_row_cannot_use_uncheckable_subtype_without_a_residual() -> None:
    report = qualify_fi_operation_outcomes(_closed_batch())
    row = report.rows[0]

    with pytest.raises(
        FiOperationOutcomeQualificationError,
        match="APPLIED terminal requires",
    ):
        dc_replace(
            row,
            subtype=FiOperationOutcomeSubtype.UNCHECKABLE,
            landed_witness_present=False,
        )


def test_direct_report_is_bound_as_evidence_but_cannot_claim_qualified() -> None:
    bound = qualify_fi_operation_outcomes(_closed_batch())
    direct = FiOperationOutcomeQualificationReport(
        execution_subject_root=bound.execution_subject_root,
        rows=bound.rows,
    )

    assert direct.production_batch_bound is False
    assert direct.qualified is False
    assert direct.status == "blocked"
    assert direct.to_canonical_dict()["production_batch_bound"] is False
