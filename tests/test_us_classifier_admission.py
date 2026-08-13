"""Stage 6: U.S. classifier admission and manifestation adjudication."""

from __future__ import annotations

from dataclasses import replace

import pytest

from lawvm.us_federal.classifier_admission import (
    CanaryDisposition,
    ClassifierAdmissionStatus,
    ClassifierCanaryKind,
    HeldOutResult,
    SourceTruncationKind,
    USClassifierProjectionProof,
    USSourceTruncationEvidence,
    audit_source_truncated_payload,
    digest_text,
    evaluate_classifier_admission,
    evaluate_classifier_matrix,
    evaluate_classifier_matrix_from_measurement,
    inventory_us_classifier_rules,
    seed_us_classifier_canaries,
    source_truncation_evidence_digest,
)
from lawvm.us_federal.source_account import (
    USSourceManifestation,
    USSourceRequest,
    USSourceRole,
    USSourceStatus,
)
from lawvm.us_federal.measurement import (
    MEASUREMENT_SCHEMA,
    MeasurementParity,
    MeasurementSummary,
    USMeasurementAccount,
)


def _manifestation(
    source_id: str,
    role: USSourceRole,
    *,
    relation_to: str = "",
) -> USSourceManifestation:
    request = USSourceRequest(
        source_id=source_id,
        locator=f"us://test/{source_id}",
        role=role,
        relation_to=relation_to,
    )
    return USSourceManifestation(
        request=request,
        status=USSourceStatus.AVAILABLE,
        digest="sha256:" + "a" * 64,
        byte_length=1,
    )


def _single_rule_and_canaries():
    rule = inventory_us_classifier_rules()[0]
    canaries = tuple(
        canary
        for canary in seed_us_classifier_canaries((rule,))
    )
    return rule, canaries


def _proof(rule_id: str, *, projected: str = "after") -> USClassifierProjectionProof:
    return USClassifierProjectionProof(
        rule_id=rule_id,
        materialized_digest=digest_text("before"),
        projected_digest=digest_text(projected),
        oracle_digest=digest_text("after"),
        transformation_witness="one exact comparison projection",
        closes_complete_residual=True,
    )


def _truncation_evidence(
    *,
    primary_manifestation_truncated: bool = False,
    alternate_manifestation_complete: bool = True,
    extractor_truncated: bool = False,
    selector_error: bool = False,
    compound_omission: bool = False,
    other_event_oracle_content: bool = False,
    alternate: USSourceManifestation | None = None,
) -> USSourceTruncationEvidence:
    primary = _manifestation("primary", USSourceRole.PUBLIC_LAW_USLM)
    alternate = _manifestation(
        "alternate",
        USSourceRole.SLIP_LAW_HTML,
        relation_to="primary",
    )
    return USSourceTruncationEvidence(
        section_key="11:1228",
        primary=primary,
        alternate=alternate or _manifestation(
            "alternate", USSourceRole.SLIP_LAW_HTML, relation_to="primary"
        ),
        relationship_proved=True,
        primary_manifestation_truncated=primary_manifestation_truncated,
        alternate_manifestation_complete=alternate_manifestation_complete,
        extractor_truncated=extractor_truncated,
        selector_error=selector_error,
        compound_omission=compound_omission,
        other_event_oracle_content=other_event_oracle_content,
        primary_payload_digest=digest_text("primary payload"),
        alternate_payload_digest=digest_text("alternate payload"),
        witness="typed source span and related official manifestation",
    )


def test_inventory_has_complete_matrix_fields_and_seeded_canaries() -> None:
    rules = inventory_us_classifier_rules()
    assert len(rules) >= 10
    assert len({rule.rule_id for rule in rules}) == len(rules)
    canaries = seed_us_classifier_canaries(rules)
    assert len(canaries) == len(rules) * 3
    assert all(rule.held_out_result is HeldOutResult.UNASSESSED for rule in rules)
    assert all(canary.accepted for canary in canaries)


