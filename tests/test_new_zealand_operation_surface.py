from typing import Any, cast

from lawvm.core.evidence_contracts import (
    validate_corpus_finding_evidence_row,
    validate_corpus_operation_evidence_row,
)
from lawvm.core.target_resolution import TARGET_RECOVERED, TARGET_REJECTED, TargetResolutionCoverage
from lawvm.new_zealand.operation_surface import (
    _finding,
    _target_resolution_evidence,
    build_operation_surface,
    classify_operation_family,
    parse_target_hint,
    write_evidence_jsonl,
)
from lawvm.new_zealand.source_tree import parse_nz_source_document
from lawvm.tools.report_query import load_report_query_records
from lawvm.tools.cli import _build_parser


def _assert_nz_target_resolution_stays_typed_until_nest(
    typed: TargetResolutionCoverage,
    *,
    finding: dict[str, Any],
) -> dict[str, Any]:
    assert type(typed) is TargetResolutionCoverage
    expected_wire = typed.to_diagnostic_detail()
    assert finding["target_resolution"] == expected_wire
    assert finding["target_resolution"]["family"] == "target_resolution"
    return expected_wire


def test_classify_operation_family_normalizes_known_and_unclassified_values() -> None:
    assert classify_operation_family(" editorial changes ") == "editorial change"
    assert classify_operation_family("Sections 1 and 2 brought into force") == "brought into force"
    assert classify_operation_family("repealed") == "repealed"
    assert classify_operation_family("") == "__missing__"
    assert classify_operation_family("full sentence that is not an operation") == "__unclassified__"


def test_classify_operation_family_admits_revoked_synonym_for_repealed() -> None:
    """NZ editorial '<amending-operation>revoked</amending-operation>' is a synonym
    for 'repealed' (both surface in history-note narratives). Downstream consumers
    (effect_readiness, dry_run, instruction_workqueue) dispatch on
    operation_family == 'repealed'; the synonym MUST alias to 'repealed' so the
    real amend verb is not lost to __unclassified__ (AGENTS §1.10 -- distinct
    named diagnostic; a witness verb must never fall to a generic 'unclassified'
    bucket when its surface form is recoverable).

    Witness verified 2026-06-27 on act_public_1955_37 @ 2024-06-05 nz-opw-106:
    'Clause 3(c) : revoked , on 5 June 2024 , by section 209(2) of the
    Whakatōhea Claims Settlement Act 2024 (2024 No 15).'
    """
    assert classify_operation_family("revoked") == "repealed"
    assert classify_operation_family("Revoked") == "repealed"
    assert classify_operation_family("  revoked  ") == "repealed"


def test_parse_target_hint_extracts_bounded_structural_hints() -> None:
    assert parse_target_hint("Section 12(3)").to_jsonable() == {
        "target_hint_status": "parsed",
        "kind": "section",
        "label": "12",
        "subsection": "3",
        "paragraphs": [],
        "facet": "",
        "raw": "Section 12(3)",
        "definition": "",
    }
    assert parse_target_hint("Section 78B(1)\ufeff(a)\ufeff(viii)").to_jsonable()["paragraphs"] == ["a", "viii"]
    assert parse_target_hint("Section 1 heading").to_jsonable()["facet"] == "heading"
    assert parse_target_hint("Schedule 2").to_jsonable()["kind"] == "schedule"
    assert parse_target_hint("Heading").to_jsonable()["target_hint_status"] == "attached_facet"
    assert parse_target_hint("Title").to_jsonable()["target_hint_status"] == "document_facet"
    assert parse_target_hint("").to_jsonable()["target_hint_status"] == "missing"
    assert parse_target_hint("Section 2(1) and (2)").to_jsonable() == {
        "target_hint_status": "compound_target_unparsed",
        "kind": "section",
        "label": "2",
        "subsection": "1",
        "paragraphs": [],
        "facet": "",
        "raw": "Section 2(1) and (2)",
        "definition": "",
    }
    assert parse_target_hint("Sections 1 and 2").to_jsonable()["target_hint_status"] == "compound_target_unparsed"
    # A definition note carries its defined term as a refining segment.
    definition_hint = parse_target_hint("Section 2(1)", defined_term="Commission")
    assert definition_hint.kind == "section"
    assert definition_hint.subsection == "1"
    assert definition_hint.definition == "Commission"
    # A defined term is not carried when a finer paragraph or a facet is present.
    assert parse_target_hint("Section 2(1)(a)", defined_term="Commission").definition == ""
    assert parse_target_hint("Section 2(1) heading", defined_term="Commission").definition == ""


