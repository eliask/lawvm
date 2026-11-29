import argparse
import hashlib
import json
from typing import Any, cast

import pytest

from lawvm.core.evidence_contracts import validate_corpus_operation_evidence_row
from lawvm.core.target_resolution import TargetResolutionCoverage
from lawvm.new_zealand.effect_readiness import (
    NZInstructionSemanticCandidateFamily,
    NZInstructionSemanticCandidateStatus,
    build_effect_readiness_surface,
)
from lawvm.new_zealand import instruction_workqueue
from lawvm.new_zealand.instruction_workqueue import (
    NZInstructionWorkQueueReport,
    NZInstructionWorkQueueRow,
    NZLatestOracleTargetResolutionStatus,
    NZWorkQueueStatus,
    _latest_oracle_target_resolution_evidence,
    build_instruction_workqueue,
    write_evidence_jsonl,
)
from lawvm.new_zealand.operation_surface import build_operation_surface
from lawvm.new_zealand.payload_surface import (
    NZPayloadInstructionSafety,
    NZPayloadInstructionShape,
    build_payload_surface,
)
from lawvm.new_zealand.source_artifact import (
    NZSourceArtifactV0,
    NZ_SOURCE_DOCUMENT_SCHEMA_V1,
    NZ_SOURCE_PARSER_SCHEMA_V1,
)
from lawvm.new_zealand.source_tree import parse_nz_source_document
from lawvm.substrate.canonical_json import canonical_json_bytes
from lawvm.tools.cli import _build_parser
from lawvm.tools.report_query import load_report_query_records

def test_build_instruction_workqueue_lists_candidate_direct_rows_without_replay_claim() -> None:
    target_xml = b"""\
<act>
  <body>
    <prov id="S1"><label>1</label><heading>Target</heading>
      <notes>
        <history-note id="HN1">
          <amended-provision>Section 1</amended-provision>
          <amending-operation>amended</amending-operation>
          <amending-provision href="A3">section 3</amending-provision>
          <amending-leg>Example Amendment Act 2025</amending-leg>
          Section 1: amended by section 3 of the Example Amendment Act 2025 (2025 No 4).
        </history-note>
      </notes>
    </prov>
  </body>
</act>
"""
    amendment_xml = b"""\
<act>
  <body>
    <prov id="A3"><label>3</label><heading>Amend</heading>
      <prov.body><para><text>Section 1 is amended by replacing Old with New.</text></para></prov.body>
    </prov>
  </body>
</act>
"""
    operation_surface = build_operation_surface(
        parse_nz_source_document(target_xml),
        work_id="act_public_2020_1",
        archived_dependency_work_ids=frozenset({"act_public_2025_4"}),
    )
    payload_surface = build_payload_surface(
        operation_surface,
        dependency_documents={"act_public_2025_4": parse_nz_source_document(amendment_xml)},
    )
    effect_readiness = build_effect_readiness_surface(operation_surface, payload_surface)

    report = build_instruction_workqueue(operation_surface, payload_surface, effect_readiness)

    assert report.summary()["candidate_instruction_rows"] == 1
    assert report.summary()["blocked_instruction_rows"] == 0
    assert report.summary()["payload_instruction_shape_counts"] == {
        "direct_amended_by_instruction": 1,
    }
    assert report.summary()["replay_claims"] is False
    assert report.to_jsonable(row_limit=10, queue_status="candidate")["canonical_effect_claims"] is False
    assert len(report.to_jsonable(row_limit=10, instruction_family="amend_instruction")["rows"]) == 1
    assert len(report.to_jsonable(row_limit=10, instruction_shape="direct_insert_instruction")["rows"]) == 0
    filtered_payload = report.to_jsonable(row_limit=10, instruction_family="amend_instruction")
    assert filtered_payload["summary"]["rows"] == 1
    assert filtered_payload["filters"] == {"instruction_family": "amend_instruction"}
    assert filtered_payload["filtered_summary"]["rows"] == 1
    assert filtered_payload["filtered_summary"]["instruction_semantic_candidate_family_counts"] == {
        "amend_instruction": 1,
    }
    empty_payload = report.to_jsonable(summary_only=True, instruction_shape="direct_insert_instruction")
    assert empty_payload["filters"] == {"instruction_shape": "direct_insert_instruction"}
    assert empty_payload["filtered_summary"]["rows"] == 0
    assert "rows" not in empty_payload
    row = report.rows[0]
    assert row.queue_status == "candidate"
    assert row.operation_family == "amended"
    assert row.target_address == "section:1"
    assert row.effect_readiness_status == "blocked_text_or_structural_amendment_semantics_not_extracted"
    assert row.blocking_rule_id == "nz_effect_readiness_amendment_semantics_not_extracted"
    assert row.amending_work_id == "act_public_2025_4"
    assert row.amending_provision_hrefs == ("A3",)
    assert row.instruction_semantic_candidate_family == "amend_instruction"
    assert row.instruction_semantic_rule_id == "nz_instruction_semantics_candidate_direct_instruction"
    assert row.payload_instruction_shape == "direct_amended_by_instruction"
    assert row.payload_match_headings == ("Amend",)
    assert row.payload_text_snippets == ("Section 1 is amended by replacing Old with New.",)
    evidence_row = report.operation_evidence_rows()[0].to_dict()
    evidence_row = evidence_row
    evidence_detail = cast(dict[str, Any], evidence_row["detail"])
    assert evidence_row["evidence_status"] == "unsupported"
    assert evidence_row["blocking"] is True
    assert evidence_detail["queue_status"] == "candidate"
    assert evidence_detail["replay_claims"] is False
    assert validate_corpus_operation_evidence_row(evidence_row) == ()


def test_build_instruction_workqueue_keeps_repeal_as_not_required() -> None:
    target_xml = b"""\
<act>
  <body>
    <prov id="S1"><label>1</label><heading>Target</heading>
      <notes>
        <history-note id="HN1">
          <amended-provision>Section 1</amended-provision>
          <amending-operation>repealed</amending-operation>
          <amending-provision href="A3">section 3</amending-provision>
          <amending-leg>Example Amendment Act 2025</amending-leg>
          Section 1: repealed by section 3 of the Example Amendment Act 2025 (2025 No 4).
        </history-note>
      </notes>
    </prov>
  </body>
</act>
"""
    amendment_xml = b"""\
<act>
  <body><prov id="A3"><label>3</label><heading>Repeal</heading></prov></body>
</act>
"""
    operation_surface = build_operation_surface(
        parse_nz_source_document(target_xml),
        work_id="act_public_2020_1",
        archived_dependency_work_ids=frozenset({"act_public_2025_4"}),
    )
    payload_surface = build_payload_surface(
        operation_surface,
        dependency_documents={"act_public_2025_4": parse_nz_source_document(amendment_xml)},
    )

    report = build_instruction_workqueue(operation_surface, payload_surface)

    assert report.summary()["not_required_rows"] == 1
    assert report.rows[0].queue_status == "not_required"
    assert report.rows[0].instruction_semantic_candidate_family == "repeal_without_enacted_payload"
    evidence_row = report.operation_evidence_rows()[0].to_dict()
    evidence_row = evidence_row
    evidence_detail = cast(dict[str, Any], evidence_row["detail"])
    assert evidence_row["evidence_status"] == "skipped"
    assert evidence_row["blocking"] is False
    assert evidence_detail["reason"] == "repeal candidate is owned by effect-candidates surface"
    assert validate_corpus_operation_evidence_row(evidence_row) == ()


def test_build_instruction_workqueue_splits_retrospective_notes_into_review_bucket() -> None:
    target_xml = b"""\
<act>
  <body>
    <prov id="S1"><label>1</label><heading>Target</heading>
      <notes>
        <history-note id="HN1">
          <amended-provision>Section 1</amended-provision>
          <amending-operation>inserted</amending-operation>
          <amending-provision href="A3">section 3</amending-provision>
          <amending-leg>Example Amendment Act 2025</amending-leg>
          Section 1: inserted by section 3 of the Example Amendment Act 2025 (2025 No 4).
        </history-note>
      </notes>
    </prov>
  </body>
</act>
"""
    amendment_xml = b"""\
<act>
  <body>
    <prov id="A3"><label>3</label><heading>Insertion summary</heading>
      <prov.body><para><text>This section inserted section 1 of the principal Act.</text></para></prov.body>
    </prov>
  </body>
</act>
"""
    operation_surface = build_operation_surface(
        parse_nz_source_document(target_xml),
        work_id="act_public_2020_1",
        archived_dependency_work_ids=frozenset({"act_public_2025_4"}),
    )
    payload_surface = build_payload_surface(
        operation_surface,
        dependency_documents={"act_public_2025_4": parse_nz_source_document(amendment_xml)},
    )

    report = build_instruction_workqueue(operation_surface, payload_surface)

    assert report.summary()["candidate_instruction_rows"] == 0
    assert report.summary()["review_instruction_rows"] == 1
    assert report.rows[0].queue_status == "review"
    assert report.rows[0].instruction_semantic_candidate_status == "review_retrospective_incorporated_note"
    assert report.rows[0].instruction_semantic_rule_id == "nz_instruction_semantics_review_retrospective_incorporated_note"
    assert report.rows[0].payload_instruction_safety == "review_retrospective_incorporated_note"
    assert report.rows[0].payload_structural_subfamily_status == "review_retrospective_incorporated_payload"
    assert report.rows[0].payload_structural_subfamily == "retrospective_incorporated_note"
    assert (
        report.rows[0].payload_structural_subfamily_rule_id
        == "nz_instruction_structural_subfamily_retrospective_incorporated_note_review"
    )


def test_build_instruction_workqueue_classifies_structural_insert_payload_without_lowering() -> None:
    target_xml = b"""\
<act>
  <body>
    <prov id="S2"><label>2</label><heading>Interpretation</heading>
      <notes>
        <history-note id="HN1">
          <amended-provision>Section 2(1)</amended-provision>
          <amending-operation>inserted</amending-operation>
          <amending-provision href="A44">section 44</amending-provision>
          <amending-leg>Example Amendment Act 2025</amending-leg>
          Section 2(1) term: inserted by section 44 of the Example Amendment Act 2025 (2025 No 4).
        </history-note>
      </notes>
    </prov>
  </body>
</act>
"""
    amendment_xml = b"""\
<act>
  <body>
    <prov id="A44"><label>44</label><heading>Section 2 amended</heading>
      <prov.body><para><text>In section 2(1), insert in its appropriate alphabetical order: term means a thing.</text></para></prov.body>
    </prov>
  </body>
</act>
"""
    operation_surface = build_operation_surface(
        parse_nz_source_document(target_xml),
        work_id="act_public_2020_1",
        archived_dependency_work_ids=frozenset({"act_public_2025_4"}),
    )
    payload_surface = build_payload_surface(
        operation_surface,
        dependency_documents={"act_public_2025_4": parse_nz_source_document(amendment_xml)},
    )

    report = build_instruction_workqueue(operation_surface, payload_surface)
    row = report.rows[0]
    evidence_row = report.operation_evidence_rows()[0].to_dict()
    evidence_row = evidence_row
    evidence_detail = cast(dict[str, Any], evidence_row["detail"])

    assert row.queue_status == "candidate"
    assert row.instruction_subfamily_status == "not_text_substitution_shape"
    assert row.instruction_subfamily_rule_id == "nz_instruction_subfamily_not_text_substitution_shape"
    assert row.payload_structural_subfamily_status == "blocked_definition_alphabetical_insert_payload_not_lowered"
    assert row.payload_structural_subfamily == "definition_alphabetical_insert_payload"
    assert (
        row.payload_structural_subfamily_rule_id
        == "nz_instruction_structural_subfamily_definition_alphabetical_insert_payload_blocked"
    )
    assert report.summary()["payload_structural_subfamily_status_counts"] == {
        "blocked_definition_alphabetical_insert_payload_not_lowered": 1,
    }
    assert (
        report.to_jsonable(
            row_limit=10,
            payload_structural_subfamily_status="blocked_definition_alphabetical_insert_payload_not_lowered",
        )["rows"][0]["row_id"]
        == row.row_id
    )
    assert (
        report.filtered_rows(payload_structural_subfamily="definition_alphabetical_insert_payload")[0].row_id
        == row.row_id
    )
    assert evidence_row["evidence_status"] == "unsupported"
    assert evidence_row["blocking"] is True
    assert (
        evidence_detail["payload_structural_subfamily_rule_id"]
        == "nz_instruction_structural_subfamily_definition_alphabetical_insert_payload_blocked"
    )


