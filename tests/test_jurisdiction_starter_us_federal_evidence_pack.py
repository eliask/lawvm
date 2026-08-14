"""U.S. federal dry-run evidence-pack export (offline, synthetic Title 99 window).

Mirrors the NZ evidence-pack test shape: a bounded, no-network window built from
the committed Title 99 fixtures is projected into the shared evidence-row stream,
then the row schema, JSONL round-trip, disposition filtering, and summary counts
are asserted. The pack is a faithful projection of the dry-run kernel: every row's
disposition/rule_id/offending text comes verbatim from
``USDryRunReport``; nothing is recomputed or repaired to the oracle.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any, cast

from lawvm.core.evidence_contracts import (
    validate_corpus_finding_evidence_row,
    validate_corpus_operation_evidence_row,
)
from lawvm.replay_adjudication import CompileAdjudication
from lawvm.tools.cli import _build_parser
from lawvm.tools.report_query import load_report_query_records
from lawvm.us_federal.dry_run import (
    DISPOSITION_LAWVM_WRONG,
    DISPOSITION_MISSING_SOURCE,
    US_DRY_RUN_RESIDUAL_ORACLE_CHANGED_NOT_CLAIMED_RULE_ID,
    US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID,
    USDryRunDuplicateSectionWitness,
    USDryRunHeadingProjection,
    USDryRunIdempotentTextInsertObservation,
    USDryRunInsertAfterUnlabeledTailObservation,
    USDryRunMigrationObservation,
    USDryRunOracleEditorialFinding,
    USDryRunReport,
    USDryRunRefusal,
    USDryRunSourceOccurrence,
    USDryRunSourceOccurrenceStatus,
    USDryRunStructuralProjection,
    USDryRunTargetRecovery,
    USDryRunTextAnchorRecovery,
    build_us_dry_run,
)
from lawvm.us_federal.amendatory import USAmendatoryFinding
from lawvm.us_federal.evidence_pack import (
    USEvidencePackReport,
    build_evidence_pack_report,
    build_single_window_evidence_pack,
    write_evidence_pack_jsonl,
)
from lawvm.us_federal.sunset import US_SUNSET_AMBIGUOUS_RULE_ID, SunsetFinding

FIXTURES = Path(__file__).parent / "fixtures" / "us_federal"
BEFORE_HTM = (FIXTURES / "usc-dryrun-before.htm").read_bytes()
AFTER_HTM = (FIXTURES / "usc-dryrun-after.htm").read_bytes()
PLAW_STRIKE_INSERT = (FIXTURES / "plaw-dryrun-strike-insert.xml").read_bytes()


def _build_report(plaw_blobs: dict[str, bytes] | None = None) -> USDryRunReport:
    return build_us_dry_run(
        before_htm=BEFORE_HTM,
        after_htm=AFTER_HTM,
        plaw_blobs={"PL 99-2": PLAW_STRIKE_INSERT} if plaw_blobs is None else plaw_blobs,
        title=99,
        before_year="2023",
        after_year="2024",
    )


def _plaw_strike(title: int, section: str, struck: str) -> bytes:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<uslm xmlns="http://schemas.gpo.gov/xml/uslm"><meta>'
        "<congress>99</congress><docNumber>3</docNumber>"
        "<approvedDate>2024-01-01</approvedDate></meta><main><section><num>1</num>"
        f'<content><ref href="/us/usc/t{title}/s{section}">Section {section} of title '
        f"{title}, United States Code</ref>, <amendingAction type=\"amend\">is amended</amendingAction>"
        ' by <amendingAction type="delete">striking</amendingAction> '
        f"“<quotedText>{struck}</quotedText>” and "
        '<amendingAction type="insert">inserting</amendingAction> '
        "“<quotedText>X</quotedText>”.</content></section></main></uslm>"
    ).encode("utf-8")


# ---------------------------------------------------------------------------
# Row schema + agreement/missing_source projection
# ---------------------------------------------------------------------------


def test_pack_projects_agreement_and_missing_source_gap_without_replay_claim() -> None:
    pack = build_single_window_evidence_pack(_build_report())
    summary = pack.summary()

    assert summary["replay_claims"] is False
    assert summary["window_count"] == 1
    assert summary["windows"] == ["title99:2023->2024"]
    # The agreeing section 10 -> one operation row; section 30 changed-but-unclaimed
    # -> one missing_source finding row; and the unresolved changed-section
    # mutation-boundary proof -> one blocking finding row.
    assert summary["row_kind_counts"] == {"finding": 2, "operation": 1}
    assert summary["disposition_counts"] == {
        "agreement": 1,
        DISPOSITION_MISSING_SOURCE: 1,
        "mutation_boundary_proof": 1,
    }
    assert summary["title_counts"] == {"99": 3}
    assert summary["rule_id_counts"][US_DRY_RUN_RESIDUAL_ORACLE_CHANGED_NOT_CLAIMED_RULE_ID] == 1

    rows = pack.evidence_rows()
    by_id: dict[str, dict[str, Any]] = {}
    for row in rows:
        row_data = cast(dict[str, Any], row.to_dict())
        row_id = row_data.get("row_id") or row_data.get("finding_id")
        assert isinstance(row_id, str)
        by_id[row_id] = row_data

    # Agreement operation row: pinned address + offending/diff surface present.
    agree = next(r for r in by_id.values() if r.get("evidence_status") == "matched")
    assert agree["frontend_id"] == "us_federal"
    # ``detail`` is frozen on the shared row, so nested lists round-trip as tuples
    # in-memory (and back to lists once JSON-serialized).
    assert [list(seg) for seg in agree["detail"]["address"]] == [["title", "99"], ["section", "10"]]
    assert agree["detail"]["section_key"] == "99:10"
    assert agree["detail"]["window"]["key"] == "title99:2023->2024"
    assert "19-year" in agree["detail"]["materialized_text"]
    assert agree["detail"]["oracle_text"]

    # missing_source finding row carries the cataloged rule id + the address.
    miss = next(r for r in by_id.values() if r.get("finding_id", "").endswith("missing_source"))
    assert miss["rule_id"] == US_DRY_RUN_RESIDUAL_ORACLE_CHANGED_NOT_CLAIMED_RULE_ID
    assert miss["evidence"]["section_key"] == "99:30"
    assert miss["evidence"]["disposition"] == DISPOSITION_MISSING_SOURCE

    boundary = next(
        r for r in by_id.values() if r.get("family") == "mutation_boundary_proof"
    )
    assert boundary["blocking"] is True
    assert boundary["strict_disposition"] == "block"
    assert boundary["evidence"]["status"] == "unresolved"
    assert boundary["evidence"]["unexplained_changed_path_count"] == 1
    assert boundary["evidence"]["detail"]["boundary_proof_status"] == "unresolved"
    assert validate_corpus_finding_evidence_row(boundary) == ()


def test_lawvm_wrong_residual_row_carries_offending_text_verbatim() -> None:
    # Strike "15-year" but insert WRONG replacement; oracle says 19-year.
    report = _build_report({"PL 99-3": _plaw_strike(99, "10", "15-year")})
    pack = build_single_window_evidence_pack(report)
    rows = [cast(dict[str, Any], row.to_dict()) for row in pack.evidence_rows()]

    diverged = next(r for r in rows if r.get("evidence_status") == "diverged")
    assert diverged["detail"]["disposition"] == DISPOSITION_LAWVM_WRONG
    assert diverged["detail"]["rule_id"] == US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID
    # The offending materialized text is OUR op (not repaired to the oracle).
    assert "the X period" in diverged["detail"]["materialized_text"]
    assert "15-year" not in diverged["detail"]["materialized_text"]
    assert "19-year" in diverged["detail"]["oracle_text"]
    assert diverged["detail"]["match_text"] == "15-year"


def test_pack_projects_typed_source_occurrence_without_raw_rescan() -> None:
    report = _build_report()
    row = report.rows[0]
    occurrence = USDryRunSourceOccurrence(
        operation_id=row.op_id,
        source_artifact_id="PLAW-99-2.xml",
        construction_family="us_strike_insert",
        normalized_surface="Section 10 is amended by striking and inserting",
        byte_span=(12, 47),
        quote_hash="sha256:" + "a" * 64,
        status=USDryRunSourceOccurrenceStatus.PROVED,
    )
    report = replace(report, source_occurrences=(occurrence,))

    operation = cast(dict[str, Any], next(
        row.to_dict()
        for row in build_single_window_evidence_pack(report).evidence_rows()
        if row.to_dict().get("evidence_status") == "matched"
    ))
    detail = cast(dict[str, Any], operation["detail"])
    assert detail["source_artifact_id"] == "PLAW-99-2.xml"
    assert detail["source_span"] == "PLAW-99-2.xml#byte:12:47"
    assert detail["source_span_status"] == "proved"
    # The evidence-row wire projection is JSON-shaped (tuples become lists),
    # while the typed occurrence carrier remains tuple-valued in memory.
    assert tuple(detail["source_occurrences"][0]["byte_span"]) == (12, 47)
    assert tuple(detail["source_occurrences"][0]["operation_ids"]) == (row.op_id,)
    assert detail["normalized_surface"] == (
        "Section 10 is amended by striking and inserting"
    )


def test_production_dry_run_carries_operation_source_occurrence_census() -> None:
    report = _build_report()
    assert report.source_occurrences
    assert report.summary()["source_occurrence_count"] == len(
        report.source_occurrences
    )
    assert report.summary()["source_occurrence_proved_count"] + report.summary()[
        "source_occurrence_incomplete_count"
    ] == len(report.source_occurrences)
    serialized = report.to_jsonable()["source_occurrences"]
    assert len(serialized) == len(report.source_occurrences)
    assert all("operation_id" in occurrence for occurrence in serialized)


# ---------------------------------------------------------------------------
# JSONL round-trip + report-query validation
# ---------------------------------------------------------------------------


def test_jsonl_round_trip_validates_as_report_query_rows(tmp_path) -> None:
    pack = build_single_window_evidence_pack(_build_report())
    path = tmp_path / "us_evidence_pack.jsonl"
    count = write_evidence_pack_jsonl(pack, path)

    records = load_report_query_records((path,), validate=True)
    assert count == 3
    assert len(records) == 3
    for record in records:
        assert record.validation_issues == ()
        row = record.evidence_row
        if record.row_kind == "finding":
            assert validate_corpus_finding_evidence_row(row) == ()
        else:
            assert validate_corpus_operation_evidence_row(row) == ()


def test_disposition_filter_scopes_jsonl_to_missing_source(tmp_path) -> None:
    pack = build_single_window_evidence_pack(_build_report())
    path = tmp_path / "us_evidence_pack_missing.jsonl"
    count = write_evidence_pack_jsonl(pack, path, disposition=DISPOSITION_MISSING_SOURCE)

    records = load_report_query_records((path,), validate=True)
    assert count == 1
    assert len(records) == 1
    assert records[0].evidence_row["evidence"]["section_key"] == "99:30"


def test_row_kind_and_rule_id_filters() -> None:
    pack = build_single_window_evidence_pack(_build_report())

    operations = pack.filtered_evidence_rows(row_kind="operation")
    findings = pack.filtered_evidence_rows(row_kind="finding")
    assert len(operations) == 1
    assert len(findings) == 2

    by_rule = pack.filtered_evidence_rows(rule_id=US_DRY_RUN_RESIDUAL_ORACLE_CHANGED_NOT_CLAIMED_RULE_ID)
    assert len(by_rule) == 1
    by_rule_data = cast(dict[str, Any], by_rule[0].to_dict())
    assert by_rule_data["finding_id"].endswith("missing_source")


def test_to_jsonable_truncates_and_reports_filters() -> None:
    pack = build_single_window_evidence_pack(_build_report())
    payload = pack.to_jsonable(row_limit=1)
    assert payload["replay_claims"] is False
    assert payload["filtered_evidence_rows"] == 3
    assert payload["rows_truncated"] is True
    assert payload["rows_omitted"] == 2
    assert len(payload["evidence_rows"]) == 1

    filtered = pack.to_jsonable(disposition=DISPOSITION_MISSING_SOURCE)
    assert filtered["filters"] == {"disposition": DISPOSITION_MISSING_SOURCE}
    assert filtered["filtered_evidence_rows"] == 1
    assert filtered["filtered_summary"]["total_evidence_rows"] == 1


def test_typed_refusal_is_a_finding_row_not_counted_as_agreement() -> None:
    # An off-title op is typed-refused by the kernel; the pack surfaces it as a
    # refusal finding bucketed by family, never miscounted as an agreement.
    report = _build_report({"PL 99-3": _plaw_strike(7, "100", "anything")})
    pack = build_single_window_evidence_pack(report)
    summary = pack.summary()

    assert summary["disposition_counts"].get("refusal", 0) >= 1
    # No agreement was manufactured for the off-title op (no section row at all).
    assert "agreement" not in summary["disposition_counts"]
    refusals = pack.filtered_evidence_rows(row_kind="finding")
    assert any(r.to_dict().get("family") == "refusal" for r in refusals)


def test_fanout_refusal_and_scope_less_lowering_ids_keep_typed_identity() -> None:
    # A source operation can fan out to several targets while retaining its
    # source op_id.  The evidence projection must keep those refused members
    # distinct without introducing a row ordinal; scope-less lowering findings
    # likewise need their source statute in the identity fallback.
    report = replace(
        _build_report(),
        refusals=(
            USDryRunRefusal(
                op_id="fanout-op",
                rule_id="us_refused_target",
                message="target outside proof title",
                target_address="title:7/section:1",
            ),
            USDryRunRefusal(
                op_id="fanout-op",
                rule_id="us_refused_target",
                message="target outside proof title",
                target_address="title:7/section:2",
            ),
        ),
        lowering_findings=(
            USAmendatoryFinding(
                rule_id="us_metadata_scope_conflict",
                message="title metadata conflicts with explicit source title",
                statute_id="PL 99-1",
            ),
            USAmendatoryFinding(
                rule_id="us_metadata_scope_conflict",
                message="title metadata conflicts with explicit source title",
                statute_id="PL 99-2",
            ),
        ),
    )
    rows = build_single_window_evidence_pack(report).evidence_rows()
    refusal_ids = {
        str(row.to_dict()["finding_id"])
        for row in rows
        if row.to_dict().get("family") == "refusal"
        and row.to_dict().get("source_artifact_id") == "fanout-op"
    }
    assert len(refusal_ids) == 2
    assert any("title:7/section:1" in row_id for row_id in refusal_ids)
    assert any("title:7/section:2" in row_id for row_id in refusal_ids)
    lowering_ids = {
        str(row.to_dict()["finding_id"])
        for row in rows
        if row.to_dict().get("family") == "lowering"
        and row.to_dict().get("rule_id") == "us_metadata_scope_conflict"
    }
    assert len(lowering_ids) == 2


def test_ordinary_lowering_finding_is_a_typed_evidence_row() -> None:
    """Lowering residuals remain queryable even without a section materialization row."""
    finding = USAmendatoryFinding(
        rule_id="us_amendatory_unlowered",
        message="synthetic unsupported source form",
        statute_id="PL 99-905",
        instruction_id="i1",
        target_phrase="Section 10 of title 99, United States Code",
        raw_text="Section 10 is amended by an unsupported source form.",
    )
    report = replace(_build_report(), lowering_findings=(finding,))
    pack = build_single_window_evidence_pack(report)

    rows = [
        cast(dict[str, Any], row.to_dict())
        for row in pack.filtered_evidence_rows(rule_id=finding.rule_id)
    ]
    assert len(rows) == 1
    row = rows[0]
    assert row["family"] == "lowering"
    assert row["source_artifact_id"] == "PL 99-905"
    assert row["source_unit_id"] == "i1"
    assert row["evidence"]["target_phrase"] == finding.target_phrase
    assert row["evidence"]["raw_text"] == finding.raw_text
    assert validate_corpus_finding_evidence_row(row) == ()
    assert pack.summary()["total_evidence_rows"] == 4


def test_lowering_finding_identity_distinguishes_reused_instruction_paths() -> None:
    """Distinct typed source witnesses cannot collapse on a reused USLM path."""
    findings = tuple(
        USAmendatoryFinding(
            rule_id="us_amendatory_target_unresolved",
            message="target remains unresolved",
            statute_id="PL 116-260",
            instruction_id="/us/pl/116/260/dEE/tII/s212/b/1",
            raw_text=text,
        )
        for text in ("(1) first source unit", "(1) second source unit")
    )
    rows = build_single_window_evidence_pack(
        replace(_build_report(), lowering_findings=findings)
    ).evidence_rows()
    lowering_ids = {
        str(row.to_dict()["finding_id"])
        for row in rows
        if row.to_dict().get("family") == "lowering"
    }
    assert len(lowering_ids) == 2
    assert all(":witness-" in finding_id for finding_id in lowering_ids)


def test_oracle_editorial_note_finding_is_a_typed_evidence_row() -> None:
    """Bounded OLRC note witnesses remain queryable without an oracle repair."""
    finding = USDryRunOracleEditorialFinding(
        section_key="99:10",
        operation_ids=("op-1",),
        note_head="Probable intent of Congress",
        note_text="The note says the amendment likely intended a substitution.",
    )
    report = replace(_build_report(), oracle_editorial_findings=(finding,))
    pack = build_single_window_evidence_pack(report)

    rows = [
        cast(dict[str, Any], row.to_dict())
        for row in pack.filtered_evidence_rows(rule_id=finding.rule_id)
    ]
    assert len(rows) == 1
    row = rows[0]
    assert row["family"] == "oracle_editorial_projection"
    assert row["source_artifact_id"] == "99:10"
    assert row["source_unit_id"] == "99:10"
    assert list(row["evidence"]["operation_ids"]) == ["op-1"]
    assert row["evidence"]["note_head"] == finding.note_head
    assert row["evidence"]["note_text"] == finding.note_text
    assert row["evidence"]["detail"]["section_key"] == "99:10"
    assert validate_corpus_finding_evidence_row(row) == ()
    assert pack.summary()["total_evidence_rows"] == 4


def test_heading_projection_is_a_typed_evidence_row() -> None:
    """Held-out heading operands remain queryable without body-text mutation."""
    projection = USDryRunHeadingProjection(
        section_key="99:10",
        source_instruction_id="heading-1",
        source_rule_id="us_amendatory_heading_replace_not_section_representable",
        old_text="Old heading",
        new_text="New heading",
        raw_text="Section 10 heading is amended by striking Old heading and inserting New heading.",
    )
    report = replace(_build_report(), heading_projections=(projection,))
    pack = build_single_window_evidence_pack(report)

    rows = [
        cast(dict[str, Any], row.to_dict())
        for row in pack.filtered_evidence_rows(rule_id=projection.source_rule_id)
    ]
    assert len(rows) == 1
    row = rows[0]
    assert row["family"] == "heading_projection"
    assert row["source_artifact_id"] == "heading-1"
    assert row["source_unit_id"] == "99:10"
    assert row["evidence"]["old_text"] == projection.old_text
    assert row["evidence"]["new_text"] == projection.new_text
    assert row["evidence"]["raw_text"] == projection.raw_text
    assert row["evidence"]["detail"]["source_instruction_id"] == "heading-1"
    assert validate_corpus_finding_evidence_row(row) == ()
    assert pack.summary()["total_evidence_rows"] == 4


def test_duplicate_section_witness_is_a_typed_evidence_row() -> None:
    """Duplicate annual-edition candidates remain inspectable in the pack."""
    witness = USDryRunDuplicateSectionWitness(
        section_key="99:10",
        edition_year="2024",
        candidate_text_lengths=(120, 135),
    )
    report = replace(_build_report(), duplicate_section_witnesses=(witness,))
    pack = build_single_window_evidence_pack(report)

    rows = [
        cast(dict[str, Any], row.to_dict())
        for row in pack.filtered_evidence_rows(rule_id=witness.rule_id)
    ]
    assert len(rows) == 1
    row = rows[0]
    assert row["family"] == "source_shape_ambiguity"
    assert row["source_artifact_id"] == "99:10@2024"
    assert row["source_unit_id"] == "99:10"
    assert row["evidence"]["candidate_count"] == 2
    assert list(row["evidence"]["candidate_text_lengths"]) == [120, 135]
    assert row["evidence"]["detail"]["edition_year"] == "2024"
    assert validate_corpus_finding_evidence_row(row) == ()
    assert pack.summary()["total_evidence_rows"] == 4


def test_typed_dry_run_observations_are_evidence_rows() -> None:
    """Recovery and migration witnesses stay queryable without replay authority."""
    target = USDryRunTargetRecovery(
        op_id="recover-1",
        target_address="title:99/section:10/subsection:a",
        target_segments=(("subsection", "a"),),
        resolved_node_segments=(("subsection", "a"),),
    )
    migration = USDryRunMigrationObservation(
        op_id="move-1",
        from_address="title:99/section:10/subsection:a",
        to_address="title:99/section:10/subsection:b",
        state="pending",
        rule_id="us_dry_run_renumber_occupied_destination_pending_crosswalk",
    )
    anchor = USDryRunTextAnchorRecovery(
        op_id="anchor-1",
        target_address="title:99/section:10",
        original_match_text="an article",
        recovered_match_text="a article",
        reason_code="article_variant_a_the_unique",
    )
    idempotent = USDryRunIdempotentTextInsertObservation(
        op_id="insert-1",
        target_address="title:99/section:10",
        anchor_text="before",
        inserted_text="already present",
        direction="after",
    )
    tail = USDryRunInsertAfterUnlabeledTailObservation(
        op_id="tail-1",
        target_address="title:99/section:10",
        anchor_address="title:99/section:10/subsection:a",
        inserted_text="new text",
        preserved_tail="flush text",
    )
    structural = USDryRunStructuralProjection(
        op_id="projection-1",
        target_address="title:99/section:10/subsection:a",
        preserved_prefix="(a) Intro.—",
        payload_marker="Intro.—",
    )
    report = replace(
        _build_report(),
        target_recoveries=(target,),
        migration_observations=(migration,),
        text_anchor_recoveries=(anchor,),
        idempotent_text_insertions=(idempotent,),
        insert_after_tail_observations=(tail,),
        structural_projections=(structural,),
    )
    pack = build_single_window_evidence_pack(report)

    expected = {
        target.family: target,
        migration.family: migration,
        anchor.family: anchor,
        idempotent.family: idempotent,
        tail.family: tail,
        structural.family: structural,
    }
    rows: list[dict[str, Any]] = []
    for evidence_row in pack.filtered_evidence_rows(row_kind="finding"):
        row_data = cast(dict[str, Any], evidence_row.to_dict())
        if row_data.get("family") in expected:
            rows.append(row_data)
    assert {row["family"] for row in rows} == set(expected)
    assert len(rows) == len(expected)
    for row in rows:
        observation = expected[row["family"]]
        assert row["source_artifact_id"] == observation.op_id
        detail = row["evidence"]["detail"]
        assert detail["op_id"] == observation.op_id
        assert detail["family"] == observation.family
        assert detail["rule_id"] == observation.rule_id
        assert validate_corpus_finding_evidence_row(row) == ()
    assert pack.summary()["total_evidence_rows"] == 9


def test_same_moment_adjudication_is_a_blocking_evidence_row() -> None:
    """Cross-act ambiguity remains strict-visible in the evidence pack."""
    finding = CompileAdjudication(
        kind="us_same_moment_cross_act_incompatible_payload_ambiguous",
        message="same-moment payload conflict",
        source_statute="",
        blocking=True,
        phase="apply",
        detail={
            "rule_id": "us_same_moment_cross_act_incompatible_payload_ambiguous",
            "family": "temporal_recovery",
            "phase": "apply",
            "blocking": True,
            "detail": {
                "effective_date": "2024-01-01",
                "affected_target": "title:99/section:10",
                "conflicting_affecting_acts": ("PL 99-100", "PL 99-101"),
                "conflicting_ops": (
                    {"op_id": "PL 99-100#replace-10"},
                    {"op_id": "PL 99-101#replace-10"},
                ),
            },
        },
    )
    report = replace(_build_report(), same_moment_findings=(finding,))
    pack = build_single_window_evidence_pack(report)

    rows = [
        cast(dict[str, Any], row.to_dict())
        for row in pack.filtered_evidence_rows(rule_id=finding.kind)
    ]
    assert len(rows) == 1
    row = rows[0]
    assert row["family"] == finding.kind
    assert row["blocking"] is True
    assert row["strict_disposition"] == "block"
    assert row["source_unit_id"] == "title:99/section:10"
    assert row["evidence"]["window"]["key"] == "title99:2023->2024"
    assert row["evidence"]["detail"]["detail"]["effective_date"] == "2024-01-01"
    assert validate_corpus_finding_evidence_row(row) == ()
    assert pack.summary()["total_evidence_rows"] == 4


def test_ambiguous_sunset_finding_is_a_temporal_evidence_row() -> None:
    """An unproven sunset note remains inspectable rather than disappearing."""
    finding = SunsetFinding(
        title=99,
        section="40",
        rule_id=US_SUNSET_AMBIGUOUS_RULE_ID,
        reason="temporal note does not prove reversion",
        note_head="Effective Date",
        note_text="This temporary provision may cease to have effect.",
        detail={"in_window_sunset_date": "", "reversion_language": True},
    )
    report = replace(_build_report(), sunset_findings=(finding,))
    pack = build_single_window_evidence_pack(report)

    rows = [
        cast(dict[str, Any], row.to_dict())
        for row in pack.filtered_evidence_rows(rule_id=finding.rule_id)
    ]
    assert len(rows) == 1
    row = rows[0]
    assert row["family"] == "temporal_mismatch"
    assert row["source_unit_id"] == "99:40"
    assert row["evidence"]["disposition"] == "sunset_note_unproven"
    assert row["evidence"]["note_text"] == finding.note_text
    assert validate_corpus_finding_evidence_row(row) == ()
    assert pack.summary()["total_evidence_rows"] == 4


def test_multi_window_pack_aggregates_rows() -> None:
    report = _build_report()
    pack = build_evidence_pack_report(window_reports=(report, report))
    assert isinstance(pack, USEvidencePackReport)
    summary = pack.summary()
    assert summary["window_count"] == 2
    # Each window contributes the same 3 rows (1 op + 2 findings).
    assert summary["total_evidence_rows"] == 6
    assert summary["row_kind_counts"] == {"finding": 4, "operation": 2}


# ---------------------------------------------------------------------------
# CLI wiring
# ---------------------------------------------------------------------------


def test_us_evidence_pack_cli_parse_defaults() -> None:
    parser = _build_parser()
    args = parser.parse_args(
        ["us-evidence-pack", "--title", "11", "--before", "2023", "--after", "2024"]
    )
    assert args.command == "us-evidence-pack"
    assert args.title == 11
    assert args.before_year == 2023
    assert args.after_year == 2024
    assert args.bench is False
    assert args.row_kind == ""
    assert args.disposition == ""
    assert args.rule_id == ""
    assert args.limit == 40
    assert args.output_jsonl is None
    assert args.json is False


def test_us_evidence_pack_cli_bench_flag() -> None:
    parser = _build_parser()
    args = parser.parse_args(["us-evidence-pack", "--bench", "--title", "11", "--json"])
    assert args.bench is True
    assert args.title == 11
    assert args.json is True
