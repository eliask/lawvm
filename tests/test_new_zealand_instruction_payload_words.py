"""NZ instruction words versus payload text in text-substitution lowering.

An amending instruction mixes its own words (verb, occurrence scope, insert
position, the separator between old and new text) with payload: the old text,
the new text and any quoted anchor. A payload word must never decide an
instruction relation. These tests drive the production path
(operation surface -> payload surface -> effect readiness -> instruction
workqueue -> effect candidates -> evidence rows) and read the result at the
effect-candidate consumer, where a blocked row is a strict-mode ``block``.
"""

from typing import Any, cast

import pytest

from lawvm.core.evidence_contracts import validate_corpus_operation_evidence_row
from lawvm.corpus_store import resolve_farchive_path
from lawvm.new_zealand.effect_candidates import (
    NZCanonicalEffectCandidateReport,
    build_archived_work_effect_candidate_surface,
    build_effect_candidate_surface,
)
from lawvm.new_zealand.effect_readiness import build_effect_readiness_surface
from lawvm.new_zealand.instruction_workqueue import NZInstructionWorkQueueRow, build_instruction_workqueue
from lawvm.new_zealand.operation_surface import build_operation_surface
from lawvm.new_zealand.payload_surface import build_payload_surface
from lawvm.new_zealand.source_tree import parse_nz_source_document

_NZ_ARCHIVE = resolve_farchive_path("nz_legislation.farchive", explicit_env="LAWVM_NZ_FARCHIVE_DB")[0]
_AMBIGUOUS_REPLACE_SPLIT_RULE = "nz_instruction_semantics_blocked_text_substitution_ambiguous_split"
_AMBIGUOUS_OMITTING_SPLIT_RULE = "nz_instruction_semantics_blocked_omitting_substituting_ambiguous_split"
_AMBIGUOUS_SCOPE_RULE = "nz_instruction_semantics_blocked_multiple_occurrence_text_substitution"
_FOLLOWING_CLAUSE_RULE = "nz_instruction_semantics_blocked_following_clause_in_substitution_text"


def _target_xml(section_text: str) -> bytes:
    return f"""\
<act>
  <body>
    <prov id="S21"><label>21</label><heading>Target</heading>
      <prov.body><para><text>{section_text}</text></para></prov.body>
      <notes>
        <history-note id="HN1">
          <amended-provision>Section 21</amended-provision>
          <amending-operation>amended</amending-operation>
          <amending-provision href="A3">section 3</amending-provision>
          <amending-leg>Example Amendment Act 2025</amending-leg>
          Section 21: amended by section 3 of the Example Amendment Act 2025 (2025 No 4).
        </history-note>
      </notes>
    </prov>
  </body>
</act>
""".encode()


def _amendment_xml(instruction_text: str) -> bytes:
    return f"""\
<act>
  <body>
    <prov id="A3"><label>3</label><heading>Amendment</heading>
      <prov.body><para><text>{instruction_text}</text></para></prov.body>
    </prov>
  </body>
</act>
""".encode()


def _compile(
    section_text: str, instruction_text: str
) -> tuple[NZInstructionWorkQueueRow, NZCanonicalEffectCandidateReport]:
    target_document = parse_nz_source_document(_target_xml(section_text))
    operation_surface = build_operation_surface(
        target_document,
        work_id="act_public_2020_1",
        archived_dependency_work_ids=frozenset({"act_public_2025_4"}),
    )
    payload_surface = build_payload_surface(
        operation_surface,
        dependency_documents={"act_public_2025_4": parse_nz_source_document(_amendment_xml(instruction_text))},
    )
    effect_readiness = build_effect_readiness_surface(operation_surface, payload_surface)
    workqueue = build_instruction_workqueue(operation_surface, payload_surface, effect_readiness, target_document)
    report = build_effect_candidate_surface(operation_surface, payload_surface, effect_readiness, workqueue)
    assert len(workqueue.rows) == 1
    assert len(report.rows) == 1
    return workqueue.rows[0], report


def _assert_strict_block(report: NZCanonicalEffectCandidateReport, rule_id: str, clause: str) -> None:
    row = report.rows[0]
    assert row.candidate_status == "blocked"
    assert row.operation is None
    assert row.instruction_subfamily_rule_id == rule_id
    evidence = report.operation_evidence_rows()[0].to_dict()
    detail = cast(dict[str, Any], evidence["detail"])
    assert evidence["blocking"] is True
    assert evidence["strict_disposition"] == "block"
    assert detail["instruction_subfamily_rule_id"] == rule_id
    assert detail["payload_match_texts"] == [clause]
    assert validate_corpus_operation_evidence_row(evidence) == ()