def test_build_instruction_workqueue_classifies_direct_amended_insert_payload_by_operation_family() -> None:
    target_xml = b"""\
<act>
  <body>
    <prov id="S2"><label>2</label><heading>Interpretation</heading>
      <subprov id="S2-1"><label>1</label><para><text>Definitions.</text></para></subprov>
      <notes>
        <history-note id="HN1">
          <amended-provision>Section 2(1)</amended-provision>
          <amending-operation>inserted</amending-operation>
          <amending-provision href="A44">section 44</amending-provision>
          <amending-leg>Example Amendment Act 2025</amending-leg>
          Section 2(1): inserted by section 44 of the Example Amendment Act 2025 (2025 No 4).
        </history-note>
      </notes>
    </prov>
  </body>
</act>
"""
    amendment_xml = b"""\
<act>
  <body>
    <prov id="A44"><label>44</label><heading>Section 2 amended</heading>
      <prov.body><para><text>Section is amended by inserting in the definition of 2(1) infringement notice, after paragraph (ba), the following paragraph: (bb) section 99; or.</text></para></prov.body>
    </prov>
  </body>
</act>
"""
    operation_surface = build_operation_surface(
        parse_nz_source_document(target_xml),
        work_id="act_public_2020_1",
        archived_dependency_work_ids=frozenset({"act_public_2025_4"}),
    )
    payload_surface = build_payload_surface(
        operation_surface,
        dependency_documents={"act_public_2025_4": parse_nz_source_document(amendment_xml)},
    )

    report = build_instruction_workqueue(operation_surface, payload_surface)
    row = report.rows[0]

    assert row.operation_family == "inserted"
    assert row.payload_instruction_shape == "direct_amended_by_instruction"
    assert row.instruction_subfamily_status == "not_text_substitution_shape"
    assert row.instruction_subfamily_rule_id == "nz_instruction_subfamily_not_text_substitution_shape"
    assert row.payload_structural_subfamily_status == "blocked_paragraph_after_insert_payload_not_lowered"
    assert row.payload_structural_subfamily == "paragraph_after_insert_payload"
    assert (
        row.payload_structural_subfamily_rule_id
        == "nz_instruction_structural_subfamily_paragraph_after_insert_payload_blocked"
    )


def test_build_instruction_workqueue_classifies_cross_heading_insert_payload() -> None:
    target_xml = b"""\
<act>
  <body>
    <part id="P2"><label>2</label><heading>Existing heading</heading>
      <notes>
        <history-note id="HN1">
          <amended-provision>Heading</amended-provision>
          <amending-operation>inserted</amending-operation>
          <amending-provision href="A3">section 3</amending-provision>
          <amending-leg>Example Amendment Act 2025</amending-leg>
          Heading: inserted by section 3 of the Example Amendment Act 2025 (2025 No 4).
        </history-note>
      </notes>
    </part>
  </body>
</act>
"""
    amendment_xml = b"""\
<act>
  <body>
    <prov id="A3"><label>3</label><heading>Cross-heading inserted</heading>
      <prov.body><para><text>After, insert: section 29 Use of language.</text></para></prov.body>
    </prov>
  </body>
</act>
"""
    operation_surface = build_operation_surface(
        parse_nz_source_document(target_xml),
        work_id="act_public_2020_1",
        archived_dependency_work_ids=frozenset({"act_public_2025_4"}),
    )
    payload_surface = build_payload_surface(
        operation_surface,
        dependency_documents={"act_public_2025_4": parse_nz_source_document(amendment_xml)},
    )

    report = build_instruction_workqueue(operation_surface, payload_surface)
    row = report.rows[0]

    assert row.target_address == "part:2/heading"
    assert row.payload_structural_subfamily_status == "blocked_cross_heading_insert_payload_not_lowered"
    assert row.payload_structural_subfamily == "cross_heading_insert_payload"
    assert (
        row.payload_structural_subfamily_rule_id
        == "nz_instruction_structural_subfamily_cross_heading_insert_payload_blocked"
    )


def test_build_instruction_workqueue_classifies_section_after_insert_payload_with_blank_anchor() -> None:
    target_xml = b"""\
<act>
  <body>
    <prov id="S21B"><label>21B</label><heading>New section</heading>
      <notes>
        <history-note id="HN1">
          <amended-provision>Section 21B</amended-provision>
          <amending-operation>inserted</amending-operation>
          <amending-provision href="A3">section 3</amending-provision>
          <amending-leg>Example Amendment Act 2025</amending-leg>
          Section 21B: inserted by section 3 of the Example Amendment Act 2025 (2025 No 4).
        </history-note>
      </notes>
    </prov>
  </body>
</act>
"""
    amendment_xml = b"""\
<act>
  <body>
    <prov id="A3"><label>3</label><heading>New section 21B inserted</heading>
      <prov.body><para><text>After, insert: section 21A 21B Requirements for notices.</text></para></prov.body>
    </prov>
  </body>
</act>
"""
    operation_surface = build_operation_surface(
        parse_nz_source_document(target_xml),
        work_id="act_public_2020_1",
        archived_dependency_work_ids=frozenset({"act_public_2025_4"}),
    )
    payload_surface = build_payload_surface(
        operation_surface,
        dependency_documents={"act_public_2025_4": parse_nz_source_document(amendment_xml)},
    )

    report = build_instruction_workqueue(operation_surface, payload_surface)
    row = report.rows[0]

    assert row.target_address == "section:21B"
    assert row.payload_structural_subfamily_status == "blocked_section_after_insert_payload_not_lowered"
    assert row.payload_structural_subfamily == "section_after_insert_payload"
    assert (
        row.payload_structural_subfamily_rule_id
        == "nz_instruction_structural_subfamily_section_after_insert_payload_blocked"
    )


def test_build_instruction_workqueue_classifies_reversed_section_after_insert_payload() -> None:
    target_xml = b"""\
<act>
  <body>
    <prov id="S209A"><label>209A</label><heading>New section</heading>
      <notes>
        <history-note id="HN1">
          <amended-provision>Section 209A</amended-provision>
          <amending-operation>inserted</amending-operation>
          <amending-provision href="A3">section 3</amending-provision>
          <amending-leg>Example Amendment Act 2025</amending-leg>
          Section 209A: inserted by section 3 of the Example Amendment Act 2025 (2025 No 4).
        </history-note>
      </notes>
    </prov>
  </body>
</act>
"""
    amendment_xml = b"""\
<act>
  <body>
    <prov id="A3"><label>3</label><heading>New section 209A inserted</heading>
      <prov.body><para><text>The following section is inserted after: section 209 209A Chief executive may approve forms.</text></para></prov.body>
    </prov>
  </body>
</act>
"""
    operation_surface = build_operation_surface(
        parse_nz_source_document(target_xml),
        work_id="act_public_2020_1",
        archived_dependency_work_ids=frozenset({"act_public_2025_4"}),
    )
    payload_surface = build_payload_surface(
        operation_surface,
        dependency_documents={"act_public_2025_4": parse_nz_source_document(amendment_xml)},
    )

    report = build_instruction_workqueue(operation_surface, payload_surface)
    row = report.rows[0]

    assert row.target_address == "section:209A"
    assert row.payload_structural_subfamily_status == "blocked_section_after_insert_payload_not_lowered"
    assert row.payload_structural_subfamily == "section_after_insert_payload"
    assert (
        row.payload_structural_subfamily_rule_id
        == "nz_instruction_structural_subfamily_section_after_insert_payload_blocked"
    )


def test_build_instruction_workqueue_classifies_historical_inserted_note_payload() -> None:
    target_xml = b"""\
<act>
  <body>
    <prov id="S21"><label>21</label><heading>Target</heading>
      <subprov id="S21-3A"><label>3A</label><para><text>Inserted text.</text></para></subprov>
      <notes>
        <history-note id="HN1">
          <amended-provision>Section 21(3A)</amended-provision>
          <amending-operation>inserted</amending-operation>
          <amending-provision href="A3">section 3</amending-provision>
          <amending-leg>Example Amendment Act 2025</amending-leg>
          Section 21(3A): inserted by section 3 of the Example Amendment Act 2025 (2025 No 4).
        </history-note>
      </notes>
    </prov>
  </body>
</act>
"""
    amendment_xml = b"""\
<act>
  <body>
    <prov id="A3"><label>3</label><heading>Historical note</heading>
      <prov.body><para><text>This subsection inserted s . of the principal Act 21(3A) to (3D)</text></para></prov.body>
    </prov>
  </body>
</act>
"""
    operation_surface = build_operation_surface(
        parse_nz_source_document(target_xml),
        work_id="act_public_2020_1",
        archived_dependency_work_ids=frozenset({"act_public_2025_4"}),
    )
    payload_surface = build_payload_surface(
        operation_surface,
        dependency_documents={"act_public_2025_4": parse_nz_source_document(amendment_xml)},
    )

    report = build_instruction_workqueue(operation_surface, payload_surface)
    row = report.rows[0]

    assert row.target_address == "section:21/subsection:3A"
    assert row.payload_structural_subfamily_status == "blocked_historical_inserted_note_payload_not_lowered"
    assert row.payload_structural_subfamily == "historical_inserted_note_payload"
    assert (
        row.payload_structural_subfamily_rule_id
        == "nz_instruction_structural_subfamily_historical_inserted_note_payload_blocked"
    )


def test_build_instruction_workqueue_classifies_mixed_text_and_structural_insert_payload() -> None:
    target_xml = b"""\
<act>
  <body>
    <prov id="S21"><label>21</label><heading>Target</heading>
      <subprov id="S21-2AA"><label>2AA</label><para><text>Inserted text.</text></para></subprov>
      <notes>
        <history-note id="HN1">
          <amended-provision>Section 21(2AA)</amended-provision>
          <amending-operation>inserted</amending-operation>
          <amending-provision href="A3">section 3</amending-provision>
          <amending-leg>Example Amendment Act 2025</amending-leg>
          Section 21(2AA): inserted by section 3 of the Example Amendment Act 2025 (2025 No 4).
        </history-note>
      </notes>
    </prov>
  </body>
</act>
"""
    amendment_xml = b"""\
<act>
  <body>
    <prov id="A3"><label>3</label><heading>Section 21 amended</heading>
      <prov.body><para><text>1 Section is amended by omitting 21(2) old words and substituting new words. 2 Section is amended by inserting the following subsection after 21 subsection: 2AA New text.</text></para></prov.body>
    </prov>
  </body>
</act>
"""
    operation_surface = build_operation_surface(
        parse_nz_source_document(target_xml),
        work_id="act_public_2020_1",
        archived_dependency_work_ids=frozenset({"act_public_2025_4"}),
    )
    payload_surface = build_payload_surface(
        operation_surface,
        dependency_documents={"act_public_2025_4": parse_nz_source_document(amendment_xml)},
    )

    report = build_instruction_workqueue(operation_surface, payload_surface)
    row = report.rows[0]

    assert row.target_address == "section:21/subsection:2AA"
    assert row.payload_structural_subfamily_status == "blocked_mixed_text_and_structural_insert_payload_not_lowered"
    assert row.payload_structural_subfamily == "mixed_text_and_structural_insert_payload"
    assert (
        row.payload_structural_subfamily_rule_id
        == "nz_instruction_structural_subfamily_mixed_text_and_structural_insert_payload_blocked"
    )


def test_build_instruction_workqueue_classifies_direct_text_insert_payload() -> None:
    target_xml = b"""\
<act>
  <body>
    <prov id="S79"><label>79</label><heading>Interpretation</heading>
      <subprov id="S79-1"><label>1</label><para><text>Definition text.</text></para></subprov>
      <notes>
        <history-note id="HN1">
          <amended-provision>Section 79(1)</amended-provision>
          <amending-operation>amended</amending-operation>
          <amending-provision href="A3">section 3</amending-provision>
          <amending-leg>Example Amendment Act 2025</amending-leg>
          Section 79(1): amended by section 3 of the Example Amendment Act 2025 (2025 No 4).
        </history-note>
      </notes>
    </prov>
  </body>
</act>
"""
    amendment_xml = b"""\
<act>
  <body>
    <prov id="A3"><label>3</label><heading>Section 79 amended</heading>
      <prov.body><para><text>In section 79(1), definition of traffic offence, paragraph (a), after the Transport Act 1962, insert the Road User Charges Act 1977.</text></para></prov.body>
    </prov>
  </body>
</act>
"""
    operation_surface = build_operation_surface(
        parse_nz_source_document(target_xml),
        work_id="act_public_2020_1",
        archived_dependency_work_ids=frozenset({"act_public_2025_4"}),
    )
    payload_surface = build_payload_surface(
        operation_surface,
        dependency_documents={"act_public_2025_4": parse_nz_source_document(amendment_xml)},
    )

    report = build_instruction_workqueue(operation_surface, payload_surface)
    row = report.rows[0]

    assert row.target_address == "section:79/subsection:1"
    assert row.payload_structural_subfamily_status == "blocked_text_insert_payload_not_lowered"
    assert row.payload_structural_subfamily == "direct_text_insert_payload"
    assert (
        row.payload_structural_subfamily_rule_id
        == "nz_instruction_structural_subfamily_direct_text_insert_payload_blocked"
    )


def test_build_instruction_workqueue_classifies_direct_amended_text_insert_payload() -> None:
    target_xml = b"""\
<act>
  <body>
    <prov id="S80"><label>80</label><heading>Payment</heading>
      <notes>
        <history-note id="HN1">
          <amended-provision>Section 80</amended-provision>
          <amending-operation>amended</amending-operation>
          <amending-provision href="A3">section 3</amending-provision>
          <amending-leg>Example Amendment Act 2025</amending-leg>
          Section 80: amended by section 3 of the Example Amendment Act 2025 (2025 No 4).
        </history-note>
      </notes>
    </prov>
  </body>
</act>
"""
    amendment_xml = b"""\
<act>
  <body>
    <prov id="A3"><label>3</label><heading>Section 80 amended</heading>
      <prov.body><para><text>Section 80 is amended by inserting or the Sentencing Act 2002 after this Act.</text></para></prov.body>
    </prov>
  </body>
</act>
"""
    operation_surface = build_operation_surface(
        parse_nz_source_document(target_xml),
        work_id="act_public_2020_1",
        archived_dependency_work_ids=frozenset({"act_public_2025_4"}),
    )
    payload_surface = build_payload_surface(
        operation_surface,
        dependency_documents={"act_public_2025_4": parse_nz_source_document(amendment_xml)},
    )

    report = build_instruction_workqueue(operation_surface, payload_surface)
    row = report.rows[0]

    assert row.payload_instruction_shape == "direct_amended_by_instruction"
    assert row.payload_structural_subfamily_status == "blocked_text_insert_payload_not_lowered"
    assert row.payload_structural_subfamily == "direct_text_insert_payload"
    assert (
        row.payload_structural_subfamily_rule_id
        == "nz_instruction_structural_subfamily_direct_text_insert_payload_blocked"
    )


