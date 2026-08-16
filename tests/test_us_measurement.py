from __future__ import annotations

from pathlib import Path
from typing import Any, cast

import pytest

from lawvm.core.ir import IRNode, LegalAddress, LegalOperation
from lawvm.core.provenance import OperationSource, SourceAnchor
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.evidence_contracts import (
    CorpusFindingEvidenceRow,
    CorpusOperationEvidenceRow,
    CorpusRowStatus,
)
from lawvm.core.quirks_disposition import QuirksDisposition
from lawvm.us_federal.bench import BenchReport, BenchWindow, WindowResult, WindowStatus
from lawvm.us_federal.dry_run import build_us_dry_run_source_occurrences
from lawvm.us_federal.evidence_pack import USEvidencePackReport
from lawvm.us_federal.measurement import (
    MEASUREMENT_DUPLICATE_ROW_RULE_ID,
    MEASUREMENT_PARITY_RULE_ID,
    MEASUREMENT_MERGE_RULE_ID,
    MEASUREMENT_WINDOW_SLICE_RULE_ID,
    MeasurementWindowSelection,
    SourceOccurrenceStatus,
    build_measurement_account,
    corpus_digest,
    load_measurement_account,
    main,
    merge_measurement_accounts,
    measurement_row_from_evidence,
    project_compact,
    select_measurement_windows,
    verify_measurement_artifacts,
    verify_compact_full_parity,
    write_measurement_artifacts,
)
from lawvm.us_federal.source_account import (
    USSourceRequest,
    USSourceRole,
    build_source_account,
)


def _window() -> BenchWindow:
    return BenchWindow(
        title=10,
        before_year=2020,
        after_year=2022,
        include=True,
        window_law_count=1,
        prior_edition_years=(),
        note="synthetic",
    )


def _operation() -> CorpusOperationEvidenceRow:
    return CorpusOperationEvidenceRow(
        row_id="row-1",
        frontend_id="us_federal",
        source_artifact_id="PLAW-118publ5.xml",
        source_unit_id="10:1",
        source_locator="title10:2020->2022",
        effect_family="replace",
        canonical_family="replace",
        evidence_status=CorpusRowStatus.MATCHED,
        strict_disposition="warn",
        quirks_disposition=QuirksDisposition.RECORD_RESIDUAL_WITHOUT_REPAIRING_TO_ORACLE,
        detail=cast(Any, {
            "window": {"key": "title10:2020->2022", "title": 10},
            "section_key": "10:1",
            "disposition": "agreement",
            "oracle_changed": True,
            "match_text": "old text",
            "replacement": "new text",
            "source_span": "plaw:118-5#section-2/quote-1",
        }),
    )


def _finding() -> CorpusFindingEvidenceRow:
    return CorpusFindingEvidenceRow(
        finding_id="finding-1",
        frontend_id="us_federal",
        family="source_footing_gap",
        rule_id="us_missing_source",
        phase="dry_run",
        message="source unavailable",
        source_artifact_id="PLAW-118publ6.xml",
        source_unit_id="10:2",
        strict_disposition="warn",
        quirks_disposition=QuirksDisposition.RECORD_RESIDUAL_WITHOUT_REPAIRING_TO_ORACLE,
        evidence=cast(Any, {
            "window": {"key": "title10:2020->2022", "title": 10},
            "section_key": "10:2",
            "disposition": "missing_source",
            "oracle_changed": True,
        }),
    )


def test_source_occurrence_is_content_addressed_and_span_status_is_explicit() -> None:
    operation = measurement_row_from_evidence(_operation())
    finding = measurement_row_from_evidence(_finding())
    assert operation.source_occurrence_status is SourceOccurrenceStatus.PROVED
    assert finding.source_occurrence_status is SourceOccurrenceStatus.INCOMPLETE
    assert operation.source_occurrence_key.startswith("sha256:")
    assert operation.source_occurrence_key == operation.source_occurrence.key
    assert operation.row_id != finding.row_id


def test_source_occurrence_census_merges_fanout_by_proved_span() -> None:
    source = OperationSource(
        statute_id="PL 116-54",
        raw_text="one source clause",
        source_anchor=SourceAnchor(
            source_artifact_id="PL 116-54",
            byte_offset=20,
            byte_len=18,
            quote_hash="sha256:" + "a" * 64,
        ),
    )

    def operation(op_id: str, section: str) -> LegalOperation:
        return LegalOperation(
            op_id=op_id,
            sequence=1,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("title", "11"), ("section", section))),
            payload=IRNode(kind=IRNodeKind.SECTION, label=section, text="payload"),
            source=source,
        )

    occurrences = build_us_dry_run_source_occurrences(
        (operation("fanout-a", "1181"), operation("fanout-b", "1182"))
    )
    assert len(occurrences) == 1
    assert occurrences[0].operation_ids == ("fanout-a", "fanout-b")
    assert occurrences[0].operation_id == "fanout-a"
    assert occurrences[0].status.value == "proved"