def _emitted_patch(report: NZCanonicalEffectCandidateReport) -> tuple[str, str | None, int]:
    row = report.rows[0]
    assert row.candidate_status == "candidate_emitted"
    assert row.operation is not None
    patch = row.operation.text_patch
    assert patch is not None
    return patch.selector.match_text, patch.replacement, patch.selector.occurrence


# --- old/new separator ------------------------------------------------------------


def test_replace_with_single_separator_still_lowers() -> None:
    _row, report = _compile(
        "The plan must be approved by the Secretary.",
        "In section 21, replace the Minister with the Secretary.",
    )
    assert _emitted_patch(report) == ("the Minister", "the Secretary", 1)


def test_replace_with_two_unquoted_separators_is_refused_not_split_at_the_first() -> None:
    # Two readings: "the Minister with the Secretary" -> "the Minister", or
    # "the Minister" -> "the Secretary with the Minister". The latest text
    # agrees with the second reading, so taking the first "with" emitted an op.
    clause = "In section 21, replace the Minister with the Secretary with the Minister."
    row, report = _compile("The plan must be approved by the Secretary with the Minister.", clause)

    assert row.instruction_subfamily_status == "blocked_text_substitution_ambiguous_split"
    assert row.instruction_subfamily_rule_id == _AMBIGUOUS_REPLACE_SPLIT_RULE
    assert row.explicit_target_citation == "section 21"
    assert row.target_citation_status == "matched"
    assert (row.old_text, row.new_text) == ("", "")
    _assert_strict_block(report, _AMBIGUOUS_REPLACE_SPLIT_RULE, clause)


def test_replace_with_separator_inside_double_quotes_is_not_counted() -> None:
    # The "with" inside the quoted old text is not a separator. The quotes stay
    # part of the old and new text: dropping them would emit a substitution the
    # quoted words do not authorize. The latest text has neither quoted span, so
    # the effect row does not emit.
    row, report = _compile(
        "The Minister must notify the board.",
        "In section 21, replace “consult with” with “notify”.",
    )
    assert row.instruction_subfamily_status == "candidate_direct_single_text_substitution"
    assert (row.old_text, row.new_text) == ("“consult with”", "“notify”")
    assert report.rows[0].candidate_status == "blocked"
    assert report.rows[0].operation is None
    assert report.rows[0].blocking_rule_id == "nz_text_replace_candidate_latest_oracle_witness_unavailable"


def test_single_quotes_do_not_hide_a_separator() -> None:
    clause = "In section 21, replace 'the Minister with the board' with 'the Secretary'."
    row, report = _compile("The plan must be approved by the Secretary.", clause)
    assert row.instruction_subfamily_status == "blocked_text_substitution_ambiguous_split"
    assert (row.old_text, row.new_text) == ("", "")
    _assert_strict_block(report, _AMBIGUOUS_REPLACE_SPLIT_RULE, clause)


@pytest.mark.parametrize(
    "clause",
    [
        "In section 21, replace the Minister with— the Secretary acting with the board.",
        "In section 21, replace the Minister with, the Secretary with the board.",
    ],
)
def test_punctuated_with_is_an_occurrence_and_never_the_split(clause: str) -> None:
    row, report = _compile("The Secretary acting with the board approves the plan.", clause)
    assert row.instruction_subfamily_status == "blocked_text_substitution_ambiguous_split"
    assert row.explicit_target_citation == "section 21"
    assert (row.old_text, row.new_text) == ("", "")
    _assert_strict_block(report, _AMBIGUOUS_REPLACE_SPLIT_RULE, clause)


def test_replace_with_unbalanced_quotes_is_refused() -> None:
    clause = "In section 21, replace “consult with the board with notify the board."
    row, report = _compile("The Minister must notify the board.", clause)
    assert row.instruction_subfamily_status == "blocked_text_substitution_ambiguous_split"
    _assert_strict_block(report, _AMBIGUOUS_REPLACE_SPLIT_RULE, clause)


def test_structural_with_colon_counts_as_a_separator_occurrence() -> None:
    # "with:" introduces replacement provision text. Before, the only bare
    # "with" inside that text was taken as the split, so the old text became
    # "subsection (1) with: (1) The board must act in accordance".
    clause = "In section 21, replace subsection (1) with: (1) The board must act in accordance with the plan."
    row, report = _compile("The board must act in accordance with the plan.", clause)

    assert row.instruction_subfamily_status == "blocked_text_substitution_ambiguous_split"
    _assert_strict_block(report, _AMBIGUOUS_REPLACE_SPLIT_RULE, clause)


