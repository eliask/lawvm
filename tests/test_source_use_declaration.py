"""Source-use declaration, assessment, and plan-occurrence seams."""

from dataclasses import replace

import pytest

from lawvm.substrate.roots import leaf_hash
from lawvm.substrate.source_history import SourceAccount, SourceResidualCode
from lawvm.substrate.source_use import (
    SourceUseAssessment,
    SourceUseAssessmentVerdict,
    SourceUseDeclaration,
    SourceUseKind,
    SourceUseOccurrence,
    SourceUseOccurrenceStatus,
    check_source_use_assessment,
    check_source_use_occurrence,
)
from tests.test_source_work_binding import source_account_fixture

def _hash(label: str) -> str:
    return leaf_hash("source-use-declaration-test", {"label": label})


def _declaration(
    *,
    kind: SourceUseKind,
    account: SourceAccount,
    coordinate_id: str,
    revision_id: str,
    manifestation_id: str,
    state_label: str,
) -> SourceUseDeclaration:
    account_head = account.account_head
    return SourceUseDeclaration(
        coordinate_id=coordinate_id,
        revision_id=revision_id,
        manifestation_id=manifestation_id,
        work_binding_assessment_id=_hash("work-binding"),
        use_kind=kind,
        subject_id="ee:section:4",
        state_root=_hash(state_label),
        proposition="ee.source_use.assessment",
        source_account_head=account_head.source_ledger_head,
        source_account_root=account_head.source_account_root,
        policy_id="ee:source-use-policy:v1",
        protocol_id="ee:source-use-protocol:v1",
        declared_by="test-producer",
        declared_at="2026-08-16T00:00:00Z",
        source_evidence_refs=("ee:source:4",),
    )


def _assessment(
    declaration: SourceUseDeclaration,
    *,
    verdict: SourceUseAssessmentVerdict = SourceUseAssessmentVerdict.FIT,
) -> SourceUseAssessment:
    return SourceUseAssessment(
        declaration_id=declaration.declaration_id,
        coordinate_id=declaration.coordinate_id,
        revision_id=declaration.revision_id,
        manifestation_id=declaration.manifestation_id,
        work_binding_assessment_id=declaration.work_binding_assessment_id,
        use_kind=declaration.use_kind,
        subject_id=declaration.subject_id,
        state_root=declaration.state_root,
        proposition=declaration.proposition,
        source_account_head=declaration.source_account_head,
        source_account_root=declaration.source_account_root,
        policy_id=declaration.policy_id,
        protocol_id=declaration.protocol_id,
        verdict=verdict,
        assessed_by="test-reviewer",
        assessed_at="2026-08-16T00:01:00Z",
        source_evidence_refs=("ee:review:4",),
    )


def _occurrence(
    declaration: SourceUseDeclaration,
    assessment: SourceUseAssessment,
    *,
    plan_id: str,
    plan_label: str,
    status: SourceUseOccurrenceStatus = SourceUseOccurrenceStatus.SELECTED,
    decision_reason: str = "",
    alternative_occurrence_ids: tuple[str, ...] = (),
    repeated_from_occurrence_id: str | None = None,
) -> SourceUseOccurrence:
    return SourceUseOccurrence(
        plan_id=plan_id,
        plan_root=_hash(plan_label),
        declaration_id=declaration.declaration_id,
        assessment_id=assessment.assessment_id,
        coordinate_id=declaration.coordinate_id,
        revision_id=declaration.revision_id,
        manifestation_id=declaration.manifestation_id,
        work_binding_assessment_id=declaration.work_binding_assessment_id,
        use_kind=declaration.use_kind,
        subject_id=declaration.subject_id,
        state_root=declaration.state_root,
        proposition=declaration.proposition,
        source_account_head=declaration.source_account_head,
        source_account_root=declaration.source_account_root,
        policy_id=declaration.policy_id,
        protocol_id=declaration.protocol_id,
        status=status,
        decided_by="test-planner",
        decided_at="2026-08-16T00:02:00Z",
        alternative_occurrence_ids=alternative_occurrence_ids,
        decision_reason=decision_reason,
        repeated_from_occurrence_id=repeated_from_occurrence_id,
        source_evidence_refs=("ee:plan:4",),
    )