def test_compact_full_parity_detects_disposition_drift() -> None:
    rows = (measurement_row_from_evidence(_operation()), measurement_row_from_evidence(_finding()))
    compact = project_compact(rows)
    proof = verify_compact_full_parity(rows, compact)
    assert proof.rule_id == MEASUREMENT_PARITY_RULE_ID
    assert proof.ok

    changed = tuple(
        compact_row
        if compact_row.row_id != "row-1"
        else type(compact_row)(
            row_id=compact_row.row_id,
            disposition="lawvm_wrong",
            source_occurrence_key=compact_row.source_occurrence_key,
            row_kind=compact_row.row_kind,
        )
        for compact_row in compact
    )
    drift = verify_compact_full_parity(rows, changed)
    assert not drift.ok
    assert drift.disposition_mismatches == ("row-1",)


def test_compact_full_parity_rejects_duplicate_row_identity() -> None:
    row = measurement_row_from_evidence(_operation())
    rows = (row, row)
    proof = verify_compact_full_parity(rows, project_compact(rows))
    assert not proof.ok
    assert proof.rule_id == MEASUREMENT_DUPLICATE_ROW_RULE_ID
    assert proof.duplicate_row_ids == ("row-1",)
    assert proof.to_jsonable()["duplicate_row_ids"] == ["row-1"]


def test_measurement_account_preserves_skipped_window_and_census_counts() -> None:
    window = _window()
    evaluated = WindowResult(
        window=window,
        window_status=WindowStatus.EVALUATED,
        oracle_changed=2,
        agreements=1,
        report=None,
    )
    skipped_window = BenchWindow(
        title=11,
        before_year=2020,
        after_year=2022,
        include=True,
        window_law_count=1,
        prior_edition_years=(),
        note="missing archive",
    )
    skipped = WindowResult(
        window=skipped_window,
        window_status=WindowStatus.SKIPPED,
        skip_rule_id="us_bench_window_edition_not_in_archive",
        derived_window_laws=("PL 118-5",),
    )
    account = build_measurement_account(
        BenchReport(corpus_path="synthetic.csv", results=[evaluated, skipped]),
        USEvidencePackReport(window_reports=()),
        commit="deadbeef",
        corpus_digest_value="sha256:corpus",
        archive_digest_value="sha256:archive",
        command="synthetic",
    )
    assert account.summary.windows_total == 2
    assert account.summary.windows_evaluated == 1
    assert account.summary.windows_skipped == 1
    assert account.summary.oracle_changed_sections == 2
    assert account.windows[1].skip_rule_id == "us_bench_window_edition_not_in_archive"
    assert account.compact_full_parity.ok


def test_measurement_window_preserves_partial_source_cardinality() -> None:
    requests = (
        USSourceRequest("before", "us://usc/before", USSourceRole.USC_BEFORE),
        USSourceRequest("plaw", "us://plaw/1", USSourceRole.PUBLIC_LAW_USLM, required=False),
    )
    source_account, _ = build_source_account(
        requests,
        {"us://usc/before": b"before"}.get,
    )
    partial = WindowResult(
        window=_window(),
        window_status=WindowStatus.PARTIAL,
        source_account=source_account,
    )
    account = build_measurement_account(
        BenchReport(corpus_path="synthetic.csv", results=[partial]),
        USEvidencePackReport(window_reports=()),
        commit="deadbeef",
        corpus_digest_value="sha256:corpus",
        archive_digest_value="sha256:archive",
        command="synthetic",
    )
    measured = account.windows[0]
    assert measured.source_status == "partial"
    assert measured.source_requested == 2
    assert measured.source_available == 1
    assert measured.source_unavailable == 1
    assert account.summary.source_requested == 2
    assert account.summary.source_available == 1
    assert account.summary.source_unavailable == 1
    assert account.summary.source_status_counts == (("partial", 1),)


def test_corpus_digest_is_exact_bytes(tmp_path: Path) -> None:
    path = tmp_path / "corpus.csv"
    path.write_bytes(b"title,before,after\n10,2020,2022\n")
    assert corpus_digest(path).startswith("sha256:")
    assert corpus_digest(path) == corpus_digest(path)


def test_measurement_window_slice_uses_strict_half_open_bounds() -> None:
    windows = (_window(), BenchWindow(
        title=11,
        before_year=2020,
        after_year=2022,
        include=True,
        window_law_count=1,
        prior_edition_years=(),
        note="synthetic second",
    ))
    selected = select_measurement_windows(windows, start_index=1, end_index=2)
    assert tuple(window.key for window in selected) == ("title11:2020->2022",)
    with pytest.raises(ValueError, match=MEASUREMENT_WINDOW_SLICE_RULE_ID):
        select_measurement_windows(windows, start_index=0, end_index=3)


