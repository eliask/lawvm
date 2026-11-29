"""Exact-source pins for NZ substitution admission and refusal.

Each test drives ``build_archived_work_effect_candidate_surface`` for one
archived act and reads the effect-candidate row. The result is about that
source revision and that row. It is not a claim that every NZ substitution
is compiled.
"""

import pytest

from lawvm.core.ir import TextOccurrenceSelection
from lawvm.corpus_store import resolve_farchive_path
from lawvm.new_zealand.effect_candidates import (
    NZCanonicalEffectCandidateReport,
    NZCanonicalEffectCandidateRow,
    build_archived_work_effect_candidate_surface,
)

_NZ_ARCHIVE = resolve_farchive_path("nz_legislation.farchive", explicit_env="LAWVM_NZ_FARCHIVE_DB")[0]
_SCOPE_RULE = "nz_instruction_semantics_blocked_multiple_occurrence_text_substitution"
_NOT_SUBSTITUTION_RULE = "nz_instruction_subfamily_not_text_substitution_shape"
_CITATION_MISMATCH_RULE = "nz_instruction_semantics_blocked_target_citation_mismatch"

pytestmark = pytest.mark.skipif(not _NZ_ARCHIVE.exists(), reason="archived NZ farchive not present")


def _report(work_id: str) -> NZCanonicalEffectCandidateReport:
    return build_archived_work_effect_candidate_surface(_NZ_ARCHIVE, work_id)


def _row(report: NZCanonicalEffectCandidateReport, operation_row_id: str) -> NZCanonicalEffectCandidateRow:
    matches = [row for row in report.rows if row.operation_row_id == operation_row_id]
    assert len(matches) == 1
    return matches[0]


def _assert_blocked(
    report: NZCanonicalEffectCandidateReport,
    row: NZCanonicalEffectCandidateRow,
    rule_id: str,
    clause_fragment: str,
) -> None:
    assert row.candidate_status == "blocked"
    assert row.operation is None
    assert row.instruction_subfamily_rule_id == rule_id
    evidence = report.operation_evidence_rows_for((row,))[0].to_dict()
    assert evidence["blocking"] is True
    assert evidence["strict_disposition"] == "block"
    detail = evidence["detail"]
    assert detail["instruction_subfamily_rule_id"] == rule_id
    assert clause_fragment in " ".join(detail["payload_match_texts"])


def _assert_patch(
    row: NZCanonicalEffectCandidateRow, match_text: str, replacement: str, occurrence: int
) -> None:
    assert row.candidate_status == "candidate_emitted"
    assert row.operation is not None and row.operation.text_patch is not None
    patch = row.operation.text_patch
    assert (patch.selector.match_text, patch.replacement, patch.selector.occurrence) == (
        match_text,
        replacement,
        occurrence,
    )


def test_protection_of_personal_property_rights_second_place_is_not_one_occurrence() -> None:
    # Protection of Personal and Property Rights Act 1988, s 25(5), amended by
    # the Protection of Personal and Property Rights Amendment Act 2007.
    # The amendment specifies the second occurrence of "where". The current
    # instruction schema cannot preserve that choice.
    report = _report("act_public_1988_2")
    row = _row(report, "nz-opw-62")
    assert row.target_address == "section:25/subsection:5"
    assert row.amending_work_id == "act_public_2007_38"
    assert row.text_substitution_scope == "inline_text_scope_ambiguous"
    assert row.old_text == "where in the second place where it appears"
    assert row.new_text == "were"
    _assert_blocked(
        report,
        row,
        _SCOPE_RULE,
        "omitting where in the second place where it appears and substituting were",
    )


def test_arms_act_both_places_is_recognized_before_archive_witness_gate() -> None:
    # Arms Act 1983, s 34(2). The 1992 amendment says "in both places where
    # they occur" and "in each case". Two later amendments of the same
    # subsection are typed and still lower.
    report = _report("act_public_1983_44")
    row = _row(report, "nz-opw-259")
    assert row.target_address == "section:34/subsection:2"
    assert row.amending_work_id == "act_public_1992_95"
    assert row.text_substitution_scope == "inline_text_both_places"
    assert row.old_text == "pistol or restricted weapon"
    assert row.new_text == "pistol, military style semi-automatic firearm, or restricted weapon"
    assert row.candidate_status == "blocked"
    assert row.operation is None
    assert row.blocking_rule_id == "nz_text_replace_candidate_latest_oracle_witness_unavailable"
    assert "in both places where they occur" in " ".join(row.payload_match_texts)
    assert "in each case" in " ".join(row.payload_match_texts)

    _assert_patch(
        _row(report, "nz-opw-257"),
        "shall notify an Arms Office",
        "must notify a member of the Police",
        1,
    )
    _assert_patch(
        _row(report, "nz-opw-258"),
        "military style semi-automatic firearm",
        "prohibited firearm, prohibited magazine",
        0,
    )