def test_admission_requires_complete_proof_parity_and_held_out_gate() -> None:
    rule, canaries = _single_rule_and_canaries()
    proof = _proof(rule.rule_id)
    result = evaluate_classifier_admission(
        rule,
        canaries,
        proof,
        compact_full_parity_proven=True,
    )
    assert result.status is ClassifierAdmissionStatus.HELD_OUT
    assert result.failure_rule_ids
    assert not result.replay_authorized
    assert not result.execution_authorized


def test_admitted_projection_still_cannot_authorize_replay() -> None:
    rule, canaries = _single_rule_and_canaries()
    rule = replace(rule, held_out_result=HeldOutResult.CLOSED)
    proof = _proof(rule.rule_id)
    result = evaluate_classifier_admission(
        rule,
        canaries,
        proof,
        compact_full_parity_proven=True,
    )
    assert result.status is ClassifierAdmissionStatus.ADMITTED
    assert result.admitted
    assert not result.replay_authorized
    matrix = evaluate_classifier_matrix(
        (rule,),
        canaries,
        {rule.rule_id: proof},
        compact_full_parity_proven=True,
    )
    assert matrix.admitted_rule_ids == (rule.rule_id,)
    assert matrix.false_accept_count == 0
    assert matrix.to_jsonable()["replay_authorized"] is False


def test_classifier_matrix_reads_parity_from_typed_measurement_account() -> None:
    rule, canaries = _single_rule_and_canaries()
    rule = replace(rule, held_out_result=HeldOutResult.CLOSED)
    proof = _proof(rule.rule_id)
    summary = MeasurementSummary(
        windows_total=0,
        windows_evaluated=0,
        windows_skipped=0,
        windows_partial=0,
        windows_blocked=0,
        oracle_changed_sections=0,
        claimed_sections=0,
        agreements=0,
        raw_firings=0,
        unique_source_occurrences=0,
        incomplete_source_occurrences=0,
        source_requested=0,
        source_available=0,
        source_unavailable=0,
        source_status_counts=(),
        disposition_counts=(),
        operation_family_counts=(),
        title_class_counts=(),
    )
    measurement = USMeasurementAccount(
        schema=MEASUREMENT_SCHEMA,
        commit="synthetic",
        corpus_digest="sha256:" + "a" * 64,
        archive_digest="sha256:" + "b" * 64,
        command="synthetic",
        windows=(),
        rows=(),
        summary=summary,
        compact_rows=(),
        compact_full_parity=MeasurementParity(
            rule_id="us_measurement_compact_full_parity",
            full_row_count=0,
            compact_row_count=0,
        ),
    )
    matrix = evaluate_classifier_matrix_from_measurement(
        (rule,),
        canaries,
        {rule.rule_id: proof},
        measurement,
    )
    assert matrix.admitted_rule_ids == (rule.rule_id,)
    assert matrix.compact_full_parity_proven

    blocked_measurement = replace(
        measurement,
        compact_full_parity=MeasurementParity(
            rule_id="us_measurement_compact_full_parity",
            full_row_count=1,
            compact_row_count=0,
            missing_row_ids=("row-1",),
        ),
    )
    blocked = evaluate_classifier_matrix_from_measurement(
        (rule,),
        canaries,
        {rule.rule_id: proof},
        blocked_measurement,
    )
    assert blocked.admitted_rule_ids == ()
    assert blocked.admissions[0].compact_full_parity_proven is False


def test_nearest_replay_bug_canary_false_accept_is_held_out() -> None:
    rule, canaries = _single_rule_and_canaries()
    bug = next(
        canary
        for canary in canaries
        if canary.kind is ClassifierCanaryKind.NEAREST_REPLAY_BUG
    )
    canaries = tuple(
        replace(bug, observed=CanaryDisposition.PASS)
        if canary.canary_id == bug.canary_id
        else canary
        for canary in canaries
    )
    result = evaluate_classifier_admission(
        replace(rule, held_out_result=HeldOutResult.CLOSED),
        canaries,
        _proof(rule.rule_id),
        compact_full_parity_proven=True,
    )
    assert result.status is ClassifierAdmissionStatus.HELD_OUT
    assert result.false_accept_count == 1
    assert "us_classifier_nearest_replay_bug_canary_not_rejected" in result.failure_rule_ids