def test_two_use_propositions_share_revision_but_assess_independently() -> None:
    account, coordinate, revision = source_account_fixture()
    legal = _declaration(
        kind=SourceUseKind.LEGAL_STATE_INPUT,
        account=account,
        coordinate_id=coordinate.coordinate_id,
        revision_id=revision.revision_id,
        manifestation_id=account.manifestations[0].manifestation_id,
        state_label="legal-state",
    )
    comparison = _declaration(
        kind=SourceUseKind.COMPARISON_DISPLAY,
        account=account,
        coordinate_id=coordinate.coordinate_id,
        revision_id=revision.revision_id,
        manifestation_id=account.manifestations[0].manifestation_id,
        state_label="comparison-state",
    )
    legal_assessment = _assessment(legal)
    comparison_assessment = _assessment(comparison)

    assert legal.revision_id == comparison.revision_id
    assert legal.declaration_id != comparison.declaration_id
    assert legal_assessment.assessment_id != comparison_assessment.assessment_id
    assert not check_source_use_assessment(account, legal, legal_assessment)
    assert not check_source_use_assessment(account, comparison, comparison_assessment)
    selected = _occurrence(
        legal,
        legal_assessment,
        plan_id="plan-pilot",
        plan_label="plan-pilot",
    )
    omitted = _occurrence(
        comparison,
        comparison_assessment,
        plan_id="plan-pilot",
        plan_label="plan-pilot",
        status=SourceUseOccurrenceStatus.OMITTED,
        decision_reason="comparison evidence was not selected by this plan",
    )
    assert selected.plan_id == omitted.plan_id
    assert selected.status is SourceUseOccurrenceStatus.SELECTED
    assert omitted.status is SourceUseOccurrenceStatus.OMITTED
    assert not check_source_use_occurrence(legal, legal_assessment, selected)
    assert not check_source_use_occurrence(comparison, comparison_assessment, omitted)
    assert not legal.authorizes_mutation
    assert not legal_assessment.replay_authorized


def test_plan_occurrence_changes_without_rekeying_revision() -> None:
    account, coordinate, revision = source_account_fixture()
    declaration = _declaration(
        kind=SourceUseKind.LEGAL_STATE_INPUT,
        account=account,
        coordinate_id=coordinate.coordinate_id,
        revision_id=revision.revision_id,
        manifestation_id=account.manifestations[0].manifestation_id,
        state_label="legal-state",
    )
    assessment = _assessment(declaration)
    selected = _occurrence(declaration, assessment, plan_id="plan-a", plan_label="plan-a")
    omitted = _occurrence(
        declaration,
        assessment,
        plan_id="plan-b",
        plan_label="plan-b",
        status=SourceUseOccurrenceStatus.OMITTED,
        decision_reason="comparison alternative was withheld",
    )

    assert selected.occurrence_id != omitted.occurrence_id
    assert selected.revision_id == omitted.revision_id == revision.revision_id
    assert not check_source_use_occurrence(declaration, assessment, selected)
    assert not check_source_use_occurrence(declaration, assessment, omitted)


def test_stale_assessment_and_non_fit_selection_remain_typed_residuals() -> None:
    account, coordinate, revision = source_account_fixture()
    declaration = _declaration(
        kind=SourceUseKind.LEGAL_STATE_INPUT,
        account=account,
        coordinate_id=coordinate.coordinate_id,
        revision_id=revision.revision_id,
        manifestation_id=account.manifestations[0].manifestation_id,
        state_label="legal-state",
    )
    stale = replace(
        _assessment(declaration),
        source_account_head=declaration.source_account_head - 1,
        source_account_root=_hash("stale-account"),
    )
    stale_codes = {item.code for item in check_source_use_assessment(account, declaration, stale)}
    assert SourceResidualCode.SOURCE_USE_ACCOUNT_HEAD_MISMATCH in stale_codes
    assert SourceResidualCode.SOURCE_USE_ACCOUNT_ROOT_MISMATCH in stale_codes

    unresolved = _assessment(declaration, verdict=SourceUseAssessmentVerdict.UNRESOLVED)
    selected = _occurrence(declaration, unresolved, plan_id="plan-c", plan_label="plan-c")
    occurrence_codes = {
        item.code for item in check_source_use_occurrence(declaration, unresolved, selected)
    }
    assert SourceResidualCode.SOURCE_USE_OCCURRENCE_NOT_FIT in occurrence_codes

    misbound = replace(_assessment(declaration), subject_id="ee:section:5")
    misbound_occurrence = _occurrence(
        declaration,
        misbound,
        plan_id="plan-misbound",
        plan_label="plan-misbound",
    )
    misbound_codes = {
        item.code
        for item in check_source_use_occurrence(declaration, misbound, misbound_occurrence)
    }
    assert SourceResidualCode.SOURCE_USE_OCCURRENCE_MISMATCH in misbound_codes


def test_occurrence_shape_requires_reason_alternative_and_repeat_predecessor() -> None:
    account, coordinate, revision = source_account_fixture()
    declaration = _declaration(
        kind=SourceUseKind.LEGAL_STATE_INPUT,
        account=account,
        coordinate_id=coordinate.coordinate_id,
        revision_id=revision.revision_id,
        manifestation_id=account.manifestations[0].manifestation_id,
        state_label="legal-state",
    )
    assessment = _assessment(declaration)
    with pytest.raises(ValueError, match="decision reason"):
        _occurrence(
            declaration,
            assessment,
            plan_id="plan-d",
            plan_label="plan-d",
            status=SourceUseOccurrenceStatus.OMITTED,
        )
    with pytest.raises(ValueError, match="alternative"):
        _occurrence(
            declaration,
            assessment,
            plan_id="plan-e",
            plan_label="plan-e",
            status=SourceUseOccurrenceStatus.REPLACED,
            decision_reason="replaced by a later source use",
        )
    with pytest.raises(ValueError, match="predecessor"):
        _occurrence(
            declaration,
            assessment,
            plan_id="plan-f",
            plan_label="plan-f",
            status=SourceUseOccurrenceStatus.REPEATED,
        )