def test_companies_act_first_place_lowers_with_the_explicit_selector() -> None:
    # Companies Act 1993, s 140(2), amended by the Companies Act 1993
    # Amendment Act 2001: "omitting the word or in the first place where it
    # appears".
    report = _report("act_public_1993_105")
    row = _row(report, "nz-opw-279")
    assert row.target_address == "section:140/subsection:2"
    assert row.amending_work_id == "act_public_2001_18"
    assert row.text_substitution_scope == "inline_text_first_place"
    _assert_patch(row, "or", "and, if the company has more than 1 director,", 1)
    assert row.operation is not None and row.operation.text_patch is not None
    assert row.operation.text_patch.selector.selection is TextOccurrenceSelection.FIRST
    assert "in the first place where it appears" in " ".join(row.payload_match_texts)


def test_social_security_with_dash_replacement_does_not_lower_and_a_plain_replace_does() -> None:
    # Social Security Act 1964 amended by the Social Security (Youth Support
    # and Work Focus) Amendment Act 2012. "replace ... with—" introduces the
    # following provision text; those rows do not lower. A separate instruction
    # in the same act, "replace plan with prepare", still does.
    report = _report("act_public_1964_136")
    dash_rows = [
        row
        for row in report.rows
        if row.amending_work_id == "act_public_2012_50" and "with—" in " ".join(row.payload_match_texts)
    ]
    assert {row.operation_row_id for row in dash_rows} == {
        "nz-opw-399",
        "nz-opw-435",
        "nz-opw-451",
        "nz-opw-457",
    }
    for row in dash_rows:
        _assert_blocked(
            report,
            row,
            _NOT_SUBSTITUTION_RULE,
            "replace paragraph (a) of the definition of part-time work-tested beneficiary with—",
        )

    plain = _row(report, "nz-opw-213")
    assert plain.amending_work_id == "act_public_2012_50"
    assert plain.target_address == "section:1B/subsection:c"
    _assert_patch(plain, "plan", "prepare", 1)


def test_youth_support_amendment_act_itself_has_no_emitted_effect() -> None:
    # The 2012 amendment act's own history is its repeal, and that row has no
    # substitution payload. The "with—" instructions are on the 1964 act.
    report = _report("act_public_2012_50")
    assert len(report.rows) == 1
    row = report.rows[0]
    assert row.operation_row_id == "nz-opw-1"
    assert row.candidate_status == "blocked"
    assert row.operation is None
    assert row.amending_work_id == "act_public_2018_32"
    assert row.instruction_subfamily_rule_id == _NOT_SUBSTITUTION_RULE


def test_animal_welfare_section_24_in_each_case_does_not_lower() -> None:
    # Animal Welfare Act 1999, s 24(1) and s 24(2), amended by the Animal
    # Welfare Amendment Act 2015: "In section 24, replace section 21(1)(b)
    # with section 21(b) in each case." The history notes name the subsections,
    # so the citation does not match, and "in each case" is not read as
    # each-place. No section 24 row emits.
    report = _report("act_public_1999_142")
    section_24 = [row for row in report.rows if row.target_address == "section:24" or row.target_address.startswith("section:24/")]
    assert section_24
    assert all(row.candidate_status == "blocked" and row.operation is None for row in section_24)
    for operation_row_id in ("nz-opw-62", "nz-opw-63"):
        row = _row(report, operation_row_id)
        assert row.amending_work_id == "act_public_2015_49"
        assert row.text_substitution_scope == "inline_text_scope_ambiguous"
        assert "in each case" in row.new_text
        _assert_blocked(report, row, _CITATION_MISMATCH_RULE, "in each case")