def test_build_instruction_workqueue_classifies_incorporated_amendment_stub_payload() -> None:
    target_xml = b"""\
<act>
  <body>
    <prov id="S142"><label>142</label><heading>Target</heading>
      <subprov id="S142-2A"><label>2A</label><para><text>Inserted text.</text></para></subprov>
      <notes>
        <history-note id="HN1">
          <amended-provision>Section 142(2A)</amended-provision>
          <amending-operation>inserted</amending-operation>
          <amending-provision href="A3">section 3</amending-provision>
          <amending-leg>Example Amendment Act 2025</amending-leg>
          Section 142(2A): inserted by section 3 of the Example Amendment Act 2025 (2025 No 4).
        </history-note>
      </notes>
    </prov>
  </body>
</act>
"""
    amendment_xml = b"""\
<act>
  <body>
    <prov id="A3"><label>3</label><heading>Target amended</heading>
      <prov.body><para><text>Amendment(s) incorporated in the Act(s).</text></para></prov.body>
    </prov>
  </body>
</act>
"""
    operation_surface = build_operation_surface(
        parse_nz_source_document(target_xml),
        work_id="act_public_2020_1",
        archived_dependency_work_ids=frozenset({"act_public_2025_4"}),
    )
    payload_surface = build_payload_surface(
        operation_surface,
        dependency_documents={"act_public_2025_4": parse_nz_source_document(amendment_xml)},
    )

    report = build_instruction_workqueue(operation_surface, payload_surface)
    row = report.rows[0]

    assert row.payload_instruction_shape == "other_instruction"
    assert row.payload_structural_subfamily_status == "blocked_incorporated_amendment_stub_payload"
    assert row.payload_structural_subfamily == "incorporated_amendment_stub_payload"
    assert (
        row.payload_structural_subfamily_rule_id
        == "nz_instruction_structural_subfamily_incorporated_amendment_stub_payload_blocked"
    )


def test_build_instruction_workqueue_classifies_mixed_repeal_substitute_payload() -> None:
    target_xml = b"""\
<act>
  <body>
    <prov id="S2"><label>2</label><heading>Interpretation</heading>
      <subprov id="S2-1"><label>1</label><para><text>Definitions.</text></para></subprov>
      <notes>
        <history-note id="HN1">
          <amended-provision>Section 2(1)</amended-provision>
          <amending-operation>replaced</amending-operation>
          <amending-provision href="A44">section 44</amending-provision>
          <amending-leg>Example Amendment Act 2025</amending-leg>
          Section 2(1): replaced by section 44 of the Example Amendment Act 2025 (2025 No 4).
        </history-note>
      </notes>
    </prov>
  </body>
</act>
"""
    amendment_xml = b"""\
<act>
  <body>
    <prov id="A44"><label>44</label><heading>Section 2 amended</heading>
      <prov.body><para><text>Section is amended by repealing 2(1) paragraphs (f) to (g) of the definition of infringement notice and substituting the following paragraphs: f section 66; or g section 139.</text></para></prov.body>
    </prov>
  </body>
</act>
"""
    operation_surface = build_operation_surface(
        parse_nz_source_document(target_xml),
        work_id="act_public_2020_1",
        archived_dependency_work_ids=frozenset({"act_public_2025_4"}),
    )
    payload_surface = build_payload_surface(
        operation_surface,
        dependency_documents={"act_public_2025_4": parse_nz_source_document(amendment_xml)},
    )

    report = build_instruction_workqueue(operation_surface, payload_surface)
    row = report.rows[0]

    assert row.operation_family == "replaced"
    assert row.payload_structural_subfamily_status == "blocked_mixed_repeal_substitute_payload_not_lowered"
    assert row.payload_structural_subfamily == "mixed_repeal_substitute_payload"
    assert (
        row.payload_structural_subfamily_rule_id
        == "nz_instruction_structural_subfamily_mixed_repeal_substitute_payload_blocked"
    )


def test_build_instruction_workqueue_classifies_multi_section_replace_payload() -> None:
    target_xml = b"""\
<act>
  <body>
    <prov id="S23A"><label>23A</label><heading>Old section</heading>
      <notes>
        <history-note id="HN1">
          <amended-provision>Section 23A</amended-provision>
          <amending-operation>replaced</amending-operation>
          <amending-provision href="A3">section 3</amending-provision>
          <amending-leg>Example Amendment Act 2025</amending-leg>
          Section 23A: replaced by section 3 of the Example Amendment Act 2025 (2025 No 4).
        </history-note>
      </notes>
    </prov>
  </body>
</act>
"""
    amendment_xml = b"""\
<act>
  <body>
    <prov id="A3"><label>3</label><heading>Sections 23A and 24 replaced</heading>
      <prov.body><para><text>Replace with: sections 23A and 24 23A Service of documents. 24 Method of service.</text></para></prov.body>
    </prov>
  </body>
</act>
"""
    operation_surface = build_operation_surface(
        parse_nz_source_document(target_xml),
        work_id="act_public_2020_1",
        archived_dependency_work_ids=frozenset({"act_public_2025_4"}),
    )
    payload_surface = build_payload_surface(
        operation_surface,
        dependency_documents={"act_public_2025_4": parse_nz_source_document(amendment_xml)},
    )

    report = build_instruction_workqueue(operation_surface, payload_surface)
    row = report.rows[0]

    assert row.payload_instruction_shape == "direct_substitute_replace_instruction"
    assert row.payload_structural_subfamily_status == "blocked_multi_section_replace_payload_not_lowered"
    assert row.payload_structural_subfamily == "multi_section_replace_payload"
    assert (
        row.payload_structural_subfamily_rule_id
        == "nz_instruction_structural_subfamily_multi_section_replace_payload_blocked"
    )


def test_build_instruction_workqueue_classifies_whole_provision_substitution_payload() -> None:
    target_xml = b"""\
<act>
  <body>
    <prov id="S81"><label>81</label><heading>Old section</heading>
      <notes>
        <history-note id="HN1">
          <amended-provision>Section 81</amended-provision>
          <amending-operation>replaced</amending-operation>
          <amending-provision href="A3">section 3</amending-provision>
          <amending-leg>Example Amendment Act 2025</amending-leg>
          Section 81: replaced by section 3 of the Example Amendment Act 2025 (2025 No 4).
        </history-note>
      </notes>
    </prov>
  </body>
</act>
"""
    amendment_xml = b"""\
<act>
  <body>
    <prov id="A3"><label>3</label><heading>New section 81 substituted</heading>
      <prov.body><para><text>Section 81 is repealed and the following section substituted: 81 Time to pay.</text></para></prov.body>
    </prov>
  </body>
</act>
"""
    operation_surface = build_operation_surface(
        parse_nz_source_document(target_xml),
        work_id="act_public_2020_1",
        archived_dependency_work_ids=frozenset({"act_public_2025_4"}),
    )
    payload_surface = build_payload_surface(
        operation_surface,
        dependency_documents={"act_public_2025_4": parse_nz_source_document(amendment_xml)},
    )

    report = build_instruction_workqueue(operation_surface, payload_surface)
    row = report.rows[0]

    assert row.payload_instruction_shape == "direct_substitute_replace_instruction"
    assert row.payload_structural_subfamily_status == "blocked_whole_provision_substitution_payload_not_lowered"
    assert row.payload_structural_subfamily == "whole_provision_substitution_payload"
    assert (
        row.payload_structural_subfamily_rule_id
        == "nz_instruction_structural_subfamily_whole_provision_substitution_payload_blocked"
    )


def test_build_instruction_workqueue_classifies_direct_single_text_substitution_candidate() -> None:
    target_xml = b"""\
<act>
  <body>
    <prov id="S21"><label>21</label><heading>Target</heading>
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
"""
    amendment_xml = b"""\
<act>
  <body>
    <prov id="A3"><label>3</label><heading>Text replacement</heading>
      <prov.body><para><text>In section 21, replace old words with new words.</text></para></prov.body>
    </prov>
  </body>
</act>
"""
    operation_surface = build_operation_surface(
        parse_nz_source_document(target_xml),
        work_id="act_public_2020_1",
        archived_dependency_work_ids=frozenset({"act_public_2025_4"}),
    )
    payload_surface = build_payload_surface(
        operation_surface,
        dependency_documents={"act_public_2025_4": parse_nz_source_document(amendment_xml)},
    )

    report = build_instruction_workqueue(operation_surface, payload_surface)
    row = report.rows[0]

    assert report.summary()["direct_single_text_substitution_candidates"] == 1
    assert report.summary()["instruction_subfamily_status_counts"] == {
        "candidate_direct_single_text_substitution": 1,
    }
    assert report.summary()["target_citation_status_counts"] == {"matched": 1}
    assert report.summary()["text_substitution_scope_counts"] == {"inline_text_single_occurrence": 1}
    assert row.instruction_subfamily_status == "candidate_direct_single_text_substitution"
    assert row.instruction_subfamily == "direct_single_text_substitution"
    assert row.instruction_subfamily_rule_id == "nz_instruction_semantics_direct_single_text_substitution_candidate"
    assert row.payload_structural_subfamily_status == ""
    assert row.payload_structural_subfamily == ""
    assert row.payload_structural_subfamily_rule_id == ""
    assert row.instruction_clause_count == 1
    assert row.explicit_target_citation == "section 21"
    assert row.target_citation_status == "matched"
    assert row.old_text == "old words"
    assert row.new_text == "new words"
    assert row.text_substitution_scope == "inline_text_single_occurrence"
    filtered = report.to_jsonable(row_limit=10, instruction_subfamily="direct_single_text_substitution")
    assert len(filtered["rows"]) == 1
    assert (
        report.to_jsonable(
            row_limit=10,
            payload_structural_subfamily_status="blocked_structural_insert_payload_not_lowered",
        )["rows"]
        == []
    )
    evidence_row = report.operation_evidence_rows()[0].to_dict()
    evidence_row = evidence_row
    evidence_detail = cast(dict[str, Any], evidence_row["detail"])
    assert evidence_detail["instruction_subfamily"] == "direct_single_text_substitution"
    assert evidence_detail["old_text"] == "old words"