def test_build_operation_surface_extracts_history_witness_rows() -> None:
    xml = b"""\
<act>
  <cover><title>Example Act 2020</title></cover>
  <end>
    <notes>
      <history-note id="HN-doc">
        <amended-provision>Title</amended-provision>
        <amending-operation>repealed</amending-operation>
        <amendment-date>1 January 2025</amendment-date>
        <amending-provision>section 2</amending-provision>
        <amending-leg>Example Amendment Act 2025</amending-leg>
        Title: repealed, on 1 January 2025, by section 2 of the Example Amendment Act 2025 (2025 No 4).
      </history-note>
    </notes>
  </end>
  <body>
    <prov id="S1"><label>1</label><heading>Title</heading>
      <notes>
        <history-note id="HN-prov">
          <amended-provision>Section 1</amended-provision>
          <amending-operation>amended</amending-operation>
        <amendment-date>1 January 2025</amendment-date>
        <amending-provision href="amend-3">section 3</amending-provision>
        <amending-leg>Example Amendment Act 2025</amending-leg>
        Section 1: amended, on 1 January 2025, by section 3 of the Example Amendment Act 2025 (2025 No 4).
      </history-note>
      </notes>
    </prov>
  </body>
</act>
"""

    report = build_operation_surface(
        parse_nz_source_document(xml, xml_locator="xml", version_id="version"),
        work_id="act_public_2020_1",
        archived_dependency_work_ids=frozenset({"act_public_2025_4"}),
    )

    assert report.to_jsonable()["replay_claims"] is False
    assert report.summary()["rows"] == 2
    assert report.summary()["operation_status_counts"] == {"classified": 2}
    assert report.summary()["operation_family_counts"] == {"amended": 1, "repealed": 1}
    assert report.summary()["target_surface_status_counts"] == {
        "attached_structural_node": 1,
        "document_level_facet": 1,
    }
    assert report.summary()["target_hint_status_counts"] == {"document_facet": 1, "parsed": 1}
    assert report.summary()["target_hint_kind_counts"] == {"document": 1, "section": 1}
    assert report.summary()["target_address_status_counts"] == {
        "blocked_document_level_facet": 1,
        "candidate": 1,
    }
    assert report.summary()["dependency_status_counts"] == {"amending_work_resolved_archived": 2}
    assert report.summary()["amending_provision_href_status_counts"] == {
        "missing": 1,
        "present": 1,
    }
    assert report.summary()["lowering_readiness_status_counts"] == {
        "blocked_non_structural_facet": 1,
        "ready_for_amending_act_payload_extraction": 1,
    }
    assert report.summary()["effect_lowering_status"] == "blocked"
    assert "rows" not in report.to_jsonable(summary_only=True)
    limited_json = report.to_jsonable(row_limit=1)
    assert len(limited_json["rows"]) == 1
    assert limited_json["rows_truncated"] is True
    assert limited_json["rows_omitted"] == 1
    evidence_json = report.to_jsonable(row_limit=1, include_evidence_rows=True)
    assert len(evidence_json["evidence"]["operation_rows"]) == 1
    assert [row["rule_id"] for row in evidence_json["evidence"]["finding_rows"]] == [
        "nz_target_address_document_level_facet",
        "nz_lowering_readiness_blocked_non_structural_facet",
    ]
    evidence_rows = report.operation_evidence_rows()
    assert len(evidence_rows) == 2
    assert all(validate_corpus_operation_evidence_row(row.to_dict()) == () for row in evidence_rows)
    evidence_row = evidence_rows[1].to_dict()
    assert evidence_row["evidence_status"] == "unsupported"
    assert evidence_row["finding_ids"] == []
    evidence_detail = cast(dict[str, Any], evidence_row["detail"])
    assert evidence_detail["lowering_readiness_status"] == (
        "ready_for_amending_act_payload_extraction"
    )
    assert report.rows[0].source_path == ("document",)
    assert report.rows[0].source_zone == "end_history"
    assert report.rows[0].target_surface_status == "document_level_facet"
    assert report.rows[0].amending_work_id == "act_public_2025_4"
    assert report.rows[1].source_path == ("prov:1",)
    assert report.rows[1].source_zone == "primary_body"
    assert report.rows[1].attached_node_xml_id == "S1"
    assert report.rows[1].target_hint.kind == "section"
    assert report.rows[1].target_hint.label == "1"
    assert report.rows[1].target_address_candidate.address == "section:1"
    assert report.rows[1].target_address_candidate.target_address_status == "candidate"

    # Per-row derived effect_blocking_rule_id + effect_status (AGENTS §1.10).
    # The legacy constant default was `nz_operation_surface_effect_lowering_
    # not_implemented` for EVERY row -- the per-row derivation now emits a
    # distinct rule_id per readiness bucket so a benchmark reading only
    # effect_blocking_rule_id can attribute WHY lowering blocked without
    # re-reading lowering_readiness_status.
    # row 0: blocked_non_structural_facet (the Title is a document-level
    # facet, NOT a substantive section).
    assert report.rows[0].effect_status == "blocked_non_structural_facet"
    assert report.rows[0].effect_blocking_rule_id == (
        "nz_operation_surface_effect_lowering_non_structural_facet"
    )
    # row 1: ready_for_amending_act_payload_extraction (Section 1 amended --
    # the witness IS ready; the downstream canonical-effect lowering LANE
    # is the unimplemented bit).
    assert report.rows[1].effect_status == "ready_for_lowering"
    assert report.rows[1].effect_blocking_rule_id == (
        "nz_operation_surface_effect_lowering_lane_unimplemented"
    )
    # Work-summary emits per-row distributions so a benchmark can count by
    # rule_id (and by effect_status), not just the legacy dominant-rule_id.
    assert report.summary()["effect_status_counts"] == {
        "blocked_non_structural_facet": 1,
        "ready_for_lowering": 1,
    }
    assert report.summary()["effect_blocking_rule_id_counts"] == {
        "nz_operation_surface_effect_lowering_non_structural_facet": 1,
        "nz_operation_surface_effect_lowering_lane_unimplemented": 1,
    }
    # The legacy `effect_blocking_rule_id` work-summary field kept for back-
    # compat surfaces the DOMINANT rule_id across the work's rows -- on a
    # 2-row fixture with two distinct rule_ids tied at count 1, the
    # dominant pick is stable per-iteration because Counter.most_common
    # breaks ties by insertion order (not by Rule-ID), so this assertion
    # just verifies the dominant-rule_id is one of the two known values
    # rather than the legacy constant default.
    assert report.summary()["effect_blocking_rule_id"] in {
        "nz_operation_surface_effect_lowering_non_structural_facet",
        "nz_operation_surface_effect_lowering_lane_unimplemented",
    }
    assert report.rows[1].amending_provision_hrefs == ("amend-3",)
    assert report.rows[1].lowering_readiness_status == "ready_for_amending_act_payload_extraction"