def test_omitting_substituting_with_two_separators_is_refused() -> None:
    clause = (
        "Section 21 is amended by omitting by revoking and substituting a licence "
        "and substituting by cancelling a licence."
    )
    row, report = _compile("The board may act by cancelling a licence.", clause)

    assert row.instruction_subfamily_status == "blocked_omitting_substituting_ambiguous_split"
    assert row.instruction_subfamily_rule_id == _AMBIGUOUS_OMITTING_SPLIT_RULE
    assert row.explicit_target_citation == "section 21"
    _assert_strict_block(report, _AMBIGUOUS_OMITTING_SPLIT_RULE, clause)


# --- occurrence scope -------------------------------------------------------------


def test_omitting_each_place_tail_still_lowers_each_place() -> None:
    _row, report = _compile(
        "The Authority may ask the Authority to review.",
        "Section 21 is amended by omitting the Board in each place where it appears "
        "and substituting in each case the Authority.",
    )
    assert _emitted_patch(report) == ("the Board", "the Authority", 0)


def test_wherever_inside_omitted_text_does_not_widen_to_each_place() -> None:
    # Before: "wherever" anywhere in the old text made the substitution
    # each-place, and the latest-text witness accepted it (old absent, new once).
    clause = "Section 21 is amended by omitting wherever practicable and substituting if practicable."
    row, report = _compile("The board must, if practicable, consult the public.", clause)

    assert row.instruction_subfamily_status == "blocked_multiple_occurrence_text_substitution"
    assert row.text_substitution_scope == "inline_text_scope_ambiguous"
    assert row.old_text == "wherever practicable"
    _assert_strict_block(report, _AMBIGUOUS_SCOPE_RULE, clause)


def test_in_each_place_inside_omitted_text_does_not_truncate_it() -> None:
    # Before: the old text was cut at "in each place" ("the land") and the
    # substitution widened to every occurrence of "the land".
    clause = (
        "Section 21 is amended by omitting the land in each place shown on the plan "
        "and substituting the land shown on the plan."
    )
    row, report = _compile("The Crown owns the land shown on the plan.", clause)

    assert row.text_substitution_scope == "inline_text_scope_ambiguous"
    assert row.old_text == "the land in each place shown on the plan"
    _assert_strict_block(report, _AMBIGUOUS_SCOPE_RULE, clause)


def test_replace_with_each_place_inside_old_text_is_refused() -> None:
    clause = "In section 21, replace solicitor in each place with lawyer."
    row, report = _compile("The lawyer may consult another lawyer.", clause)

    assert row.text_substitution_scope == "inline_text_scope_ambiguous"
    _assert_strict_block(report, _AMBIGUOUS_SCOPE_RULE, clause)