def test_latest_oracle_target_resolution_evidence_stays_typed_until_nest() -> None:
    row = NZInstructionWorkQueueRow(
        row_id="candidate-row",
        operation_row_id="op-candidate",
        effect_readiness_row_id="ready-candidate",
        queue_status=NZWorkQueueStatus.CANDIDATE,
        operation_family="amended",
        target_address="section:21",
        effect_readiness_status="blocked_text_or_structural_amendment_semantics_not_extracted",
        blocking_rule_id="nz_effect_readiness_amendment_semantics_not_extracted",
        amending_work_id="act_public_2025_4",
        amending_provision_hrefs=("A3",),
        instruction_semantic_candidate_status=(
            NZInstructionSemanticCandidateStatus.CANDIDATE_ONLY_INSTRUCTION_SEMANTICS
        ),
        instruction_semantic_candidate_family=NZInstructionSemanticCandidateFamily.AMEND_INSTRUCTION,
        instruction_semantic_rule_id="nz_instruction_semantics_candidate_direct_instruction",
        payload_instruction_shape=NZPayloadInstructionShape.DIRECT_AMENDED_BY_INSTRUCTION,
        payload_instruction_safety=NZPayloadInstructionSafety.CANDIDATE_ONLY_SEMANTIC_CLASSIFICATION,
        payload_match_headings=("Amend",),
        payload_text_snippets=(),
        latest_oracle_target_resolution_status=(
            NZLatestOracleTargetResolutionStatus.EXACT_SOURCE_PATH
        ),
        latest_oracle_target_resolution_rule_id=(
            "nz_instruction_latest_oracle_target_exact_source_path"
        ),
        latest_oracle_target_source_path=("prov:21",),
    )
    coverage = _latest_oracle_target_resolution_evidence(row)
    assert type(coverage) is TargetResolutionCoverage
    detail = coverage.to_diagnostic_detail()
    assert detail["family"] == "target_resolution"
    assert detail["target_resolution_status"] == "resolved"
    assert detail["selected_target"] == "prov:21"
    assert detail["scope_confidence"] == "explicit_source"
    assert detail["jurisdiction_status"] == "exact_source_path"
    unlabeled_row = NZInstructionWorkQueueRow(
        row_id="unlabeled-carrier-row",
        operation_row_id="op-unlabeled",
        effect_readiness_row_id="ready-unlabeled",
        queue_status=NZWorkQueueStatus.CANDIDATE,
        operation_family="amended",
        target_address="section:21/paragraph:a",
        effect_readiness_status="blocked_text_or_structural_amendment_semantics_not_extracted",
        blocking_rule_id="nz_effect_readiness_amendment_semantics_not_extracted",
        amending_work_id="act_public_2025_4",
        amending_provision_hrefs=("A3",),
        instruction_semantic_candidate_status=(
            NZInstructionSemanticCandidateStatus.CANDIDATE_ONLY_INSTRUCTION_SEMANTICS
        ),
        instruction_semantic_candidate_family=NZInstructionSemanticCandidateFamily.AMEND_INSTRUCTION,
        instruction_semantic_rule_id="nz_instruction_semantics_candidate_direct_instruction",
        payload_instruction_shape=NZPayloadInstructionShape.DIRECT_AMENDED_BY_INSTRUCTION,
        payload_instruction_safety=NZPayloadInstructionSafety.CANDIDATE_ONLY_SEMANTIC_CLASSIFICATION,
        payload_match_headings=("Amend",),
        payload_text_snippets=(),
        latest_oracle_target_resolution_status=(
            NZLatestOracleTargetResolutionStatus.VIA_UNLABELED_SOURCE_CARRIER
        ),
        latest_oracle_target_resolution_rule_id=(
            "nz_instruction_latest_oracle_target_via_unlabeled_source_carrier"
        ),
        latest_oracle_target_source_path=("prov:21", "subprov#2", "label-para:a"),
    )
    unlabeled_coverage = _latest_oracle_target_resolution_evidence(unlabeled_row)
    assert type(unlabeled_coverage) is TargetResolutionCoverage
    unlabeled_detail = unlabeled_coverage.to_diagnostic_detail()
    assert unlabeled_detail["family"] == "target_resolution"
    assert unlabeled_detail["target_resolution_status"] == "recovered"
    assert unlabeled_detail["selected_target"] == "prov:21/subprov#2/label-para:a"
    assert "scope_confidence" not in unlabeled_detail
    assert unlabeled_detail["jurisdiction_status"] == "via_unlabeled_source_carrier"
    assert unlabeled_detail["rule_id"] == (
        "nz_instruction_latest_oracle_target_via_unlabeled_source_carrier"
    )
    assert _latest_oracle_target_resolution_evidence(
        NZInstructionWorkQueueRow(
            row_id="empty-row",
            operation_row_id="op-empty",
            effect_readiness_row_id="ready-empty",
            queue_status=NZWorkQueueStatus.BLOCKED,
            operation_family="amended",
            target_address="section:1",
            effect_readiness_status="blocked_payload_witness_not_available",
            blocking_rule_id="nz_effect_readiness_payload_witness_not_available",
            amending_work_id="act_public_2025_5",
            amending_provision_hrefs=(),
            instruction_semantic_candidate_status=(
                NZInstructionSemanticCandidateStatus.BLOCKED_PAYLOAD_WITNESS_NOT_AVAILABLE
            ),
            instruction_semantic_candidate_family=NZInstructionSemanticCandidateFamily.NONE,
            instruction_semantic_rule_id="nz_instruction_semantics_payload_witness_not_available",
            payload_instruction_shape=NZPayloadInstructionShape.NONE,
            payload_instruction_safety=NZPayloadInstructionSafety.NONE,
            payload_match_headings=(),
            payload_text_snippets=(),
        )
    ) is None


def test_build_instruction_workqueue_records_latest_oracle_text_witness_for_text_substitution() -> None:
    target_xml = b"""\
<act>
  <body>
    <prov id="S21"><label>21</label><heading>Target</heading>
      <prov.body><para><text>The provision already contains new words.</text></para></prov.body>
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
"""
    amendment_xml = b"""\
<act>
  <body>
    <prov id="A3"><label>3</label><heading>Text replacement</heading>
      <prov.body><para><text>In section 21, replace old words with new words.</text></para></prov.body>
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

    report = build_instruction_workqueue(operation_surface, payload_surface, target_document=target_document)
    row = report.rows[0]
    evidence_row = report.operation_evidence_rows()[0].to_dict()

    assert row.instruction_subfamily == "direct_single_text_substitution"
    assert row.latest_oracle_text_status == "oracle_new_text_only"
    assert row.latest_oracle_text_rule_id == "nz_instruction_latest_oracle_text_oracle_new_text_only"
    assert row.latest_oracle_target_resolution_status == "exact_source_path"
    assert row.latest_oracle_target_resolution_rule_id == "nz_instruction_latest_oracle_target_exact_source_path"
    assert row.latest_oracle_target_source_path == ("prov:21",)
    assert row.latest_oracle_old_text_occurrences == 0
    assert row.latest_oracle_new_text_occurrences == 1
    assert report.summary()["latest_oracle_text_status_counts"] == {"oracle_new_text_only": 1}
    evidence_row = evidence_row
    evidence_detail = cast(dict[str, Any], evidence_row["detail"])
    assert evidence_detail["latest_oracle_text_status"] == "oracle_new_text_only"
    assert evidence_detail["latest_oracle_new_text_occurrences"] == 1
    typed_coverage = _latest_oracle_target_resolution_evidence(row)
    assert type(typed_coverage) is TargetResolutionCoverage
    projected = typed_coverage.to_diagnostic_detail()
    assert projected["family"] == "target_resolution"
    assert projected["target_resolution_status"] == "resolved"
    assert projected["selected_target"] == "prov:21"
    assert evidence_detail["latest_oracle_target_resolution"] == {
        "rule_id": "nz_instruction_latest_oracle_target_exact_source_path",
        "phase": "oracle",
        "blocking": False,
        "strict_disposition": "record",
        "quirks_disposition": "record",
        "family": "target_resolution",
        "reason": "latest oracle source node resolved for instruction text witness",
        "target_resolution_status": "resolved",
        "source_target": "section:21",
        "candidate_count": 1,
        "selected_target": "prov:21",
        "selected_target_differs_from_source": True,
        "scope_confidence": "explicit_source",
        "jurisdiction_status": "exact_source_path",
        "source_path": ["prov:21"],
    }


def test_build_instruction_workqueue_records_latest_oracle_text_when_new_contains_old_text() -> None:
    target_xml = b"""\
<act>
  <body>
    <prov id="S21"><label>21</label><heading>Target</heading>
      <prov.body><para><text>The Registrar or the chief executive may act.</text></para></prov.body>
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
"""
    amendment_xml = b"""\
<act>
  <body>
    <prov id="A3"><label>3</label><heading>Text replacement</heading>
      <prov.body><para><text>In section 21, replace Registrar with Registrar or the chief executive.</text></para></prov.body>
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

    report = build_instruction_workqueue(operation_surface, payload_surface, target_document=target_document)

    assert report.rows[0].latest_oracle_text_status == "oracle_new_text_contains_old_text"
    assert report.rows[0].latest_oracle_old_text_occurrences == 1
    assert report.rows[0].latest_oracle_new_text_occurrences == 1


def test_build_instruction_workqueue_parses_full_payload_text_not_truncated_snippet() -> None:
    old_text = " ".join(f"old{i}" for i in range(80))
    target_xml = b"""\
<act>
  <body>
    <prov id="S21"><label>21</label><heading>Target</heading>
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
"""
    amendment_xml = f"""\
<act>
  <body>
    <prov id="A3"><label>3</label><heading>Text replacement</heading>
      <prov.body><para><text>In section 21, replace {old_text} with new words.</text></para></prov.body>
    </prov>
  </body>
</act>
""".encode()
    operation_surface = build_operation_surface(
        parse_nz_source_document(target_xml),
        work_id="act_public_2020_1",
        archived_dependency_work_ids=frozenset({"act_public_2025_4"}),
    )
    payload_surface = build_payload_surface(
        operation_surface,
        dependency_documents={"act_public_2025_4": parse_nz_source_document(amendment_xml)},
    )

    report = build_instruction_workqueue(operation_surface, payload_surface)
    row = report.rows[0]

    assert row.instruction_subfamily_status == "candidate_direct_single_text_substitution"
    assert row.old_text == old_text
    assert row.new_text == "new words"
    assert row.payload_text_snippets[0].endswith("...")
    assert len(row.payload_text_snippets[0]) < len(row.old_text)


def test_build_instruction_workqueue_blocks_latest_oracle_text_when_target_granularity_is_not_indexed() -> None:
    target_xml = b"""\
<act>
  <body>
    <prov id="S21"><label>21</label><heading>Target</heading>
      <subprov id="S21-1"><label>1</label><para><text>Paragraph text has new words.</text></para></subprov>
      <notes>
        <history-note id="HN1">
          <amended-provision>Section 21(1)(a)</amended-provision>
          <amending-operation>amended</amending-operation>
          <amending-provision href="A3">section 3</amending-provision>
          <amending-leg>Example Amendment Act 2025</amending-leg>
          Section 21(1)(a): amended by section 3 of the Example Amendment Act 2025 (2025 No 4).
        </history-note>
      </notes>
    </prov>
  </body>
</act>
"""
    amendment_xml = b"""\
<act>
  <body>
    <prov id="A3"><label>3</label><heading>Text replacement</heading>
      <prov.body><para><text>In section 21(1)(a), replace old words with new words.</text></para></prov.body>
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

    report = build_instruction_workqueue(operation_surface, payload_surface, target_document=target_document)

    assert report.rows[0].latest_oracle_text_status == "blocked_target_granularity_not_indexed"
    assert (
        report.rows[0].latest_oracle_text_rule_id
        == "nz_instruction_latest_oracle_text_target_granularity_not_indexed"
    )
    assert report.rows[0].latest_oracle_target_source_path == ("prov:21", "subprov:1")


def test_build_instruction_workqueue_resolves_latest_oracle_text_at_label_para_granularity() -> None:
    target_xml = b"""\
<act>
  <body>
    <prov id="S21"><label>21</label><heading>Target</heading>
      <subprov id="S21-1"><label>1</label>
        <para><text>Intro:</text>
          <label-para><label>a</label><para><text>The paragraph contains new words.</text></para></label-para>
        </para>
      </subprov>
      <notes>
        <history-note id="HN1">
          <amended-provision>Section 21(1)(a)</amended-provision>
          <amending-operation>amended</amending-operation>
          <amending-provision href="A3">section 3</amending-provision>
          <amending-leg>Example Amendment Act 2025</amending-leg>
          Section 21(1)(a): amended by section 3 of the Example Amendment Act 2025 (2025 No 4).
        </history-note>
      </notes>
    </prov>
  </body>
</act>
"""
    amendment_xml = b"""\
<act>
  <body>
    <prov id="A3"><label>3</label><heading>Text replacement</heading>
      <prov.body><para><text>In section 21(1)(a), replace old words with new words.</text></para></prov.body>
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

    report = build_instruction_workqueue(operation_surface, payload_surface, target_document=target_document)

    assert report.rows[0].latest_oracle_text_status == "oracle_new_text_only"
    assert report.rows[0].latest_oracle_target_resolution_status == "exact_source_path"
    assert report.rows[0].latest_oracle_target_source_path == ("prov:21", "subprov:1", "label-para:a")
    assert report.rows[0].latest_oracle_new_text_occurrences == 1


def test_build_instruction_workqueue_resolves_latest_oracle_text_through_unlabeled_source_carrier() -> None:
    target_xml = b"""\
<act>
  <body>
    <prov id="S21"><label>21</label><heading>Target</heading>
      <subprov>
        <para><text>The purposes are:</text>
          <label-para><label>a</label><para><text>new words are present.</text></para></label-para>
        </para>
      </subprov>
      <notes>
        <history-note id="HN1">
          <amended-provision>Section 21(a)</amended-provision>
          <amending-operation>amended</amending-operation>
          <amending-provision href="A3">section 3</amending-provision>
          <amending-leg>Example Amendment Act 2025</amending-leg>
          Section 21(a): amended by section 3 of the Example Amendment Act 2025 (2025 No 4).
        </history-note>
      </notes>
    </prov>
  </body>
</act>
"""
    amendment_xml = b"""\
<act>
  <body>
    <prov id="A3"><label>3</label><heading>Text replacement</heading>
      <prov.body><para><text>In section 21(a), replace old words with new words.</text></para></prov.body>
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

    report = build_instruction_workqueue(operation_surface, payload_surface, target_document=target_document)

    assert report.rows[0].latest_oracle_text_status == "oracle_new_text_only"
    assert report.rows[0].latest_oracle_target_resolution_status == "via_unlabeled_source_carrier"
    assert (
        report.rows[0].latest_oracle_target_resolution_rule_id
        == "nz_instruction_latest_oracle_target_via_unlabeled_source_carrier"
    )
    assert report.rows[0].latest_oracle_target_source_path == ("prov:21", "subprov#2", "label-para:a")
    evidence_row = report.operation_evidence_rows()[0].to_dict()
    evidence_row = evidence_row
    evidence_detail = cast(dict[str, Any], evidence_row["detail"])
    target_resolution = cast(
        dict[str, Any], evidence_detail["latest_oracle_target_resolution"]
    )
    assert target_resolution["target_resolution_status"] == "recovered"
    assert (
        target_resolution["jurisdiction_status"]
        == "via_unlabeled_source_carrier"
    )
    assert (
        target_resolution["selected_target"]
        == "prov:21/subprov#2/label-para:a"
    )


def test_build_instruction_workqueue_latest_oracle_text_ignores_presentation_punctuation_spacing() -> None:
    target_xml = b"""\
<act>
  <body>
    <prov id="S21"><label>21</label><heading>Target</heading>
      <prov.body><para><text>The provision mentions sections 86A , 86C , 86D , and 86DA.</text></para></prov.body>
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
"""
    amendment_xml = b"""\