def test_measurement_account_merge_is_keyed_and_marks_completeness(tmp_path: Path) -> None:
    corpus = tmp_path / "corpus.csv"
    corpus.write_text(
        "title,before,after,include,laws,prior,note\n"
        "10,2020,2022,true,1,,first\n"
        "11,2020,2022,true,1,,second\n",
        encoding="utf-8",
    )
    first_window = _window()
    second_window = BenchWindow(
        title=11,
        before_year=2020,
        after_year=2022,
        include=True,
        window_law_count=1,
        prior_edition_years=(),
        note="synthetic second",
    )
    first = build_measurement_account(
        BenchReport(corpus_path=str(corpus), results=[
            WindowResult(window=first_window, window_status=WindowStatus.EVALUATED)
        ]),
        USEvidencePackReport(window_reports=()),
        commit="same",
        corpus_digest_value=corpus_digest(corpus),
        archive_digest_value="sha256:archive",
        command="slice",
        window_selection=MeasurementWindowSelection(2, (first_window.key,)),
    )
    second = build_measurement_account(
        BenchReport(corpus_path=str(corpus), results=[
            WindowResult(window=second_window, window_status=WindowStatus.EVALUATED)
        ]),
        USEvidencePackReport(window_reports=()),
        commit="same",
        corpus_digest_value=corpus_digest(corpus),
        archive_digest_value="sha256:archive",
        command="slice",
        window_selection=MeasurementWindowSelection(2, (second_window.key,)),
    )
    merged = merge_measurement_accounts((second, first), corpus_path=corpus)
    assert tuple(window.key for window in merged.windows) == (
        first_window.key,
        second_window.key,
    )
    assert merged.window_selection.complete
    assert merged.window_selection.selected_window_keys == (
        first_window.key,
        second_window.key,
    )
    assert merged.compact_full_parity.ok

    duplicate = build_measurement_account(
        BenchReport(corpus_path=str(corpus), results=[
            WindowResult(window=first_window, window_status=WindowStatus.EVALUATED)
        ]),
        USEvidencePackReport(window_reports=()),
        commit="same",
        corpus_digest_value=corpus_digest(corpus),
        archive_digest_value="sha256:archive",
        command="slice",
    )
    with pytest.raises(ValueError, match=MEASUREMENT_MERGE_RULE_ID):
        merge_measurement_accounts((first, duplicate), corpus_path=corpus)

    first_full = tmp_path / "first.full.json"
    first_compact = tmp_path / "first.compact.json"
    second_full = tmp_path / "second.full.json"
    second_compact = tmp_path / "second.compact.json"
    merged_full = tmp_path / "merged.full.json"
    merged_compact = tmp_path / "merged.compact.json"
    write_measurement_artifacts(first, full_path=first_full, compact_path=first_compact)
    write_measurement_artifacts(second, full_path=second_full, compact_path=second_compact)
    assert main(
        [
            "--corpus",
            str(corpus),
            "--merge-full",
            str(second_full),
            str(first_full),
            "--full",
            str(merged_full),
            "--compact",
            str(merged_compact),
        ]
    ) == 0
    verification = verify_measurement_artifacts(merged_full, merged_compact)
    assert verification.ok


def test_measurement_account_loader_reproves_embedded_projection(tmp_path: Path) -> None:
    account = build_measurement_account(
        BenchReport(corpus_path="synthetic.csv", results=[]),
        USEvidencePackReport(window_reports=()),
        commit="deadbeef",
        corpus_digest_value="sha256:corpus",
        archive_digest_value="sha256:archive",
        command="synthetic",
    )
    full = tmp_path / "full.json"
    compact = tmp_path / "compact.json"
    write_measurement_artifacts(account, full_path=full, compact_path=compact)
    loaded = load_measurement_account(full)
    assert loaded.compact_full_parity.ok
    assert loaded.window_selection.complete


def test_persisted_full_compact_artifacts_are_verified_without_replay(tmp_path: Path) -> None:
    rows = (measurement_row_from_evidence(_operation()), measurement_row_from_evidence(_finding()))
    account = build_measurement_account(
        BenchReport(corpus_path="synthetic.csv", results=[]),
        USEvidencePackReport(window_reports=()),
        commit="deadbeef",
        corpus_digest_value="sha256:corpus",
        archive_digest_value="sha256:archive",
        command="synthetic",
    )
    # The account builder above intentionally has no evidence rows; build a
    # small persisted account by replacing only its projection rows, preserving
    # the typed parity contract.
    account = type(account)(
        schema=account.schema,
        commit=account.commit,
        corpus_digest=account.corpus_digest,
        archive_digest=account.archive_digest,
        command=account.command,
        windows=account.windows,
        rows=rows,
        summary=account.summary,
        compact_rows=project_compact(rows),
        compact_full_parity=verify_compact_full_parity(rows, project_compact(rows)),
    )
    full = tmp_path / "full.json"
    compact = tmp_path / "compact.json"
    write_measurement_artifacts(account, full_path=full, compact_path=compact)
    verification = verify_measurement_artifacts(full, compact)
    assert verification.ok
    assert verification.parity.ok

    compact.write_text(compact.read_text(encoding="utf-8").replace('"agreement"', '"lawvm_wrong"', 1), encoding="utf-8")
    drift = verify_measurement_artifacts(full, compact)
    assert not drift.ok
    assert drift.parity.disposition_mismatches == ("row-1",)