@pytest.mark.parametrize(
    ("clause", "old_text", "new_text"),
    [
        (
            "In section 21, replace the Minister with the Secretary wherever it appears.",
            "the Minister",
            "the Secretary wherever it appears",
        ),
        (
            "In section 21, replace the Minister with the Secretary in both places.",
            "the Minister",
            "the Secretary in both places",
        ),
        (
            "In section 21, replace the Minister with the Secretary in the second place.",
            "the Minister",
            "the Secretary in the second place",
        ),
        (
            "In section 21, replace the Minister with the Secretary where it first appears.",
            "the Minister",
            "the Secretary where it first appears",
        ),
        (
            "In section 21, replace the Minister with the Secretary at the first occurrence.",
            "the Minister",
            "the Secretary at the first occurrence",
        ),
        (
            "In section 21, replace the Minister with the Secretary in every instance.",
            "the Minister",
            "the Secretary in every instance",
        ),
        (
            "Wherever it appears, in section 21, replace the Minister with the Secretary.",
            "the Minister",
            "the Secretary",
        ),
        (
            "In each case, in section 21, replace the Minister with the Secretary.",
            "the Minister",
            "the Secretary",
        ),
        (
            "Section 21 is amended by omitting the Minister in both places where it appears "
            "and substituting the Secretary.",
            "the Minister in both places where it appears",
            "the Secretary",
        ),
        (
            "Section 21 is amended by omitting the Minister where it first appears and substituting the Secretary.",
            "the Minister where it first appears",
            "the Secretary",
        ),
        (
            "In each case, section 21 is amended by omitting the Minister and substituting the Secretary.",
            "the Minister",
            "the Secretary",
        ),
        (
            "Section 21 is amended by omitting the Minister each time and substituting the Secretary.",
            "the Minister each time",
            "the Secretary",
        ),
        (
            "Section 21 is amended by omitting the first-occurring reference and substituting the later reference.",
            "the first-occurring reference",
            "the later reference",
        ),
        (
            "Section 21 is amended by omitting the Minister on every occasion and substituting the Secretary.",
            "the Minister on every occasion",
            "the Secretary",
        ),
        (
            "Section 21 is amended by omitting all places and substituting the Secretary.",
            "all places",
            "the Secretary",
        ),
    ],
)
def test_occurrence_scope_outside_the_two_read_positions_is_refused(
    clause: str, old_text: str, new_text: str
) -> None:
    # Only a trailing "in each place" on the new text, or a trailing
    # "in each place [where it appears]" on the old text, is an each-place
    # instruction. The same family elsewhere in the clause, including the
    # words before the old text, has no occurrence to apply it to.
    row, report = _compile("The Secretary decides the later reference.", clause)
    assert row.instruction_subfamily_status == "blocked_multiple_occurrence_text_substitution"
    assert row.text_substitution_scope == "inline_text_scope_ambiguous"
    assert (row.old_text, row.new_text) == (old_text, new_text)
    _assert_strict_block(report, _AMBIGUOUS_SCOPE_RULE, clause)


@pytest.mark.parametrize(
    "clause",
    [
        "In section 21, replace the Minister with the Secretary. In section 22, repeal subsection (2).",
        "In section 21, replace the Minister with the Secretary. 2 By omitting the board.",
        "In section 21, replace the Minister with the Secretary: (b) By omitting the old duty.",
    ],
)
def test_old_or_new_text_running_into_a_following_instruction_is_refused(clause: str) -> None:
    row, report = _compile("The Secretary decides.", clause)
    assert row.instruction_subfamily_status == "blocked_following_clause_in_substitution_text"
    assert row.instruction_subfamily_rule_id == _FOLLOWING_CLAUSE_RULE
    assert (row.old_text, row.new_text) == ("", "")
    _assert_strict_block(report, _FOLLOWING_CLAUSE_RULE, clause)


def test_a_following_sentence_that_is_not_an_instruction_still_lowers() -> None:
    new_text = "the Secretary. The board must consult"
    _row, report = _compile(
        f"The plan must be approved by {new_text}.",
        f"In section 21, replace the Minister with {new_text}.",
    )
    assert _emitted_patch(report) == ("the Minister", new_text, 1)


# --- typed <amend.in> instructions ------------------------------------------------


def _typed(text_body: str) -> str:
    return f'<citation jurisdiction="nz"><extref href="DLM1">Section 21</extref></citation> {text_body}'


def test_typed_wherever_inside_amend_in_payload_is_not_each_place() -> None:
    row, report = _compile(
        "The board must, if practicable, consult the public.",
        _typed(
            "is amended by omitting <amend.in>wherever practicable</amend.in> "
            "and substituting <amend.in>if practicable</amend.in>."
        ),
    )
    assert row.instruction_subfamily_status == "candidate_direct_typed_amend_in_text_substitution"
    assert row.text_substitution_scope == "inline_text_single_occurrence"
    assert _emitted_patch(report) == ("wherever practicable", "if practicable", 1)


def test_typed_in_each_place_inside_amend_in_payload_is_refused() -> None:
    # Education and Training Act 2020, s 120(5)(a) amendment: the phrase was
    # marked up inside the new text. Before, the flattened text made it an
    # each-place substitution whose new text still ended "in each place".
    clause = _typed(
        "replace <amend.in>Education Act 1989</amend.in> with "
        "<amend.in>Education and Training Act 2020 in each place</amend.in>."
    )
    row, report = _compile("Under the Education and Training Act 2020.", f"In {clause}")
    assert row.instruction_subfamily_status == "blocked_multiple_occurrence_text_substitution"
    assert row.text_substitution_scope == "inline_text_scope_ambiguous"
    assert report.rows[0].operation is None
    assert report.operation_evidence_rows()[0].to_dict()["strict_disposition"] == "block"