<act>
  <body>
    <prov id="A3"><label>3</label><heading>Text replacement</heading>
      <prov.body><para><text>In section 21, replace sections 86A, 86C, and 86D with sections 86A, 86C, 86D, and 86DA.</text></para></prov.body>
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

    report = build_instruction_workqueue(operation_surface, payload_surface, target_document=target_document)

    assert report.rows[0].latest_oracle_text_status == "oracle_new_text_only"
    assert report.rows[0].latest_oracle_new_text_occurrences == 1


def test_build_instruction_workqueue_blocks_multi_clause_text_substitution_subfamily() -> None:
    target_xml = b"""\
<act>
  <body>
    <prov id="S21"><label>21</label><heading>Target</heading>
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
"""
    amendment_xml = b"""\
<act>
  <body>
    <prov id="A3"><label>3</label><heading>Text replacements</heading>
      <prov.body>
        <para><text>In section 21, replace old words with new words.</text></para>
        <para><text>In section 22, replace stale words with fresh words.</text></para>
      </prov.body>
    </prov>
  </body>
</act>
"""
    operation_surface = build_operation_surface(
        parse_nz_source_document(target_xml),
        work_id="act_public_2020_1",
        archived_dependency_work_ids=frozenset({"act_public_2025_4"}),
    )
    payload_surface = build_payload_surface(
        operation_surface,
        dependency_documents={"act_public_2025_4": parse_nz_source_document(amendment_xml)},
    )

    report = build_instruction_workqueue(operation_surface, payload_surface)

    assert report.summary()["direct_single_text_substitution_candidates"] == 0
    assert report.rows[0].instruction_subfamily_status == "blocked_multi_clause_payload"
    assert report.rows[0].instruction_subfamily_rule_id == "nz_instruction_semantics_blocked_multi_clause_payload"
    assert report.rows[0].instruction_clause_count == 2


def test_build_instruction_workqueue_extracts_matching_numbered_multi_clause_text_substitution() -> None:
    target_xml = b"""\
<act>
  <body>
    <prov id="S21"><label>21</label><heading>Target</heading>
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
"""
    amendment_xml = b"""\
<act>
  <body>
    <prov id="A3"><label>3</label><heading>Text replacements</heading>
      <prov.body>
        <para><text>1 In section 21, replace old words with new words. 2 In section 22, replace stale words with fresh words.</text></para>
      </prov.body>
    </prov>
  </body>
</act>
"""
    operation_surface = build_operation_surface(
        parse_nz_source_document(target_xml),
        work_id="act_public_2020_1",
        archived_dependency_work_ids=frozenset({"act_public_2025_4"}),
    )
    payload_surface = build_payload_surface(
        operation_surface,
        dependency_documents={"act_public_2025_4": parse_nz_source_document(amendment_xml)},
    )

    report = build_instruction_workqueue(operation_surface, payload_surface)
    row = report.rows[0]

    assert report.summary()["direct_single_text_substitution_candidates"] == 1
    assert row.instruction_subfamily_status == "candidate_direct_multi_clause_text_substitution"
    assert row.instruction_subfamily == "direct_single_text_substitution"
    assert row.instruction_subfamily_rule_id == (
        "nz_instruction_semantics_direct_multi_clause_text_substitution_candidate"
    )
    assert row.instruction_clause_count == 2
    assert row.explicit_target_citation == "section 21"
    assert row.target_citation_status == "matched_in_multi_clause_payload"
    assert row.old_text == "old words"
    assert row.new_text == "new words"


def test_build_instruction_workqueue_extracts_matching_numbered_multi_clause_with_empty_in_carrier() -> None:
    target_xml = b"""\
<act>
  <body>
    <prov id="S21"><label>21</label><heading>Target</heading>
      <subprov id="S21-2"><label>2</label><para><text>Target text.</text></para>
        <label-para><label>b</label><para><text>Paragraph text.</text></para>
          <label-para><label>i</label><para><text>Nested paragraph text.</text></para></label-para>
        </label-para>
      </subprov>
      <notes>
        <history-note id="HN1">
          <amended-provision>Section 21(2)(b)(i)</amended-provision>
          <amending-operation>amended</amending-operation>
          <amending-provision href="A3">section 3</amending-provision>
          <amending-leg>Example Amendment Act 2025</amending-leg>
          Section 21(2)(b)(i): amended by section 3 of the Example Amendment Act 2025 (2025 No 4).
        </history-note>
      </notes>
    </prov>
  </body>
</act>
"""
    amendment_xml = b"""\
<act>
  <body>
    <prov id="A3"><label>3</label><heading>Text replacements</heading>
      <prov.body>
        <para><text>1 In , replace section 21(2)(b)(i) at the address with by a payment method. 2 In , replace section 21(2)(b)(ii) received at that address with received at the notice address.</text></para>
      </prov.body>
    </prov>
  </body>
</act>
"""
    operation_surface = build_operation_surface(
        parse_nz_source_document(target_xml),
        work_id="act_public_2020_1",
        archived_dependency_work_ids=frozenset({"act_public_2025_4"}),
    )
    payload_surface = build_payload_surface(
        operation_surface,
        dependency_documents={"act_public_2025_4": parse_nz_source_document(amendment_xml)},
    )

    report = build_instruction_workqueue(operation_surface, payload_surface)
    row = report.rows[0]

    assert row.instruction_subfamily_status == "candidate_direct_multi_clause_text_substitution"
    assert row.explicit_target_citation == "section 21(2)(b)(i)"
    assert row.old_text == "at the address"
    assert row.new_text == "by a payment method"


def test_build_instruction_workqueue_does_not_absorb_numbered_structural_replace_clause() -> None:
    target_xml = b"""\
<act>
  <body>
    <prov id="S21"><label>21</label><heading>Target</heading>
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
"""
    amendment_xml = b"""\
<act>
  <body>
    <prov id="A3"><label>3</label><heading>Mixed replacements</heading>
      <prov.body>
        <para><text>1 In section 21, replace old words with new words. 2 Replace with: section 22 New structural text.</text></para>
      </prov.body>
    </prov>
  </body>
</act>
"""
    operation_surface = build_operation_surface(
        parse_nz_source_document(target_xml),
        work_id="act_public_2020_1",
        archived_dependency_work_ids=frozenset({"act_public_2025_4"}),
    )
    payload_surface = build_payload_surface(
        operation_surface,
        dependency_documents={"act_public_2025_4": parse_nz_source_document(amendment_xml)},
    )

    report = build_instruction_workqueue(operation_surface, payload_surface)
    row = report.rows[0]

    assert row.instruction_subfamily_status == "candidate_direct_multi_clause_text_substitution"
    assert row.old_text == "old words"
    assert row.new_text == "new words"
    assert "Replace with:" not in row.new_text


def test_build_instruction_workqueue_blocks_numbered_multi_clause_without_matching_target() -> None:
    target_xml = b"""\
<act>
  <body>
    <prov id="S23"><label>23</label><heading>Target</heading>
      <notes>
        <history-note id="HN1">
          <amended-provision>Section 23</amended-provision>
          <amending-operation>amended</amending-operation>
          <amending-provision href="A3">section 3</amending-provision>
          <amending-leg>Example Amendment Act 2025</amending-leg>
          Section 23: amended by section 3 of the Example Amendment Act 2025 (2025 No 4).
        </history-note>
      </notes>
    </prov>
  </body>
</act>
"""
    amendment_xml = b"""\
<act>
  <body>
    <prov id="A3"><label>3</label><heading>Text replacements</heading>
      <prov.body>
        <para><text>1 In section 21, replace old words with new words. 2 In section 22, replace stale words with fresh words.</text></para>
      </prov.body>
    </prov>
  </body>
</act>
"""
    operation_surface = build_operation_surface(
        parse_nz_source_document(target_xml),
        work_id="act_public_2020_1",
        archived_dependency_work_ids=frozenset({"act_public_2025_4"}),
    )
    payload_surface = build_payload_surface(
        operation_surface,
        dependency_documents={"act_public_2025_4": parse_nz_source_document(amendment_xml)},
    )

    report = build_instruction_workqueue(operation_surface, payload_surface)
    row = report.rows[0]

    assert report.summary()["direct_single_text_substitution_candidates"] == 0
    assert row.instruction_subfamily_status == "blocked_multi_clause_no_matching_target"
    assert row.instruction_subfamily_rule_id == "nz_instruction_semantics_blocked_multi_clause_no_matching_target"
    assert row.target_citation_status == "no_match"
    assert row.instruction_clause_count == 2


def test_build_instruction_workqueue_blocks_ambiguous_numbered_multi_clause_same_target() -> None:
    target_xml = b"""\
<act>
  <body>
    <prov id="S21"><label>21</label><heading>Target</heading>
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
"""
    amendment_xml = b"""\
<act>
  <body>
    <prov id="A3"><label>3</label><heading>Text replacements</heading>
      <prov.body>
        <para><text>1 In section 21, replace old words with new words. 2 In section 21, replace stale words with fresh words.</text></para>
      </prov.body>
    </prov>
  </body>
</act>
"""
    operation_surface = build_operation_surface(
        parse_nz_source_document(target_xml),
        work_id="act_public_2020_1",
        archived_dependency_work_ids=frozenset({"act_public_2025_4"}),
    )
    payload_surface = build_payload_surface(
        operation_surface,
        dependency_documents={"act_public_2025_4": parse_nz_source_document(amendment_xml)},
    )

    report = build_instruction_workqueue(operation_surface, payload_surface)
    row = report.rows[0]

    assert report.summary()["direct_single_text_substitution_candidates"] == 0
    assert row.instruction_subfamily_status == "blocked_multi_clause_target_ambiguous"
    assert row.instruction_subfamily_rule_id == "nz_instruction_semantics_blocked_multi_clause_target_ambiguous"
    assert row.target_citation_status == "ambiguous"
    assert row.instruction_clause_count == 2


def test_build_instruction_workqueue_blocks_text_substitution_target_mismatch() -> None:
    target_xml = b"""\
<act>
  <body>
    <prov id="S21"><label>21</label><heading>Target</heading>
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
"""
    amendment_xml = b"""\
<act>
  <body>
    <prov id="A3"><label>3</label><heading>Text replacement</heading>
      <prov.body><para><text>In section 22, replace old words with new words.</text></para></prov.body>
    </prov>
  </body>
</act>
"""
    operation_surface = build_operation_surface(
        parse_nz_source_document(target_xml),
        work_id="act_public_2020_1",
        archived_dependency_work_ids=frozenset({"act_public_2025_4"}),
    )
    payload_surface = build_payload_surface(
        operation_surface,
        dependency_documents={"act_public_2025_4": parse_nz_source_document(amendment_xml)},
    )

    report = build_instruction_workqueue(operation_surface, payload_surface)

    assert report.summary()["direct_single_text_substitution_candidates"] == 0
    assert report.rows[0].instruction_subfamily_status == "blocked_target_citation_mismatch"
    assert report.rows[0].instruction_subfamily_rule_id == "nz_instruction_semantics_blocked_target_citation_mismatch"
    assert report.rows[0].explicit_target_citation == "section 22"
    assert report.rows[0].target_citation_status == "mismatch"


def test_build_instruction_workqueue_classifies_each_place_text_substitution_candidate() -> None:
    target_xml = b"""\
<act>
  <body>
    <prov id="S21"><label>21</label><heading>Target</heading>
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
"""
    amendment_xml = b"""\
<act>
  <body>
    <prov id="A3"><label>3</label><heading>Text replacement</heading>
      <prov.body><para><text>In section 21, replace solicitor with lawyer in each place.</text></para></prov.body>
    </prov>
  </body>
</act>
"""
    operation_surface = build_operation_surface(
        parse_nz_source_document(target_xml),
        work_id="act_public_2020_1",
        archived_dependency_work_ids=frozenset({"act_public_2025_4"}),
    )
    payload_surface = build_payload_surface(
        operation_surface,
        dependency_documents={"act_public_2025_4": parse_nz_source_document(amendment_xml)},
    )

    report = build_instruction_workqueue(operation_surface, payload_surface)

    assert report.summary()["direct_single_text_substitution_candidates"] == 0
    assert report.summary()["direct_each_place_text_substitution_candidates"] == 1
    assert report.rows[0].instruction_subfamily_status == "candidate_direct_each_place_text_substitution"
    assert report.rows[0].instruction_subfamily == "direct_each_place_text_substitution"
    assert report.summary()["target_citation_status_counts"] == {"matched": 1}
    assert report.summary()["text_substitution_scope_counts"] == {"inline_text_each_place": 1}
    assert (
        report.rows[0].instruction_subfamily_rule_id
        == "nz_instruction_semantics_direct_each_place_text_substitution_candidate"
    )
    assert report.rows[0].old_text == "solicitor"
    assert report.rows[0].new_text == "lawyer"
    assert report.rows[0].text_substitution_scope == "inline_text_each_place"