def test_operation_surface_json_filters_rows_and_related_evidence() -> None:
    xml = b"""\
<act>
  <end>
    <notes>
      <history-note id="HN-doc">
        <amended-provision>Title</amended-provision>
        <amending-operation>repealed</amending-operation>
        <amending-leg>Example Amendment Act 2025</amending-leg>
        Title: repealed, on 1 January 2025, by section 2 of the Example Amendment Act 2025 (2025 No 4).
      </history-note>
    </notes>
  </end>
  <body>
    <prov id="S1"><label>1</label><heading>Target</heading>
      <notes>
        <history-note id="HN-prov">
          <amended-provision>Section 1</amended-provision>
          <amending-operation>amended</amending-operation>
          <amending-provision href="amend-3">section 3</amending-provision>
          <amending-leg>Example Amendment Act 2025</amending-leg>
          Section 1: amended, on 1 January 2025, by section 3 of the Example Amendment Act 2025 (2025 No 4).
        </history-note>
      </notes>
    </prov>
  </body>
</act>
"""
    report = build_operation_surface(
        parse_nz_source_document(xml),
        archived_dependency_work_ids=frozenset({"act_public_2025_4"}),
    )

    payload = report.to_jsonable(
        row_limit=10,
        include_evidence_rows=True,
        target_address_status="blocked_document_level_facet",
    )

    assert payload["summary"]["rows"] == 2
    assert payload["filters"] == {"target_address_status": "blocked_document_level_facet"}
    assert payload["filtered_summary"]["rows"] == 1
    assert payload["filtered_summary"]["findings"] == 2
    assert payload["filtered_summary"]["target_address_status_counts"] == {"blocked_document_level_facet": 1}
    assert len(payload["rows"]) == 1
    assert payload["rows"][0]["target_address_candidate"]["target_address_status"] == "blocked_document_level_facet"
    assert [finding["rule_id"] for finding in payload["findings"]] == [
        "nz_target_address_document_level_facet",
        "nz_lowering_readiness_blocked_non_structural_facet",
    ]
    assert len(payload["evidence"]["operation_rows"]) == 1
    assert [row["rule_id"] for row in payload["evidence"]["finding_rows"]] == [
        "nz_target_address_document_level_facet",
        "nz_lowering_readiness_blocked_non_structural_facet",
    ]
    assert report.filtered_rows(operation_family="amended")[0].target_address_candidate.address == "section:1"


def test_write_evidence_jsonl_emits_report_query_compatible_rows(tmp_path) -> None:
    xml = b"""\
<act>
  <body>
    <prov id="S1"><label>1</label><heading>Title</heading>
      <notes>
        <history-note id="HN-missing">Section 1: changed without structured operation.</history-note>
      </notes>
    </prov>
  </body>
</act>
"""
    report = build_operation_surface(parse_nz_source_document(xml, version_id="version"), work_id="act_public_2020_1")
    path = tmp_path / "nz_operation_evidence.jsonl"

    count = write_evidence_jsonl(report, path)
    records = load_report_query_records((path,), validate=True)

    assert count == 4
    assert len(records) == 4
    assert all(record.validation_issues == () for record in records)
    assert {record.row_kind for record in records} == {"finding", "operation"}