def test_typed_each_place_instruction_words_still_lower_each_place() -> None:
    _row, report = _compile(
        "The Authority may ask the Authority to review.",
        _typed(
            "is amended by omitting <amend.in>the Board</amend.in> in each place where it appears "
            "and substituting <amend.in>the Authority</amend.in>."
        ),
    )
    assert _emitted_patch(report) == ("the Board", "the Authority", 0)


def test_typed_insert_position_comes_from_instruction_words_not_the_anchor() -> None:
    # Before: the first "after" anywhere in the flattened text (here the
    # quoted anchor word) decided the position, inserting on the wrong side.
    row, report = _compile(
        "Notice must be given immediately after the hearing.",
        _typed("is amended by inserting <amend.in>immediately</amend.in> before <quote.in>after</quote.in>."),
    )
    assert row.instruction_subfamily_status == "candidate_direct_typed_amend_in_insert"
    assert _emitted_patch(report) == ("after", "immediately after", 1)


def test_typed_insert_naming_both_positions_is_refused() -> None:
    row, report = _compile(
        "Notice must be given after the hearing.",
        _typed(
            "is amended by inserting <amend.in>promptly</amend.in> after or before "
            "<quote.in>given</quote.in>."
        ),
    )
    assert row.instruction_subfamily_status == "blocked_typed_amend_in_insert_anchor_unparsed"
    assert report.rows[0].operation is None
    assert report.operation_evidence_rows()[0].to_dict()["strict_disposition"] == "block"


@pytest.mark.parametrize(
    "phrase",
    [
        "in the first place where it appears",
        "in both places",
        "where it first appears",
        "in the second place",
    ],
)
def test_typed_instruction_with_an_unreadable_occurrence_phrase_is_refused(phrase: str) -> None:
    # These phrases name an occurrence the typed instruction cannot store.
    # The row is refused rather than lowered as one occurrence.
    body = (
        "is amended by omitting <amend.in>the Minister</amend.in> "
        f"{phrase} and substituting <amend.in>the Secretary</amend.in>."
    )
    row, report = _compile("The Secretary decides.", f"In {_typed(body)}")
    assert row.instruction_subfamily_status == "blocked_multiple_occurrence_text_substitution"
    assert row.text_substitution_scope == "inline_text_scope_ambiguous"
    assert (row.old_text, row.new_text) == ("the Minister", "the Secretary")
    assert report.rows[0].operation is None
    evidence = report.operation_evidence_rows()[0].to_dict()
    assert evidence["strict_disposition"] == "block"
    assert evidence["detail"]["instruction_subfamily_rule_id"] == _AMBIGUOUS_SCOPE_RULE
    assert phrase in evidence["detail"]["payload_match_texts"][0]


def test_typed_occurrence_phrase_in_a_sibling_instruction_refuses_the_exact_substitution() -> None:
    # The phrase governs the other instruction of the same provision. Nothing
    # on the typed instruction records which sibling it governs, so the unread
    # wording refuses this exact substitution as well.
    target_xml = b"""\
<act>
  <body>
    <prov id="S21"><label>21</label><heading>Target</heading>
      <prov.body>
        <subprov id="S21-1"><label>1</label><para><text>The Authority reviews.</text></para></subprov>
        <subprov id="S21-2"><label>2</label><para><text>The Secretary decides.</text></para></subprov>
      </prov.body>
      <notes>
        <history-note id="HN1">
          <amended-provision>Section 21(1)</amended-provision>
          <amending-operation>amended</amending-operation>
          <amending-provision href="A3">section 3</amending-provision>
          <amending-leg>Example Amendment Act 2025</amending-leg>
          Section 21(1): amended by section 3 of the Example Amendment Act 2025 (2025 No 4).
        </history-note>
        <history-note id="HN2">
          <amended-provision>Section 21(2)</amended-provision>
          <amending-operation>amended</amending-operation>
          <amending-provision href="A3">section 3</amending-provision>
          <amending-leg>Example Amendment Act 2025</amending-leg>
          Section 21(2): amended by section 3 of the Example Amendment Act 2025 (2025 No 4).
        </history-note>
      </notes>
    </prov>
  </body>
</act>
"""
    amendment_xml = b"""\
<act>
  <body>
    <prov id="A3"><label>3</label><heading>Amendment</heading>
      <prov.body>
        <subprov><label>1</label><para><text>
          <citation jurisdiction="nz"><extref href="DLM1">Section 21(1)</extref></citation>
          is amended by omitting <amend.in>the Board</amend.in> in the first place where it appears
          and substituting <amend.in>the Authority</amend.in>.
        </text></para></subprov>
        <subprov><label>2</label><para><text>
          <citation jurisdiction="nz"><extref href="DLM2">Section 21(2)</extref></citation>
          is amended by omitting <amend.in>the Minister</amend.in>
          and substituting <amend.in>the Secretary</amend.in>.
        </text></para></subprov>
      </prov.body>
    </prov>
  </body>
</act>
"""
    target_document = parse_nz_source_document(target_xml)
    operation_surface = build_operation_surface(
        target_document,
        work_id="act_public_2020_1",
        archived_dependency_work_ids=frozenset({"act_public_2025_4"}),
    )
    payload_surface = build_payload_surface(
        operation_surface,
        dependency_documents={"act_public_2025_4": parse_nz_source_document(amendment_xml)},
    )
    effect_readiness = build_effect_readiness_surface(operation_surface, payload_surface)
    workqueue = build_instruction_workqueue(
        operation_surface, payload_surface, effect_readiness, target_document
    )
    report = build_effect_candidate_surface(operation_surface, payload_surface, effect_readiness, workqueue)
    by_target = {row.target_address: row for row in report.rows}

    exact = by_target["section:21/subsection:2"]
    assert exact.candidate_status == "blocked"
    assert exact.operation is None
    assert exact.instruction_subfamily_rule_id == _AMBIGUOUS_SCOPE_RULE
    assert (exact.old_text, exact.new_text) == ("the Minister", "the Secretary")
    evidence = report.operation_evidence_rows_for((exact,))[0].to_dict()
    assert evidence["strict_disposition"] == "block"

    scoped = by_target["section:21/subsection:1"]
    assert scoped.candidate_status == "blocked"
    assert scoped.operation is None
    assert scoped.instruction_subfamily_rule_id == _AMBIGUOUS_SCOPE_RULE