def test_build_instruction_workqueue_classifies_omitting_substituting_text_substitution_candidate() -> None:
    target_xml = b"""\
<act>
  <body>
    <prov id="S21"><label>21</label><heading>Target</heading>
      <subprov id="S21-2"><label>2</label><para><text>The reminder notice that contains the required particulars.</text></para></subprov>
      <notes>
        <history-note id="HN1">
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
    <prov id="A3"><label>3</label><heading>Text substitution</heading>
      <prov.body><para><text>Section is amended by omitting 21(2) in the prescribed form containing and substituting that contains.</text></para></prov.body>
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

    report = build_instruction_workqueue(operation_surface, payload_surface, target_document=target_document)
    row = report.rows[0]

    assert row.instruction_subfamily_status == "candidate_direct_omitting_substituting_text_substitution"
    assert row.instruction_subfamily == "direct_single_text_substitution"
    assert row.instruction_subfamily_rule_id == (
        "nz_instruction_semantics_direct_omitting_substituting_text_substitution_candidate"
    )
    assert row.explicit_target_citation == "section 21(2)"
    assert row.target_citation_status == "matched"
    assert row.old_text == "in the prescribed form containing"
    assert row.new_text == "that contains"
    assert row.latest_oracle_text_status == "oracle_new_text_only"


def test_build_instruction_workqueue_blocks_omitting_substituting_each_place() -> None:
    target_xml = b"""\
<act>
  <body>
    <prov id="S21"><label>21</label><heading>Target</heading>
      <subprov id="S21-3A"><label>3A</label><para><text>Target text.</text></para></subprov>
      <notes>
        <history-note id="HN1">
          <amended-provision>Section 21(3A)</amended-provision>
          <amending-operation>amended</amending-operation>
          <amending-provision href="A3">section 3</amending-provision>
          <amending-leg>Example Amendment Act 2025</amending-leg>
          Section 21(3A): amended by section 3 of the Example Amendment Act 2025 (2025 No 4).
        </history-note>
      </notes>
    </prov>
  </body>
</act>
"""
    amendment_xml = b"""\
<act>
  <body>
    <prov id="A3"><label>3</label><heading>Text substitution</heading>
      <prov.body><para><text>is amended by omitting Section 21(3A) the defendant to pay the infringement fee in each place where it appears and substituting in each case the infringement fee to be paid.</text></para></prov.body>
    </prov>
  </body>
</act>
"""
    operation_surface = build_operation_surface(
        parse_nz_source_document(target_xml),
        work_id="act_public_2020_1",
        archived_dependency_work_ids=frozenset({"act_public_2025_4"}),
    )
    payload_surface = build_payload_surface(
        operation_surface,
        dependency_documents={"act_public_2025_4": parse_nz_source_document(amendment_xml)},
    )

    report = build_instruction_workqueue(operation_surface, payload_surface)
    row = report.rows[0]

    assert row.instruction_subfamily_status == "candidate_direct_each_place_omitting_substituting_text_substitution"
    assert row.instruction_subfamily == "direct_each_place_text_substitution"
    assert (
        row.instruction_subfamily_rule_id
        == "nz_instruction_semantics_direct_each_place_omitting_substituting_text_substitution_candidate"
    )
    assert row.old_text == "the defendant to pay the infringement fee"
    assert row.new_text == "the infringement fee to be paid"
    assert row.text_substitution_scope == "inline_text_each_place"


def test_build_instruction_workqueue_extracts_matching_multi_clause_omitting_substituting() -> None:
    target_xml = b"""\
<act>
  <body>
    <prov id="S21"><label>21</label><heading>Target</heading>
      <subprov id="S21-1"><label>1</label><para><text>New first text.</text></para>
        <label-para><label>b</label><para><text>providing particulars of a reminder notice in accordance with requirements.</text></para></label-para>
      </subprov>
      <notes>
        <history-note id="HN1">
          <amended-provision>Section 21(1)(b)</amended-provision>
          <amending-operation>amended</amending-operation>
          <amending-provision href="A3">section 3</amending-provision>
          <amending-leg>Example Amendment Act 2025</amending-leg>
          Section 21(1)(b): amended by section 3 of the Example Amendment Act 2025 (2025 No 4).
        </history-note>
      </notes>
    </prov>
  </body>
</act>
"""
    amendment_xml = b"""\
<act>
  <body>
    <prov id="A3"><label>3</label><heading>Text substitution</heading>
      <prov.body><para><text>1 Section is amended by omitting 21(1)(b) filing in a Court a copy of a reminder notice and substituting providing particulars of a reminder notice in accordance with requirements. 2 Section is amended by omitting 21(2) old words and substituting new words.</text></para></prov.body>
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

    report = build_instruction_workqueue(operation_surface, payload_surface, target_document=target_document)
    row = report.rows[0]

    assert row.instruction_subfamily_status == "candidate_direct_multi_clause_omitting_substituting_text_substitution"
    assert row.instruction_subfamily_rule_id == (
        "nz_instruction_semantics_direct_multi_clause_omitting_substituting_text_substitution_candidate"
    )
    assert row.explicit_target_citation == "section 21(1)(b)"
    assert row.old_text == "filing in a Court a copy of a reminder notice"
    assert row.new_text == "providing particulars of a reminder notice in accordance with requirements"
    assert row.latest_oracle_text_status == "oracle_new_text_only"


def test_build_instruction_workqueue_blocks_structural_omitting_substituting_payload() -> None:
    target_xml = b"""\
<act>
  <body>
    <prov id="S2"><label>2</label><heading>Target</heading>
      <subprov id="S2-1"><label>1</label><para><text>Target text.</text></para></subprov>
      <notes>
        <history-note id="HN1">
          <amended-provision>Section 2(1)</amended-provision>
          <amending-operation>amended</amending-operation>
          <amending-provision href="A3">section 3</amending-provision>
          <amending-leg>Example Amendment Act 2025</amending-leg>
          Section 2(1): amended by section 3 of the Example Amendment Act 2025 (2025 No 4).
        </history-note>
      </notes>
    </prov>
  </body>
</act>
"""
    amendment_xml = b"""\
<act>
  <body>
    <prov id="A3"><label>3</label><heading>Structural substitution</heading>
      <prov.body><para><text>Section is amended by omitting 2(1) paragraphs (f) to (g) of the definition of infringement notice and substituting the following paragraphs: f section 66; or g section 139.</text></para></prov.body>
    </prov>
  </body>
</act>
"""
    operation_surface = build_operation_surface(
        parse_nz_source_document(target_xml),
        work_id="act_public_2020_1",
        archived_dependency_work_ids=frozenset({"act_public_2025_4"}),
    )
    payload_surface = build_payload_surface(
        operation_surface,
        dependency_documents={"act_public_2025_4": parse_nz_source_document(amendment_xml)},
    )

    report = build_instruction_workqueue(operation_surface, payload_surface)
    row = report.rows[0]

    assert row.instruction_subfamily_status == "blocked_structural_omitting_substituting_payload"
    assert row.instruction_subfamily_rule_id == "nz_instruction_semantics_blocked_structural_omitting_substituting_payload"
    assert row.explicit_target_citation == "section 2(1)"


def test_build_instruction_workqueue_blocks_flattened_structural_tail_after_omitting_substituting() -> None:
    target_xml = b"""\
<act>
  <body>
    <prov id="S78B"><label>78B</label><heading>Target</heading>
      <subprov id="S78B-1"><label>1</label>
        <label-para><label>a</label><para><text>Target text.</text></para></label-para>
      </subprov>
      <notes>
        <history-note id="HN1">
          <amended-provision>Section 78B(1)(a)</amended-provision>
          <amending-operation>amended</amending-operation>
          <amending-provision href="A3">section 3</amending-provision>
          <amending-leg>Example Amendment Act 2025</amending-leg>
          Section 78B(1)(a): amended by section 3 of the Example Amendment Act 2025 (2025 No 4).
        </history-note>
      </notes>
    </prov>
  </body>
</act>
"""
    amendment_xml = b"""\
<act>
  <body>
    <prov id="A3"><label>3</label><heading>Flattened structural payload</heading>
      <prov.body><para><text>1 is amended by omitting Section 78B(1)(a) old text and substituting new text. 2 is amended by repealing subparagraph (ii) and substituting the following subparagraphs.</text></para></prov.body>
    </prov>
  </body>
</act>
"""
    operation_surface = build_operation_surface(
        parse_nz_source_document(target_xml),
        work_id="act_public_2020_1",
        archived_dependency_work_ids=frozenset({"act_public_2025_4"}),
    )
    payload_surface = build_payload_surface(
        operation_surface,
        dependency_documents={"act_public_2025_4": parse_nz_source_document(amendment_xml)},
    )

    report = build_instruction_workqueue(operation_surface, payload_surface)
    row = report.rows[0]

    # The flattened tail repeats "and substituting", so the old/new boundary
    # cannot be placed: the clause is refused before any old/new text is read.
    assert row.instruction_subfamily_status == "blocked_omitting_substituting_ambiguous_split"
    assert row.instruction_subfamily_rule_id == "nz_instruction_semantics_blocked_omitting_substituting_ambiguous_split"
    assert row.explicit_target_citation == "section 78B(1)(a)"
    assert (row.old_text, row.new_text) == ("", "")


def test_write_instruction_workqueue_evidence_jsonl_is_report_query_compatible(tmp_path) -> None:
    target_xml = b"""\
<act>
  <body>
    <prov id="S1"><label>1</label><heading>Target</heading>
      <notes>
        <history-note id="HN1">
          <amended-provision>Section 1</amended-provision>
          <amending-operation>amended</amending-operation>
          <amending-provision href="A3">section 3</amending-provision>
          <amending-leg>Example Amendment Act 2025</amending-leg>
          Section 1: amended by section 3 of the Example Amendment Act 2025 (2025 No 4).
        </history-note>
      </notes>
    </prov>
  </body>
</act>
"""
    amendment_xml = b"""\
<act>
  <body>
    <prov id="A3"><label>3</label><heading>Amend</heading>
      <prov.body><para><text>Section 1 is amended by replacing Old with New.</text></para></prov.body>
    </prov>
  </body>
</act>
"""
    operation_surface = build_operation_surface(
        parse_nz_source_document(target_xml),
        work_id="act_public_2020_1",
        archived_dependency_work_ids=frozenset({"act_public_2025_4"}),
    )
    payload_surface = build_payload_surface(
        operation_surface,
        dependency_documents={"act_public_2025_4": parse_nz_source_document(amendment_xml)},
    )
    report = build_instruction_workqueue(operation_surface, payload_surface)
    path = tmp_path / "instruction_workqueue.jsonl"

    count = write_evidence_jsonl(report, path)
    records = load_report_query_records((path,), validate=True)

    assert count == 1
    assert len(records) == 1
    assert records[0].validation_issues == ()
    assert records[0].evidence_row["detail"]["instruction_semantic_candidate_family"] == "amend_instruction"


def test_nz_instruction_workqueue_cli_evidence_rows_respect_filters(monkeypatch, capsys, tmp_path) -> None:
    report = NZInstructionWorkQueueReport(
        work_id="act_public_2020_1",
        rows=(
            NZInstructionWorkQueueRow(
                row_id="candidate-row",
                operation_row_id="op-candidate",
                effect_readiness_row_id="ready-candidate",
                queue_status=NZWorkQueueStatus.CANDIDATE,
                operation_family="amended",
                target_address="section:1",
                effect_readiness_status="blocked_text_or_structural_amendment_semantics_not_extracted",
                blocking_rule_id="nz_effect_readiness_amendment_semantics_not_extracted",
                amending_work_id="act_public_2025_4",
                amending_provision_hrefs=("A3",),
                instruction_semantic_candidate_status=NZInstructionSemanticCandidateStatus.CANDIDATE_ONLY_INSTRUCTION_SEMANTICS,
                instruction_semantic_candidate_family=NZInstructionSemanticCandidateFamily.AMEND_INSTRUCTION,
                instruction_semantic_rule_id="nz_instruction_semantics_candidate_direct_instruction",
                payload_instruction_shape=NZPayloadInstructionShape.DIRECT_AMENDED_BY_INSTRUCTION,
                payload_instruction_safety=NZPayloadInstructionSafety.CANDIDATE_ONLY_SEMANTIC_CLASSIFICATION,
                payload_match_headings=("Amend",),
                payload_text_snippets=("Section 1 is amended by replacing Old with New.",),
            ),
            NZInstructionWorkQueueRow(
                row_id="blocked-row",
                operation_row_id="op-blocked",
                effect_readiness_row_id="ready-blocked",
                queue_status=NZWorkQueueStatus.BLOCKED,
                operation_family="amended",
                target_address="section:2",
                effect_readiness_status="blocked_payload_witness_not_available",
                blocking_rule_id="nz_effect_readiness_payload_witness_not_available",
                amending_work_id="act_public_2025_5",
                amending_provision_hrefs=("A4",),
                instruction_semantic_candidate_status=NZInstructionSemanticCandidateStatus.BLOCKED_PAYLOAD_WITNESS_NOT_AVAILABLE,
                instruction_semantic_candidate_family=NZInstructionSemanticCandidateFamily.NONE,
                instruction_semantic_rule_id="nz_instruction_semantics_payload_witness_not_available",
                payload_instruction_shape=NZPayloadInstructionShape.NONE,
                payload_instruction_safety=NZPayloadInstructionSafety.NONE,
                payload_match_headings=(),
                payload_text_snippets=(),
            ),
        ),
    )
    monkeypatch.setattr(instruction_workqueue, "build_archived_work_instruction_workqueue", lambda _db, _work_id: report)
    evidence_path = tmp_path / "filtered_instruction_workqueue.jsonl"
    args = argparse.Namespace(
        db="unused.farchive",
        work_id="act_public_2020_1",
        limit=10,
        summary_only=False,
        queue_status="blocked",
        instruction_family="",
        instruction_shape="",
        instruction_subfamily_status="",
        instruction_subfamily="",
        payload_structural_subfamily_status="",
        payload_structural_subfamily="",
        candidate_only=False,
        evidence_rows=True,
        evidence_jsonl=str(evidence_path),
        json=True,
    )

    instruction_workqueue.main(args)
    payload = json.loads(capsys.readouterr().out)
    written_rows = [json.loads(line) for line in evidence_path.read_text(encoding="utf-8").splitlines()]

    assert [row["row_id"] for row in payload["rows"]] == ["blocked-row"]
    assert payload["summary"]["rows"] == 2
    assert payload["filters"] == {"queue_status": "blocked"}
    assert payload["filtered_summary"]["rows"] == 1
    assert payload["filtered_summary"]["queue_status_counts"] == {"blocked": 1}
    assert [row["row_id"] for row in payload["evidence"]["operation_rows"]] == ["blocked-row"]
    assert payload["evidence"]["operation_rows"][0]["detail"]["queue_status"] == "blocked"
    assert payload["evidence_jsonl"]["rows"] == 1
    assert [row["row_id"] for row in written_rows] == ["blocked-row"]