def test_build_operation_surface_emits_findings_for_missing_or_unclassified_operations() -> None:
    xml = b"""\
<act>
  <body>
    <prov id="S1"><label>1</label><heading>Title</heading>
      <notes>
        <history-note id="HN-missing">Section 1: changed without structured operation.</history-note>
        <history-note id="HN-unclassified"><amending-operation>bespoke operation prose</amending-operation></history-note>
      </notes>
    </prov>
  </body>
</act>
"""

    report = build_operation_surface(parse_nz_source_document(xml))

    assert report.summary()["operation_status_counts"] == {"missing": 1, "unclassified": 1}
    assert report.summary()["target_hint_status_counts"] == {"missing": 2}
    assert report.summary()["target_address_status_counts"] == {"blocked_target_hint_missing": 2}
    assert report.summary()["lowering_readiness_status_counts"] == {
        "blocked_operation_missing": 1,
        "blocked_operation_unclassified": 1,
    }
    assert [finding["rule_id"] for finding in report.findings] == [
        "nz_operation_surface_missing",
        "nz_target_address_hint_missing",
        "nz_lowering_readiness_blocked_operation_missing",
        "nz_operation_surface_unclassified",
        "nz_target_address_hint_missing",
        "nz_lowering_readiness_blocked_operation_unclassified",
    ]
    assert all(finding["blocking"] is True for finding in report.findings)
    finding_rows = report.finding_evidence_rows()
    assert len(finding_rows) == 6
    assert all(validate_corpus_finding_evidence_row(row.to_dict()) == () for row in finding_rows)
    assert report.operation_evidence_rows()[0].to_dict()["finding_ids"] == [
        "nz-opw-1:nz_operation_surface_missing",
        "nz-opw-1:nz_target_address_hint_missing",
        "nz-opw-1:nz_lowering_readiness_blocked_operation_missing",
    ]


def test_build_operation_surface_records_duplicate_target_and_unarchived_dependency() -> None:
    xml = b"""\
<act>
  <body>
    <prov id="S1"><label>1</label><heading>First duplicate</heading>
      <notes>
        <history-note id="HN1">
          <amended-provision>Section 1</amended-provision>
          <amending-operation>amended</amending-operation>
          Section 1: amended by section 3 of the Example Amendment Act 2025 (2025 No 4).
        </history-note>
      </notes>
    </prov>
    <prov id="S1B"><label>1</label><heading>Second duplicate</heading></prov>
  </body>
</act>
"""

    report = build_operation_surface(parse_nz_source_document(xml), archived_dependency_work_ids=frozenset())

    assert report.rows[0].target_surface_status == "duplicate_source_path"
    assert report.rows[0].target_address_candidate.target_address_status == "blocked_duplicate_source_path"
    assert report.rows[0].dependency_status == "amending_work_resolved_unarchived"
    assert report.rows[0].lowering_readiness_status == "blocked_amending_work_resolved_unarchived"
    assert [finding["rule_id"] for finding in report.findings] == [
        "nz_target_address_duplicate_source_path",
        "nz_history_note_dependency_unarchived",
        "nz_lowering_readiness_blocked_amending_work_resolved_unarchived",
    ]
    assert report.findings[0]["target_resolution"]["target_resolution_status"] == "rejected"
    assert report.findings[0]["target_resolution"]["source_target"] == "Section 1"
    assert report.findings[0]["target_resolution"]["jurisdiction_status"] == "blocked_duplicate_source_path"
    assert report.findings[0]["target_resolution"]["strict_disposition"] == "block"
    assert report.findings[1]["blocking"] is False


def test_build_operation_surface_classifies_compound_target_without_resolving() -> None:
    xml = b"""\
<act>
  <body>
    <prov id="S2"><label>2</label><heading>Target</heading>
      <notes>
        <history-note id="HN1">
          <amended-provision>Section 2(1) and (2)</amended-provision>
          <amending-operation>amended</amending-operation>
          <amending-provision href="A3">section 3</amending-provision>
          <amending-leg>Example Amendment Act 2025</amending-leg>
          Section 2(1) and (2): amended by section 3 of the Example Amendment Act 2025 (2025 No 4).
        </history-note>
      </notes>
    </prov>
  </body>
</act>
"""

    report = build_operation_surface(
        parse_nz_source_document(xml),
        archived_dependency_work_ids=frozenset({"act_public_2025_4"}),
    )

    assert report.summary()["target_hint_status_counts"] == {"compound_target_unparsed": 1}
    assert report.summary()["target_address_status_counts"] == {
        "blocked_target_hint_compound_target_unparsed": 1,
    }
    assert report.rows[0].target_hint.kind == "section"
    assert report.rows[0].target_hint.label == "2"
    assert report.rows[0].target_hint.subsection == "1"
    assert report.rows[0].target_address_candidate.address == ""
    assert report.rows[0].target_address_candidate.blocking_rule_id == (
        "nz_target_address_hint_compound_target_unparsed"
    )
    assert report.rows[0].lowering_readiness_status == "blocked_target_hint_compound_target_unparsed"
    assert [finding["rule_id"] for finding in report.findings] == [
        "nz_target_address_hint_compound_target_unparsed",
        "nz_lowering_readiness_blocked_target_hint_compound_target_unparsed",
    ]
    assert all(finding["blocking"] is True for finding in report.findings)


