"""Real FI promotion-path qualification tests for CO5 dependency evidence."""

from __future__ import annotations

from dataclasses import replace as dc_replace

from tests.test_fi_promotion_occupancy import _single_batch_inputs, _replace_rop

from lawvm.core.ir import TargetVersionDependency
from lawvm.core.provenance import compute_source_anchor
from lawvm.finland.promotion_apply_batch import (
    FiPromotionApplyBatchClosed,
    finalize_fi_promotion_apply_batch,
)
from lawvm.finland.promotion_dependency import (
    FiPromotionDependencyBlockerCode,
)


def _closed_dependency_rop():
    rop = _replace_rop(op_id="op:fi:dependency:1")
    legal_operation = rop.op.lo
    assert legal_operation is not None
    source = legal_operation.source
    assert source is not None
    anchor = compute_source_anchor(
        source_artifact_id="fi:dependency-fixture",
        raw_bytes=b"replace section 1",
        clause_text="replace section 1",
    )
    assert anchor is not None
    legal_operation = dc_replace(
        legal_operation,
        group_id="fi:dependency-group",
        source=dc_replace(source, source_anchor=anchor),
        target_version_dependency=TargetVersionDependency(
            source_statute_id="fi:predecessor:1",
            target=legal_operation.target,
            rule_id="fi.test.predecessor.v1",
            source_span=(0, 8),
        ),
    )
    rop.op.lo = legal_operation
    return rop


def test_real_fi_closed_batch_exposes_dependency_blocker_and_exact_rows() -> None:
    subject, population, resolver_evidence, occurrence = _single_batch_inputs(
        rop=_closed_dependency_rop()
    )
    batch = finalize_fi_promotion_apply_batch(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        expected_batch_before=occurrence.before_state,
        occurrences=(occurrence,),
        terminal_residuals=(),
    )

    assert type(batch) is FiPromotionApplyBatchClosed
    evidence = batch.dependency_evidence
    assert evidence.records
    assert evidence.group_rows
    assert evidence.group_rows[0].group_id == "fi:dependency-group"
    assert evidence.conflict_rows == ()
    assert evidence.predecessor_edges == ()
    assert evidence.atomic_commit_proved is False
    assert evidence.authorizes_mutation is False
    assert evidence.replay_authorized is False
    blocker_codes = {blocker.code for blocker in evidence.blockers}
    assert (
        FiPromotionDependencyBlockerCode.GROUP_SUBJECT_DESCRIPTOR_UNAVAILABLE
        in blocker_codes
    )
    assert (
        FiPromotionDependencyBlockerCode.PREDECESSOR_OCCURRENCE_ID_UNAVAILABLE
        in blocker_codes
    )
    assert any(
        blocker.code is FiPromotionDependencyBlockerCode.DEPENDENCY_GRAPH_BLOCKED
        for blocker in evidence.blockers
    )


def test_fi_batch_dependency_property_preserves_sequential_atomic_status() -> None:
    subject, population, resolver_evidence, occurrence = _single_batch_inputs()
    batch = finalize_fi_promotion_apply_batch(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        expected_batch_before=occurrence.before_state,
        occurrences=(occurrence,),
        terminal_residuals=(),
    )

    assert type(batch) is FiPromotionApplyBatchClosed
    evidence = batch.dependency_evidence
    assert evidence.atomic_commit_proved is False
    assert batch.proves_atomic_commit is False
    assert batch.atomic_status.value == "not_applicable"
    assert evidence.status == "blocked"
    assert any(
        blocker.code is FiPromotionDependencyBlockerCode.CLOSED_OPERATION_UNAVAILABLE
        for blocker in evidence.blockers
    )