def test_nz_instruction_workqueue_text_cli_prints_filtered_context(monkeypatch, capsys) -> None:
    report = NZInstructionWorkQueueReport(
        work_id="act_public_2020_1",
        rows=(
            NZInstructionWorkQueueRow(
                row_id="candidate-row",
                operation_row_id="op-candidate",
                effect_readiness_row_id="ready-candidate",
                queue_status=NZWorkQueueStatus.CANDIDATE,
                operation_family="amended",
                target_address="section:1",
                effect_readiness_status="blocked_text_or_structural_amendment_semantics_not_extracted",
                blocking_rule_id="nz_effect_readiness_amendment_semantics_not_extracted",
                amending_work_id="act_public_2025_4",
                amending_provision_hrefs=("A3",),
                instruction_semantic_candidate_status=NZInstructionSemanticCandidateStatus.CANDIDATE_ONLY_INSTRUCTION_SEMANTICS,
                instruction_semantic_candidate_family=NZInstructionSemanticCandidateFamily.AMEND_INSTRUCTION,
                instruction_semantic_rule_id="nz_instruction_semantics_candidate_direct_instruction",
                payload_instruction_shape=NZPayloadInstructionShape.DIRECT_AMENDED_BY_INSTRUCTION,
                payload_instruction_safety=NZPayloadInstructionSafety.CANDIDATE_ONLY_SEMANTIC_CLASSIFICATION,
                payload_match_headings=("Amend",),
                payload_text_snippets=("Section 1 is amended by replacing Old with New.",),
            ),
            NZInstructionWorkQueueRow(
                row_id="blocked-row",
                operation_row_id="op-blocked",
                effect_readiness_row_id="ready-blocked",
                queue_status=NZWorkQueueStatus.BLOCKED,
                operation_family="amended",
                target_address="section:2",
                effect_readiness_status="blocked_payload_witness_not_available",
                blocking_rule_id="nz_effect_readiness_payload_witness_not_available",
                amending_work_id="act_public_2025_5",
                amending_provision_hrefs=("A4",),
                instruction_semantic_candidate_status=NZInstructionSemanticCandidateStatus.BLOCKED_PAYLOAD_WITNESS_NOT_AVAILABLE,
                instruction_semantic_candidate_family=NZInstructionSemanticCandidateFamily.NONE,
                instruction_semantic_rule_id="nz_instruction_semantics_payload_witness_not_available",
                payload_instruction_shape=NZPayloadInstructionShape.NONE,
                payload_instruction_safety=NZPayloadInstructionSafety.NONE,
                payload_match_headings=(),
                payload_text_snippets=(),
            ),
        ),
    )
    monkeypatch.setattr(instruction_workqueue, "build_archived_work_instruction_workqueue", lambda _db, _work_id: report)
    args = argparse.Namespace(
        db="unused.farchive",
        work_id="act_public_2020_1",
        limit=10,
        summary_only=False,
        queue_status="blocked",
        instruction_family="",
        instruction_shape="",
        instruction_subfamily_status="",
        instruction_subfamily="",
        payload_structural_subfamily_status="",
        payload_structural_subfamily="",
        candidate_only=False,
        evidence_rows=False,
        evidence_jsonl=None,
        json=False,
    )

    instruction_workqueue.main(args)
    output = capsys.readouterr().out

    assert "rows=2 filtered_rows=1 filters={'queue_status': 'blocked'}" in output
    assert "blocked-row\tblocked\t-" in output
    assert "candidate-row" not in output


def _typed_amend_in_surfaces(target_xml: bytes, amendment_xml: bytes):
    operation_surface = build_operation_surface(
        parse_nz_source_document(target_xml),
        work_id="act_public_2009_13",
        archived_dependency_work_ids=frozenset({"act_public_2010_35"}),
    )
    payload_surface = build_payload_surface(
        operation_surface,
        dependency_documents={"act_public_2010_35": parse_nz_source_document(amendment_xml)},
    )
    effect_readiness = build_effect_readiness_surface(operation_surface, payload_surface)
    return operation_surface, payload_surface, effect_readiness


def _legacy_v1_artifact_bytes(artifact: NZSourceArtifactV0) -> bytes:
    payload = artifact.to_jsonable()
    payload["document_schema"] = NZ_SOURCE_DOCUMENT_SCHEMA_V1
    identity = cast(dict[str, object], payload["identity"])
    identity["parser_schema"] = NZ_SOURCE_PARSER_SCHEMA_V1
    document = cast(dict[str, object], payload["document"])
    nodes = cast(list[dict[str, object]], document["nodes"])
    for node in nodes:
        node.pop("body_text_spans")
        instructions = cast(list[dict[str, object]], node["amend_instructions"])
        for instruction in instructions:
            instruction.pop("source_xml")
            occurrence = cast(dict[str, str], instruction.pop("occurrence"))
            instruction["each_place"] = occurrence["kind"] == "each"
    payload["document_sha256"] = f"sha256:{hashlib.sha256(canonical_json_bytes(cast(Any, document))).hexdigest()}"
    return canonical_json_bytes(cast(Any, payload))


@pytest.mark.parametrize(
    "unsupported_phrase",
    [
        "in the second place",
        "in the last place",
        "on every occasion",
        "in each place and in each case except in the second place",
    ],
)
@pytest.mark.parametrize("legacy_v1", [False, True], ids=["document-v2", "document-v1"])
def test_typed_occurrence_scope_is_instruction_local_through_artifact_and_workqueue(
    unsupported_phrase: str,
    legacy_v1: bool,
) -> None:
    target_xml = b"""\
<act>
  <body>
    <prov id="S32"><label>32</label><heading>Each-place control</heading>
      <prov.body><para><text>old each wording.</text></para></prov.body>
      <notes><history-note id="HN32">
        <amended-provision>Section 32</amended-provision>
        <amending-operation>amended</amending-operation>
        <amending-provision href="A35">section 35</amending-provision>
        <amending-leg>Example Amendment Act 2010</amending-leg>
        Section 32: amended by section 35 of the Example Amendment Act 2010 (2010 No 35).
      </history-note></notes>
    </prov>
    <prov id="S33"><label>33</label><heading>Unsupported occurrence</heading>
      <prov.body><para><text>old first wording.</text></para></prov.body>
      <notes><history-note id="HN33">
        <amended-provision>Section 33</amended-provision>
        <amending-operation>amended</amending-operation>
        <amending-provision href="A35">section 35</amending-provision>
        <amending-leg>Example Amendment Act 2010</amending-leg>
        Section 33: amended by section 35 of the Example Amendment Act 2010 (2010 No 35).
      </history-note></notes>
    </prov>
    <prov id="S35"><label>35</label><heading>Single-occurrence control</heading>
      <prov.body><para><text>Chief Registrar of Electors.</text></para></prov.body>
      <notes><history-note id="HN35">
        <amended-provision>Section 35</amended-provision>
        <amending-operation>amended</amending-operation>
        <amending-provision href="A35">section 35</amending-provision>
        <amending-leg>Example Amendment Act 2010</amending-leg>
        Section 35: amended by section 35 of the Example Amendment Act 2010 (2010 No 35).
      </history-note></notes>
    </prov>
  </body>
</act>
"""
    amendment_xml = f"""\
<act>
  <body>
    <prov id="A35"><label>35</label><heading>Amend</heading>
      <prov.body>
        <subprov><para><text>
          <citation jurisdiction="nz"><extref href="DLM32">Section 32</extref></citation>
          is amended by omitting <amend.in>old each wording</amend.in> in each place where it appears
          and substituting in each case <amend.in>new each wording</amend.in>.
        </text></para></subprov>
        <subprov><para><text>
          <citation jurisdiction="nz"><extref href="DLM33">Section 33</extref></citation>
          is amended by omitting <amend.in>old first wording</amend.in> {unsupported_phrase}
          and substituting <amend.in>new first wording</amend.in>.
        </text></para></subprov>
        <subprov><para><text>
          <citation jurisdiction="nz"><extref href="DLM35">Section 35</extref></citation>
          is amended by omitting <amend.in>Chief Registrar of Electors</amend.in>
          and substituting <amend.in>Electoral Commission</amend.in>.
        </text></para></subprov>
      </prov.body>
    </prov>
  </body>
</act>
""".encode()

    operation_surface = build_operation_surface(
        parse_nz_source_document(target_xml),
        work_id="act_public_2009_13",
        archived_dependency_work_ids=frozenset({"act_public_2010_35"}),
    )
    amendment_document = parse_nz_source_document(amendment_xml, xml_locator="amendment.xml", version_id="v2")
    artifact = NZSourceArtifactV0.from_document(amendment_xml, amendment_document)
    if legacy_v1:
        encoded_artifact = _legacy_v1_artifact_bytes(artifact)
    else:
        encoded_artifact = artifact.to_bytes()
    decoded_artifact = NZSourceArtifactV0.from_bytes(encoded_artifact, source_bytes=amendment_xml)
    payload_surface = build_payload_surface(
        operation_surface,
        dependency_documents={"act_public_2010_35": decoded_artifact.document},
    )
    effect_readiness = build_effect_readiness_surface(operation_surface, payload_surface)
    report = build_instruction_workqueue(operation_surface, payload_surface, effect_readiness)
    by_target = {row.target_address: row for row in report.rows}

    # EACH remains a supported positive on v2. The unsupported scope blocks
    # only section 33; a single instruction in the same <prov> still
    # reaches the candidate the source authorizes.
    if legacy_v1:
        assert all(by_target[target].instruction_subfamily_status == "blocked_typed_amend_in_source_unbound"
                   for target in ("section:32", "section:33", "section:35"))
        assert all(
            by_target[target].instruction_subfamily_rule_id
            == "nz_instruction_semantics_blocked_typed_amend_in_source_unbound"
            for target in ("section:32", "section:33", "section:35")
        )
    else:
        assert by_target["section:32"].instruction_subfamily_status == (
            "candidate_direct_each_place_typed_amend_in_text_substitution"
        )
        assert by_target["section:32"].text_substitution_scope == "inline_text_each_place"
        assert by_target["section:33"].instruction_subfamily_status == (
            "blocked_multiple_occurrence_text_substitution"
        )
        assert by_target["section:35"].instruction_subfamily_status == (
            "candidate_direct_typed_amend_in_text_substitution"
        )
        assert by_target["section:35"].text_substitution_scope == "inline_text_single_occurrence"
        assert by_target["section:35"].old_text == "Chief Registrar of Electors"
        assert by_target["section:35"].new_text == "Electoral Commission"


def test_typed_amend_in_splits_multi_instruction_provision_into_keyed_candidates() -> None:
    # One amending provision (href A35) holds two typed instructions keyed to
    # section 11 and section 12. Each target's history note points at the same
    # href; the workqueue must emit one exact, target-keyed candidate per row
    # instead of a single multiplicity blocker.
    target_xml = b"""\
<act>
  <body>
    <prov id="S11"><label>11</label><heading>Eleven</heading>
      <prov.body><subprov id="S11-4"><label>4</label><para><text>Body of section 11.</text></para></subprov></prov.body>
      <notes>
        <history-note id="HN11">
          <amended-provision>Section 11(4)</amended-provision>
          <amending-operation>amended</amending-operation>
          <amending-provision href="A35">section 5</amending-provision>
          <amending-leg>Example Amendment Act 2010</amending-leg>
          Section 11(4): amended by section 5 of the Example Amendment Act 2010 (2010 No 35).
        </history-note>
      </notes>
    </prov>
    <prov id="S12"><label>12</label><heading>Twelve</heading>
      <prov.body><subprov id="S12-1"><label>1</label><para><text>Body of section 12.</text></para></subprov></prov.body>
      <notes>
        <history-note id="HN12">
          <amended-provision>Section 12(1)</amended-provision>
          <amending-operation>amended</amending-operation>
          <amending-provision href="A35">section 5</amending-provision>
          <amending-leg>Example Amendment Act 2010</amending-leg>
          Section 12(1): amended by section 5 of the Example Amendment Act 2010 (2010 No 35).
        </history-note>
      </notes>
    </prov>
  </body>
</act>
"""
    amendment_xml = b"""\
<act>
  <body>
    <prov id="A35"><label>5</label><heading>Amend</heading>
      <prov.body>
        <subprov><label>1</label><para><text>
          <citation jurisdiction="nz"><extref href="DLM1">Section 11(4)</extref></citation>
          is amended by omitting <amend.in>The Schedule</amend.in> and substituting <amend.in>Schedule 1</amend.in>.
        </text></para></subprov>
        <subprov><label>2</label><para><text>
          <citation jurisdiction="nz"><extref href="DLM2">Section 12(1)</extref></citation>
          is amended by omitting <amend.in>old phrase</amend.in> and substituting <amend.in>new phrase</amend.in>.
        </text></para></subprov>
      </prov.body>
    </prov>
  </body>
</act>
"""
    report = build_instruction_workqueue(*_typed_amend_in_surfaces(target_xml, amendment_xml))
    by_target = {row.target_address: row for row in report.rows}

    s11 = by_target["section:11/subsection:4"]
    assert s11.instruction_subfamily_status == "candidate_direct_typed_amend_in_text_substitution"
    assert s11.instruction_subfamily == "direct_single_text_substitution"
    assert s11.old_text == "The Schedule"
    assert s11.new_text == "Schedule 1"
    assert s11.text_substitution_scope == "inline_text_single_occurrence"

    s12 = by_target["section:12/subsection:1"]
    assert s12.instruction_subfamily_status == "candidate_direct_typed_amend_in_text_substitution"
    assert s12.old_text == "old phrase"
    assert s12.new_text == "new phrase"