def test_build_operation_surface_classifies_same_label_rebirth_duplicate_without_resolving() -> None:
    xml = b"""\
<act>
  <schedule.group>
    <schedule id="SCH1-old" deletion-status="repealed"><label>1</label><heading>Old schedule</heading>
      <notes>
        <history-note id="HN1">
          <amended-provision>Schedule 1</amended-provision>
          <amending-operation>repealed</amending-operation>
          Schedule 1: repealed by section 3 of the Example Amendment Act 2025 (2025 No 4).
        </history-note>
      </notes>
    </schedule>
    <schedule id="SCH1-new"><label>1</label><heading>New schedule</heading></schedule>
  </schedule.group>
</act>
"""

    report = build_operation_surface(
        parse_nz_source_document(xml),
        archived_dependency_work_ids=frozenset({"act_public_2025_4"}),
    )

    assert report.rows[0].target_surface_status == "same_label_rebirth_duplicate"
    assert report.rows[0].target_address_candidate.target_address_status == "blocked_same_label_rebirth_duplicate"
    assert report.rows[0].lowering_readiness_status == "blocked_same_label_rebirth_duplicate"
    assert [finding["rule_id"] for finding in report.findings] == [
        "nz_target_address_same_label_rebirth_duplicate",
        "nz_lowering_readiness_blocked_same_label_rebirth_duplicate",
    ]
    assert all(finding["blocking"] is True for finding in report.findings)


def test_target_resolution_evidence_stays_typed_until_nest() -> None:
    xml = b"""\
<act>
  <body>
    <prov id="S1"><label>1</label><heading>Live title</heading>
      <notes>
        <history-note id="HN1">
          <amended-provision>Section 1</amended-provision>
          <amending-operation>repealed</amending-operation>
          Section 1: repealed by section 3 of the Example Amendment Act 2025 (2025 No 4).
        </history-note>
      </notes>
    </prov>
  </body>
  <end>
    <skeletons>
      <skeleton.act>
        <skeleton.act.body>
          <prov id="SK1"><label>1</label><heading>Historical title</heading></prov>
        </skeleton.act.body>
      </skeleton.act>
    </skeletons>
  </end>
</act>
"""
    report = build_operation_surface(
        parse_nz_source_document(xml),
        archived_dependency_work_ids=frozenset({"act_public_2025_4"}),
    )
    rule_id = "nz_target_address_skeleton_duplicate_resolved"
    reason = "source path duplicate is caused by non-current end skeleton nodes; primary node target kept"
    coverage = _target_resolution_evidence(
        report.rows[0],
        rule_id=rule_id,
        phase="P6",
        reason=reason,
        resolution_status=TARGET_RECOVERED,
        blocking=False,
        scope_confidence="explicit_source",
        candidate_reason="primary_non_skeleton_source_node",
    )
    nest = _assert_nz_target_resolution_stays_typed_until_nest(
        coverage,
        finding=report.findings[0],
    )
    assert nest["target_resolution_status"] == "recovered"
    assert nest["selected_target"] == "section:1"
    assert nest["scope_confidence"] == "explicit_source"

    production_finding = _finding(
        rule_id=rule_id,
        phase="P6",
        family="target_resolution_recovery",
        reason=reason,
        row_id=report.rows[0].row_id,
        source_xml_id=report.rows[0].source_xml_id,
        blocking=False,
        detail={
            "target_resolution": coverage.to_diagnostic_detail(),
        },
    )
    assert production_finding["target_resolution"] == nest


def test_target_resolution_evidence_rejected_stays_typed_until_nest() -> None:
    xml = b"""\
<act>
  <body>
    <part id="P2"><label>2</label><heading>Live part</heading>
      <prov id="S22"><label>22</label><heading>Live section</heading>
        <notes>
          <history-note id="HN1">
            <amended-provision>Section 22(1) first proviso</amended-provision>
            <amending-operation>repealed</amending-operation>
            Section 22(1) first proviso: repealed by section 3 of the Example Amendment Act 2025 (2025 No 4).
          </history-note>
        </notes>
      </prov>
    </part>
  </body>
  <end>
    <skeletons>
      <skeleton.act>
        <skeleton.act.body>
          <part id="SP2"><label>2</label><heading>Historical part</heading>
            <prov id="SS22"><label>22</label><heading>Historical section</heading></prov>
          </part>
        </skeleton.act.body>
      </skeleton.act>
    </skeletons>
  </end>
</act>
"""
    report = build_operation_surface(
        parse_nz_source_document(xml),
        archived_dependency_work_ids=frozenset({"act_public_2025_4"}),
    )
    row = report.rows[0]
    rule_id = "nz_target_address_hint_unparsed"
    reason = "target address candidate is blocked_target_hint_unparsed"
    coverage = _target_resolution_evidence(
        row,
        rule_id=rule_id,
        phase="P6",
        reason=reason,
        resolution_status=TARGET_REJECTED,
        blocking=True,
        scope_confidence="",
    )
    nest = _assert_nz_target_resolution_stays_typed_until_nest(
        coverage,
        finding=report.findings[0],
    )
    assert nest["target_resolution_status"] == "rejected"
    assert "selected_target" not in nest

    production_finding = _finding(
        rule_id=rule_id,
        phase="P6",
        family="target_address_candidate",
        reason=reason,
        row_id=row.row_id,
        source_xml_id=row.source_xml_id,
        blocking=True,
        detail={
            "target_resolution": coverage.to_diagnostic_detail(),
        },
    )
    assert production_finding["target_resolution"] == nest


