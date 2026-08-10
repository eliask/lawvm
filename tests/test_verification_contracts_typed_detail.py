from __future__ import annotations

from typing import Any, cast

import pytest

from lawvm.core.verification_contracts import (
    COVERAGE_ATTRIBUTION_DETAIL_RULE_ID,
    CURRENT_TEXT_VERIFICATION_DETAIL_RULE_ID,
    DIVERGENCE_RECORD_DETAIL_RULE_ID,
    VERIFY_ISSUE_DETAIL_RULE_ID,
    VERIFY_SUMMARY_DETAIL_RULE_ID,
    CoverageAttribution,
    CurrentTextVerificationMatrix,
    DivergenceRecord,
    VerifyIssue,
    VerifySummary,
    current_text_verification_matrix_from_mapping,
)


def _current_text_matrix(*, detail: object) -> CurrentTextVerificationMatrix:
    return CurrentTextVerificationMatrix(
        current_body_text_contains_target_phrase="yes",
        current_status_page_check="yes",
        source_explicitly_omits_or_repeals_same_text="yes",
        commencement_in_force="yes",
        same_territorial_extent="yes",
        no_later_reinsertion_revival_or_replacement_found="yes",
        target_phrase_in_operative_text_not_commentary="yes",
        detail=cast(Any, detail),
    )


@pytest.mark.parametrize(
    ("constructor", "rule_id"),
    (
        (
            lambda detail: _current_text_matrix(detail=detail),
            CURRENT_TEXT_VERIFICATION_DETAIL_RULE_ID,
        ),
        (
            lambda detail: VerifyIssue(code="bad", message="bad", detail=cast(Any, detail)),
            VERIFY_ISSUE_DETAIL_RULE_ID,
        ),
        (
            lambda detail: DivergenceRecord(
                address="section:1",
                kind="MISMATCH",
                detail=cast(Any, detail),
            ),
            DIVERGENCE_RECORD_DETAIL_RULE_ID,
        ),
        (
            lambda detail: CoverageAttribution(detail=cast(Any, detail)),
            COVERAGE_ATTRIBUTION_DETAIL_RULE_ID,
        ),
        (
            lambda detail: VerifySummary(
                jurisdiction="fi",
                base_id="2010/1",
                detail=cast(Any, detail),
            ),
            VERIFY_SUMMARY_DETAIL_RULE_ID,
        ),
    ),
)
def test_verification_contracts_reject_non_string_detail_keys(constructor, rule_id) -> None:
    with pytest.raises(TypeError, match=rf"{rule_id}"):
        constructor({1: "malformed detail"})


def test_current_text_verification_mapping_rejects_non_string_detail_keys() -> None:
    with pytest.raises(TypeError, match=rf"{CURRENT_TEXT_VERIFICATION_DETAIL_RULE_ID}"):
        current_text_verification_matrix_from_mapping(
            {
                "current_body_text_contains_target_phrase": "yes",
                "current_status_page_check": "yes",
                "source_explicitly_omits_or_repeals_same_text": "yes",
                "commencement_in_force": "yes",
                "same_territorial_extent": "yes",
                "no_later_reinsertion_revival_or_replacement_found": "yes",
                "target_phrase_in_operative_text_not_commentary": "yes",
                "detail": {1: "malformed detail"},
            }
        )