@pytest.mark.parametrize("inline_tag", ["citation", "unclassified"])
def test_typed_amend_in_preferred_over_prose_for_exact_payload(inline_tag: str) -> None:
    # The flattened prose for this provision would parse a substitution, but
    # the typed ``<amend.in>`` payload is the authoritative exact text. The
    # emitted candidate must come from the typed elements (here the typed new
    # text differs from a naive prose read, proving the typed path won).
    target_xml = b"""\
<act>
  <body>
    <prov id="S11"><label>11</label><heading>Eleven</heading>
      <prov.body><subprov id="S11-4"><label>4</label><para><text>Body.</text></para></subprov></prov.body>
      <notes>
        <history-note id="HN11">
          <amended-provision>Section 11(4)</amended-provision>
          <amending-operation>amended</amending-operation>
          <amending-provision href="A35">section 5</amending-provision>
          <amending-leg>Example Amendment Act 2010</amending-leg>
          Section 11(4): amended by section 5 of the Example Amendment Act 2010 (2010 No 35).
        </history-note>
      </notes>
    </prov>
  </body>
</act>
"""
    amendment_xml = b"""\
<act>
  <body>
    <prov id="A35"><label>5</label><heading>Amend</heading>
      <prov.body><subprov><para><text>
        <citation jurisdiction="nz"><extref href="DLM1">Section 11(4)</extref></citation>
        is amended by omitting <amend.in>section 18</amend.in>
        and substituting <amend.in>sections 18, <citation jurisdiction="nz">18A, and 18B</citation></amend.in>.
      </text></para></subprov></prov.body>
    </prov>
  </body>
</act>
"""
    if inline_tag == "unclassified":
        amendment_xml = amendment_xml.replace(
            b'<citation jurisdiction="nz">18A, and 18B</citation>',
            b"<unclassified>18A, and 18B</unclassified>",
        )
    report = build_instruction_workqueue(*_typed_amend_in_surfaces(target_xml, amendment_xml))
    row = [r for r in report.rows if r.target_address == "section:11/subsection:4"][0]

    if inline_tag == "unclassified":
        assert row.instruction_subfamily_status == "blocked_typed_amend_in_payload_incomplete"
        assert not row.new_text
        return
    assert "typed_amend_in" in row.instruction_subfamily_rule_id
    assert row.old_text == "section 18"
    # The nested citation text is captured verbatim as part of the new payload.
    assert row.new_text == "sections 18, 18A, and 18B"


def test_typed_amend_in_insert_after_anchor_lowers_to_text_replace() -> None:
    # The matched typed instruction is an insert keyed to an explicit
    # ``<quote.in>`` anchor. It lowers to a single text-replace whose old text is
    # the anchor and whose new text is the anchor followed by the inserted words.
    target_xml = b"""\
<act>
  <body>
    <prov id="S17"><label>17</label><heading>Seventeen</heading>
      <prov.body><subprov id="S17-2"><label>2</label><para><text>A signature is required.</text></para></subprov></prov.body>
      <notes>
        <history-note id="HN17">
          <amended-provision>Section 17(2)</amended-provision>
          <amending-operation>amended</amending-operation>
          <amending-provision href="A35">section 5</amending-provision>
          <amending-leg>Example Amendment Act 2010</amending-leg>
          Section 17(2): amended by section 5 of the Example Amendment Act 2010 (2010 No 35).
        </history-note>
      </notes>
    </prov>
  </body>
</act>
"""
    amendment_xml = b"""\
<act>
  <body>
    <prov id="A35"><label>5</label><heading>Amend</heading>
      <prov.body><subprov><para><text>
        <citation jurisdiction="nz"><extref href="DLM1">Section 17(2)</extref></citation>
        is amended by inserting <amend.in>of a chief executive</amend.in> after <quote.in>required</quote.in>.
      </text></para></subprov></prov.body>
    </prov>
  </body>
</act>
"""
    report = build_instruction_workqueue(*_typed_amend_in_surfaces(target_xml, amendment_xml))
    row = [r for r in report.rows if r.target_address == "section:17/subsection:2"][0]

    assert row.instruction_subfamily_status == "candidate_direct_typed_amend_in_insert"
    assert row.instruction_subfamily == "direct_single_text_substitution"
    assert row.old_text == "required"
    assert row.new_text == "required of a chief executive"


def test_typed_amend_in_omit_only_lowers_to_deletion() -> None:
    # "is amended by omitting <amend.in>X</amend.in>" (single span, no
    # substitution) lowers to a single text-replace whose old text is the
    # omitted span and whose new text is empty (a deletion).
    target_xml = b"""\
<act>
  <body>
    <prov id="S14"><label>14</label><heading>Fourteen</heading>
      <prov.body><subprov id="S14-1"><label>1</label><para><text>A is detained for an unspecified period under this Act.</text></para></subprov></prov.body>
      <notes>
        <history-note id="HN14">
          <amended-provision>Section 14(1)</amended-provision>
          <amending-operation>amended</amending-operation>
          <amending-provision href="A40">section 5</amending-provision>
          <amending-leg>Example Amendment Act 2010</amending-leg>
          Section 14(1): amended by section 5 of the Example Amendment Act 2010 (2010 No 35).
        </history-note>
      </notes>
    </prov>
  </body>
</act>
"""
    amendment_xml = b"""\
<act>
  <body>
    <prov id="A40"><label>5</label><heading>Amend</heading>
      <prov.body><subprov><para><text>
        <citation jurisdiction="nz"><extref href="DLM1">Section 14(1)</extref></citation>
        is amended by omitting <amend.in>for an unspecified period</amend.in>.
      </text></para></subprov></prov.body>
    </prov>
  </body>
</act>
"""
    report = build_instruction_workqueue(*_typed_amend_in_surfaces(target_xml, amendment_xml))
    row = [r for r in report.rows if r.target_address == "section:14/subsection:1"][0]

    assert row.instruction_subfamily_status == "candidate_direct_typed_amend_in_omit_deletion"
    assert row.instruction_subfamily == "direct_single_text_substitution"
    assert row.old_text == "for an unspecified period"
    assert row.new_text == ""


def test_typed_amend_in_insert_before_anchor_lowers_to_text_replace() -> None:
    # An insert-before instruction keyed to an explicit anchor lowers to a
    # text-replace whose new text is the inserted words followed by the anchor.
    target_xml = b"""\
<act>
  <body>
    <prov id="S20"><label>20</label><heading>Twenty</heading>
      <prov.body><subprov id="S20-1"><label>1</label><para><text>The board may appoint a member.</text></para></subprov></prov.body>
      <notes>
        <history-note id="HN20">
          <amended-provision>Section 20(1)</amended-provision>
          <amending-operation>amended</amending-operation>
          <amending-provision href="A41">section 5</amending-provision>
          <amending-leg>Example Amendment Act 2010</amending-leg>
          Section 20(1): amended by section 5 of the Example Amendment Act 2010 (2010 No 35).
        </history-note>
      </notes>
    </prov>
  </body>
</act>
"""
    amendment_xml = b"""\
<act>
  <body>
    <prov id="A41"><label>5</label><heading>Amend</heading>
      <prov.body><subprov><para><text>
        <citation jurisdiction="nz"><extref href="DLM1">Section 20(1)</extref></citation>
        is amended by inserting <amend.in>new</amend.in> before <quote.in>member</quote.in>.
      </text></para></subprov></prov.body>
    </prov>
  </body>
</act>
"""
    report = build_instruction_workqueue(*_typed_amend_in_surfaces(target_xml, amendment_xml))
    row = [r for r in report.rows if r.target_address == "section:20/subsection:1"][0]

    assert row.instruction_subfamily_status == "candidate_direct_typed_amend_in_insert"
    assert row.old_text == "member"
    assert row.new_text == "new member"


def test_typed_amend_in_insert_two_amend_in_no_anchor_stays_residue() -> None:
    # The older two-``<amend.in>`` insert form has no explicit anchor and an
    # unreliable element order; it must surface as a typed not-supported residue,
    # never a guessed insertion.
    target_xml = b"""\
<act>
  <body>
    <prov id="S30"><label>30</label><heading>Thirty</heading>
      <prov.body><subprov id="S30-1"><label>1</label><para><text>A power of dismissing a member.</text></para></subprov></prov.body>
      <notes>
        <history-note id="HN30">
          <amended-provision>Section 30(1)</amended-provision>
          <amending-operation>amended</amending-operation>
          <amending-provision href="A42">section 5</amending-provision>
          <amending-leg>Example Amendment Act 2010</amending-leg>
          Section 30(1): amended by section 5 of the Example Amendment Act 2010 (2010 No 35).
        </history-note>
      </notes>
    </prov>
  </body>
</act>
"""
    amendment_xml = b"""\
<act>
  <body>
    <prov id="A42"><label>5</label><heading>Amend</heading>
      <prov.body><subprov><para><text>
        <citation jurisdiction="nz"><extref href="DLM1">Section 30(1)</extref></citation>
        is amended by inserting <amend.in>or suspending</amend.in> after <amend.in>dismissing</amend.in>.
      </text></para></subprov></prov.body>
    </prov>
  </body>
</act>
"""
    report = build_instruction_workqueue(*_typed_amend_in_surfaces(target_xml, amendment_xml))
    row = [r for r in report.rows if r.target_address == "section:30/subsection:1"][0]

    assert row.instruction_subfamily_status == "blocked_typed_amend_in_insert_anchor_unparsed"
    assert row.instruction_subfamily == ""
    assert row.old_text == ""
    assert row.new_text == ""


def test_typed_amend_in_ambiguous_target_stays_blocker() -> None:
    # Two typed instructions both resolve to section 6 (different definitions
    # inside it, which the citation cannot disambiguate). The workqueue must
    # refuse rather than guess which instruction the row means.
    target_xml = b"""\
<act>
  <body>
    <prov id="S6"><label>6</label><heading>Interpretation</heading>
      <prov.body><subprov id="S6-1"><label>1</label><para><text>Body.</text></para></subprov></prov.body>
      <notes>
        <history-note id="HN6">
          <amended-provision>Section 6</amended-provision>
          <amending-operation>amended</amending-operation>
          <amending-provision href="A35">section 5</amending-provision>
          <amending-leg>Example Amendment Act 2010</amending-leg>
          Section 6: amended by section 5 of the Example Amendment Act 2010 (2010 No 35).
        </history-note>
      </notes>
    </prov>
  </body>
</act>
"""
    amendment_xml = b"""\
<act>
  <body>
    <prov id="A35"><label>5</label><heading>Amend</heading>
      <prov.body>
        <subprov><label>1</label><para><text>
          <citation jurisdiction="nz"><extref href="DLM1">Section 6</extref></citation>
          is amended by omitting <amend.in>alpha</amend.in> and substituting <amend.in>beta</amend.in>.
        </text></para></subprov>
        <subprov><label>2</label><para><text>
          <citation jurisdiction="nz"><extref href="DLM1">Section 6</extref></citation>
          is amended by omitting <amend.in>gamma</amend.in> and substituting <amend.in>delta</amend.in>.
        </text></para></subprov>
      </prov.body>
    </prov>
  </body>
</act>
"""
    report = build_instruction_workqueue(*_typed_amend_in_surfaces(target_xml, amendment_xml))
    row = [r for r in report.rows if r.target_address == "section:6"][0]

    assert row.instruction_subfamily_status == "blocked_typed_amend_in_ambiguous_target"
    assert row.instruction_subfamily == ""


def test_nz_instruction_workqueue_cli_parse_defaults() -> None:
    parser = _build_parser()

    args = parser.parse_args(["nz-corpus", "instruction-workqueue", "--work-id", "act_public_1957_87"])

    assert args.command == "nz-corpus"
    assert args.nz_corpus_command == "instruction-workqueue"
    assert args.db == "data/nz_legislation.farchive"
    assert args.work_id == "act_public_1957_87"
    assert args.limit == 40
    assert args.summary_only is False
    assert args.queue_status == ""
    assert args.instruction_family == ""
    assert args.instruction_shape == ""
    assert args.instruction_subfamily_status == ""
    assert args.instruction_subfamily == ""
    assert args.payload_structural_subfamily_status == ""
    assert args.payload_structural_subfamily == ""
    assert args.candidate_only is False
    assert args.evidence_rows is False
    assert args.evidence_jsonl is None