def test_build_operation_surface_resolves_end_skeleton_duplicates_with_named_observation() -> None:
    xml = b"""\
<act>
  <body>
    <prov id="S1"><label>1</label><heading>Live title</heading>
      <notes>
        <history-note id="HN1">
          <amended-provision>Section 1</amended-provision>
          <amending-operation>repealed</amending-operation>
          Section 1: repealed by section 3 of the Example Amendment Act 2025 (2025 No 4).
        </history-note>
      </notes>
    </prov>
  </body>
  <end>
    <skeletons>
      <skeleton.act>
        <skeleton.act.body>
          <prov id="SK1"><label>1</label><heading>Historical title</heading></prov>
        </skeleton.act.body>
      </skeleton.act>
    </skeletons>
  </end>
</act>
"""

    report = build_operation_surface(
        parse_nz_source_document(xml),
        archived_dependency_work_ids=frozenset({"act_public_2025_4"}),
    )

    assert report.summary()["target_surface_status_counts"] == {"skeleton_duplicate_resolved": 1}
    assert report.summary()["target_address_status_counts"] == {"candidate": 1}
    assert report.summary()["lowering_readiness_status_counts"] == {
        "ready_for_amending_act_payload_extraction": 1,
    }
    assert report.rows[0].target_surface_status == "skeleton_duplicate_resolved"
    assert report.rows[0].target_address_candidate.address == "section:1"
    assert [finding["rule_id"] for finding in report.findings] == [
        "nz_target_address_skeleton_duplicate_resolved",
    ]
    assert report.findings[0]["blocking"] is False
    assert report.findings[0]["target_resolution"] == {
        "rule_id": "nz_target_address_skeleton_duplicate_resolved",
        "family": "target_resolution",
        "phase": "P6",
        "reason": "source path duplicate is caused by non-current end skeleton nodes; primary node target kept",
        "blocking": False,
        "strict_disposition": "warn",
        "quirks_disposition": "warn",
        "target_resolution_status": "recovered",
        "source_target": "Section 1",
        "candidate_count": 1,
        "target_candidates": (
            {
                "target": "section:1",
                "reason": "primary_non_skeleton_source_node",
                "source_path": ("prov:1",),
                "target_address_status": "candidate",
            },
        ),
        "selected_target": "section:1",
        "selected_target_differs_from_source": True,
        "scope_confidence": "explicit_source",
        "jurisdiction_status": "candidate",
        "target_surface_status": "skeleton_duplicate_resolved",
        "target_hint_status": "parsed",
        "target_hint_kind": "section",
        "source_path": ("prov:1",),
        "source_xml_path": "/act/body/prov/notes/history-note",
    }
    assert report.operation_evidence_rows()[0].to_dict()["finding_ids"] == [
        "nz-opw-1:nz_target_address_skeleton_duplicate_resolved",
    ]


def test_build_operation_surface_does_not_recover_skeleton_duplicate_without_address() -> None:
    xml = b"""\
<act>
  <body>
    <part id="P2"><label>2</label><heading>Live part</heading>
      <prov id="S22"><label>22</label><heading>Live section</heading>
        <notes>
          <history-note id="HN1">
            <amended-provision>Section 22(1) first proviso</amended-provision>
            <amending-operation>repealed</amending-operation>
            Section 22(1) first proviso: repealed by section 3 of the Example Amendment Act 2025 (2025 No 4).
          </history-note>
        </notes>
      </prov>
    </part>
  </body>
  <end>
    <skeletons>
      <skeleton.act>
        <skeleton.act.body>
          <part id="SP2"><label>2</label><heading>Historical part</heading>
            <prov id="SS22"><label>22</label><heading>Historical section</heading></prov>
          </part>
        </skeleton.act.body>
      </skeleton.act>
    </skeletons>
  </end>
</act>
"""

    report = build_operation_surface(
        parse_nz_source_document(xml),
        archived_dependency_work_ids=frozenset({"act_public_2025_4"}),
    )

    assert report.summary()["target_surface_status_counts"] == {"skeleton_duplicate_resolved": 1}
    assert report.summary()["target_address_status_counts"] == {"blocked_target_hint_unparsed": 1}
    assert [finding["rule_id"] for finding in report.findings] == [
        "nz_target_address_hint_unparsed",
        "nz_lowering_readiness_blocked_target_hint_unparsed",
    ]
    assert report.findings[0]["target_resolution"]["target_resolution_status"] == "rejected"
    assert "selected_target" not in report.findings[0]["target_resolution"]