def test_incomplete_projection_is_residual_even_when_canaries_pass() -> None:
    rule, canaries = _single_rule_and_canaries()
    result = evaluate_classifier_admission(
        replace(rule, held_out_result=HeldOutResult.CLOSED),
        canaries,
        _proof(rule.rule_id, projected="different"),
        compact_full_parity_proven=True,
    )
    assert result.status is ClassifierAdmissionStatus.RESIDUAL
    assert "us_classifier_projection_complete_residual_not_closed" in result.failure_rule_ids


def test_source_manifestation_truncation_requires_related_official_witness() -> None:
    evidence = _truncation_evidence(primary_manifestation_truncated=True)
    audit = audit_source_truncated_payload(evidence)
    assert audit.classification is SourceTruncationKind.SOURCE_MANIFESTATION_TRUNCATION
    assert audit.rule_id == "us_source_truncated_payload_source_manifestation"
    assert not audit.replay_authorized

    unrelated = _manifestation("unrelated", USSourceRole.SLIP_LAW_HTML)
    unresolved = audit_source_truncated_payload(
        replace(evidence, alternate=unrelated)
    )
    assert unresolved.classification is SourceTruncationKind.UNRESOLVED
    assert unresolved.rule_id == "us_source_truncated_payload_manifestation_relationship_unproved"


@pytest.mark.parametrize(
    ("kind", "expected", "rule_id"),
    (
        ("extractor", SourceTruncationKind.EXTRACTOR_TRUNCATION, "us_source_truncated_payload_extractor"),
        ("selector", SourceTruncationKind.SELECTOR_ERROR, "us_source_truncated_payload_selector"),
        ("compound", SourceTruncationKind.COMPOUND_OMISSION, "us_source_truncated_payload_compound"),
        ("other_event", SourceTruncationKind.OTHER_EVENT_ORACLE_CONTENT, "us_source_truncated_payload_other_event_oracle_content"),
    ),
)
def test_source_truncation_owners_are_distinct(
    kind: str,
    expected: SourceTruncationKind,
    rule_id: str,
) -> None:
    if kind == "extractor":
        evidence = _truncation_evidence(extractor_truncated=True)
    elif kind == "selector":
        evidence = _truncation_evidence(selector_error=True)
    elif kind == "compound":
        evidence = _truncation_evidence(compound_omission=True)
    elif kind == "other_event":
        evidence = _truncation_evidence(other_event_oracle_content=True)
    else:
        raise AssertionError(f"unknown test kind: {kind}")
    audit = audit_source_truncated_payload(evidence)
    assert audit.classification is expected
    assert audit.rule_id == rule_id
    assert audit.execution_authorized is False


def test_selector_error_outranks_truncation_and_unresolved_is_conservative() -> None:
    audit = audit_source_truncated_payload(
        _truncation_evidence(
            primary_manifestation_truncated=True,
            selector_error=True,
        )
    )
    assert audit.classification is SourceTruncationKind.SELECTOR_ERROR

    unresolved = audit_source_truncated_payload(
        _truncation_evidence(
            primary_manifestation_truncated=False,
            alternate_manifestation_complete=False,
        )
    )
    assert unresolved.classification is SourceTruncationKind.UNRESOLVED
    assert unresolved.rule_id == "us_source_truncated_payload_unresolved"


def test_source_truncation_identity_is_content_addressed_and_not_authority() -> None:
    evidence = _truncation_evidence()
    first = source_truncation_evidence_digest(evidence)
    second = source_truncation_evidence_digest(evidence)
    assert first == second
    assert first.startswith("sha256:")
    assert audit_source_truncated_payload(evidence).to_jsonable()["replay_authorized"] is False