def test_typed_verb_word_inside_payload_does_not_pick_the_verb() -> None:
    # Drafting shape of the Income Tax amendments ("omit X and substitute Y"):
    # neither "omitting" nor "substituting" appears, so before this change the
    # "inserting" inside the new text made it an insert instruction.
    row, report = _compile(
        "The Minister may add subsections.",
        _typed(
            "omit <amend.in>adding the following subsections</amend.in> and substitute "
            "<amend.in>inserting the following subsections after subsection (8)</amend.in>."
        ),
    )
    assert row.instruction_subfamily_status == "blocked_typed_amend_in_not_substitution_verb"
    assert report.rows[0].operation is None
    assert report.operation_evidence_rows()[0].to_dict()["strict_disposition"] == "block"


# --- real enactment ---------------------------------------------------------------


@pytest.mark.skipif(not _NZ_ARCHIVE.exists(), reason="archived NZ farchive not present")
def test_education_amendment_2011_flattened_each_place_clause_is_refused_and_typed_sibling_lowers() -> None:
    # Education Amendment Act 2011 (act_public_2011_66), amending the Education
    # Act 1989 (act_public_1989_80). Its provision reads, flattened:
    #   "2 Section 4D(1), (2), and (4) are amended by omitting in each place where
    #    it appears foreign and substituting in each case international .
    #    3 Section 4D(3) is amended by omitting a foreign and substituting an
    #    international ."
    # Clause 2's typed citation names three subsections, so section 4D(1) falls
    # back to the prose reading, where "in each place where it appears" sits in
    # front of the omitted word. Before, that phrase made the substitution
    # each-place and stayed in the old text ("in each place where it appears
    # foreign"). Clause 3 is typed and exact, and still lowers.
    report = build_archived_work_effect_candidate_surface(_NZ_ARCHIVE, "act_public_1989_80")
    by_target = {row.target_address: row for row in report.rows if row.amending_work_id == "act_public_2011_66"}

    refused = by_target["section:4D/subsection:1"]
    assert refused.candidate_status == "blocked"
    assert refused.operation is None
    assert refused.instruction_subfamily_rule_id == _AMBIGUOUS_SCOPE_RULE
    assert refused.text_substitution_scope == "inline_text_scope_ambiguous"
    evidence = report.operation_evidence_rows_for((refused,))[0].to_dict()
    assert evidence["strict_disposition"] == "block"

    lowered = by_target["section:4D/subsection:3"]
    assert lowered.candidate_status == "candidate_emitted"
    assert lowered.operation is not None and lowered.operation.text_patch is not None
    patch = lowered.operation.text_patch
    assert (patch.selector.match_text, patch.replacement, patch.selector.occurrence) == (
        "a foreign",
        "an international",
        1,
    )