def test_build_operation_surface_resolves_attached_heading_from_context_with_named_observation() -> None:
    xml = b"""\
<act>
  <body>
    <part id="P1"><label>1</label><heading>Live part</heading>
      <notes>
        <history-note id="HN1">
          <amended-provision>Heading</amended-provision>
          <amending-operation>replaced</amending-operation>
          Heading: replaced by section 3 of the Example Amendment Act 2025 (2025 No 4).
        </history-note>
      </notes>
    </part>
  </body>
</act>
"""

    report = build_operation_surface(
        parse_nz_source_document(xml),
        archived_dependency_work_ids=frozenset({"act_public_2025_4"}),
    )

    assert report.summary()["target_hint_status_counts"] == {"attached_facet": 1}
    assert report.summary()["target_address_status_counts"] == {"candidate": 1}
    assert report.summary()["lowering_readiness_status_counts"] == {
        "ready_for_amending_act_payload_extraction": 1,
    }
    assert report.rows[0].target_address_candidate.address == "part:1/heading"
    assert [finding["rule_id"] for finding in report.findings] == [
        "nz_target_address_attached_heading_from_context",
    ]
    assert report.findings[0]["blocking"] is False
    assert report.findings[0]["target_resolution"]["target_resolution_status"] == "recovered"
    assert report.findings[0]["target_resolution"]["source_target"] == "Heading"
    assert report.findings[0]["target_resolution"]["selected_target"] == "part:1/heading"
    assert report.findings[0]["target_resolution"]["scope_confidence"] == "explicit_source_with_context"
    assert report.operation_evidence_rows()[0].to_dict()["finding_ids"] == [
        "nz-opw-1:nz_target_address_attached_heading_from_context",
    ]


def test_nz_operation_surface_cli_parse_defaults() -> None:
    parser = _build_parser()

    args = parser.parse_args(["nz-corpus", "operation-surface", "--work-id", "act_public_1957_87"])

    assert args.command == "nz-corpus"
    assert args.nz_corpus_command == "operation-surface"
    assert args.db == "data/nz_legislation.farchive"
    assert args.work_id == "act_public_1957_87"
    assert args.summary_only is False
    assert args.operation_family == ""
    assert args.target_address_status == ""
    assert args.dependency_status == ""
    assert args.lowering_readiness_status == ""
    assert args.target_hint_status == ""
    assert args.evidence_rows is False
    assert args.evidence_jsonl is None


def test_legacy_history_note_verb_recovery_two_amended_provision_shape_emits_finding() -> None:
    """When the editorial-consolidation XML reuses ``<amended-provision>`` for
    the OPERATION VERB (Shape A: a SECOND ``<amended-provision>`` element),
    the recognise-and-classify path MUST recover the verb and emit a non-
    blocking evidence finding so downstream consumers can attribute why the
    op_family was classified from a non-canonical XML element (AGENTS §2.1
    heuristics-that-affect-op-filtering discipline + AGENTS §1.10 distinct
    named diagnostic).

    Witness verified 2026-06-27 on act_public_1956_47 nz-opw-244:

        <history-note id="DLM446393">
          <amended-provision>Section 19I(1)</amended-provision>:
          <amended-provision>amended</amended-provision>, on
          <amendment-date>2 October 2001</amendment-date>, by
          <amending-provision href="...">section 21</amending-provision> of the
          <amending-leg>Government Superannuation Fund Amendment Act 2001</amending-leg>
          (2001 No 47).
        </history-note>

    Before the fix the row fell to op_family=__missing__ with
    operation_text='' and lowering_readiness_status=blocked_operation_missing
    (effect_blocking_rule_id=
    nz_operation_surface_effect_lowering_operation_missing on the per-row
    derivation landed 2026-06-27).
    """
    from lawvm.new_zealand.operation_surface import build_operation_surface
    from lawvm.new_zealand.source_tree import parse_nz_source_document

    xml = b"""\
<act>
  <cover><title>Example Act 2001</title></cover>
  <body>
    <prov id="S19I"><label>19I</label><heading>Heading</heading>
      <notes><history>
        <history-note id="DLM446393"><amended-provision>Section 19I(1)</amended-provision>: <amended-provision>amended</amended-provision>, on <amendment-date>2 October 2001</amendment-date>, by <amending-provision href="amend-21">section 21</amending-provision> of the <amending-leg>Example Amendment Act 2001</amending-leg> (2001 No 47).</history-note>
      </history></notes>
    </prov>
  </body>
</act>
"""
    report = build_operation_surface(
        parse_nz_source_document(xml, xml_locator="xml", version_id="version"),
        work_id="act_public_2001_47",
        archived_dependency_work_ids=frozenset({"act_public_2001_47"}),
    )
    assert report.summary()["rows"] == 1
    assert report.summary()["operation_family_counts"] == {"amended": 1}
    assert report.rows[0].operation_family == "amended"
    assert report.rows[0].lowering_readiness_status == (
        "ready_for_amending_act_payload_extraction"
    )
    # The recovery is observable on effect_blocking_rule_id (lane_unimplemented
    # rather than operation_missing):
    assert report.rows[0].effect_blocking_rule_id == (
        "nz_operation_surface_effect_lowering_lane_unimplemented"
    )
    # And via the non-blocking evidence finding (AGENTS §2.1 spec-ledger parity):
    finding_rule_ids = {f["rule_id"] for f in report.findings}
    assert (
        "nz_source_history_note_legacy_amended_provision_verb_recovery"
        in finding_rule_ids
    ), f"expected legacy recovery finding, got {finding_rule_ids}"


def test_legacy_history_note_verb_recovery_amending_instruction_shape_emits_finding() -> None:
    """When the editorial-consolidation XML carries the operation verb in a
    non-standard ``<amending-instruction>`` element (Shape B, 1 row on
    act_public_1871_24 @ 1980-04-01):

        <history-note id="DLM128960">
          The words <quote.in>High Court</quote.in> were
          <amending-instruction>substituted</amending-instruction>, as from
          <amendment-date>1 April 1980</amendment-date>, ...
        </history-note>

    Same recovery discipline as Shape A: op_family classified from the
    recovered verb + non-blocking evidence finding emitted.
    """
    from lawvm.new_zealand.operation_surface import build_operation_surface
    from lawvm.new_zealand.source_tree import parse_nz_source_document

    xml = b"""\
<act>
  <cover><title>Example Act 1879</title></cover>
  <body>
    <prov id="S1"><label>1</label><heading>Heading</heading>
      <prov.body><para><text>Body.</text></para></prov.body>
      <notes><history>
        <history-note id="DLM128960">The words <quote.in>High Court</quote.in> were <amending-instruction>substituted</amending-instruction>, as from <amendment-date>1 April 1980</amendment-date>, by <amending-provision href="amend-12">section 12</amending-provision> of the <amending-leg>Judicature Amendment Act 1979</amending-leg> (1979 No 124).</history-note>
      </history></notes>
    </prov>
  </body>
</act>
"""
    report = build_operation_surface(
        parse_nz_source_document(xml, xml_locator="xml", version_id="version"),
        work_id="act_public_1979_124",
        archived_dependency_work_ids=frozenset({"act_public_1979_124"}),
    )
    assert report.summary()["operation_family_counts"] == {"substituted": 1}
    assert report.rows[0].operation_family == "substituted"
    finding_rule_ids = {f["rule_id"] for f in report.findings}
    assert (
        "nz_source_history_note_legacy_amending_instruction_verb_recovery"
        in finding_rule_ids
    ), f"expected legacy recovery finding, got {finding_rule_ids}"


def test_canonical_amending_operation_does_not_emit_legacy_recovery_finding() -> None:
    """Negative test: the canonical ``<amending-operation>`` element path
    MUST NOT trigger the legacy-verb-recovery finding (AGENTS §2.9 negative
    test -- the rule fires only when the canonical element is absent).

    Synthetic XML mirrors the modern (post-XML-standardisation) shape with
    explicit ``<amending-operation>`` element. The recovery path is silent
    and the op_family classification comes from the canonical element.
    """
    from lawvm.new_zealand.operation_surface import build_operation_surface
    from lawvm.new_zealand.source_tree import parse_nz_source_document

    xml = b"""\
<act>
  <cover><title>Example Act 2020</title></cover>
  <body>
    <prov id="S1"><label>1</label><heading>Heading</heading>
      <notes><history>
        <history-note id="HN-canonical"><amended-provision>Section 1</amended-provision>: <amending-operation>amended</amending-operation>, on <amendment-date>1 January 2025</amendment-date>, by <amending-provision href="amend-3">section 3</amending-provision> of the <amending-leg>Example Amendment Act 2025</amending-leg> (2025 No 4).</history-note>
      </history></notes>
    </prov>
  </body>
</act>
"""
    report = build_operation_surface(
        parse_nz_source_document(xml, xml_locator="xml", version_id="version"),
        work_id="act_public_2025_4",
        archived_dependency_work_ids=frozenset({"act_public_2025_4"}),
    )
    assert report.summary()["operation_family_counts"] == {"amended": 1}
    finding_rule_ids = {f["rule_id"] for f in report.findings}
    assert (
        "nz_source_history_note_legacy_amended_provision_verb_recovery"
        not in finding_rule_ids
    ), (
        f"the canonical <amending-operation> element path MUST NOT emit a "
        f"legacy-recovery finding; got {finding_rule_ids}"
    )
    assert (
        "nz_source_history_note_legacy_amending_instruction_verb_recovery"
        not in finding_rule_ids
    )
