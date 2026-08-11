from __future__ import annotations

import csv
from pathlib import Path

import pytest

from lawvm.new_zealand.source_history_qualification import (
    NZSourceHistoryQualificationError,
    NZSourceHistoryQualificationStatus,
    NZSourceHistoryRequirementCode,
    qualify_nz_source_history,
)
from lawvm.new_zealand.source_tree import NZSourceDocument, parse_nz_source_document
from lawvm.new_zealand.version_diff import diff_source_documents


_ROOT = Path(__file__).resolve().parents[1]
_NZ_BENCH = _ROOT / "data" / "nz" / "bench_corpus.csv"


def _local_corpus_version_pair() -> tuple[str, str, str]:
    with _NZ_BENCH.open(newline="", encoding="utf-8") as handle:
        rows = csv.DictReader(handle)
        row = next(item for item in rows if item["work_id"] == "act_public_1957_87")
    return row["work_id"], "act_public_1957_87_en_2024-01-01", row["latest_version_id"]


def _documents() -> tuple[str, NZSourceDocument, NZSourceDocument]:
    work_id, before_version, after_version = _local_corpus_version_pair()
    before_xml = b"""\
<act id="act_public_1957_87" date.as.at="2024-01-01">
  <body>
    <prov id="S1"><label>1</label><heading>Title</heading>
      <prov.body><para><text>Old source wording.</text></para></prov.body>
      <notes><history-note id="HN1">
        <amended-provision>Section 1</amended-provision>
        <amending-operation>amended</amending-operation>
        <amendment-date>1 January 2024</amendment-date>
        <amending-leg>Example Act 2024 (2024 No 1)</amending-leg>
      </history-note></notes>
    </prov>
  </body>
</act>
"""
    after_xml = b"""\
<act id="act_public_1957_87" date.as.at="2026-04-05B">
  <body>
    <prov id="S1"><label>1</label><heading>Title</heading>
      <prov.body><para><text>New source wording.</text></para></prov.body>
      <notes><history-note id="HN1">
        <amended-provision>Section 1</amended-provision>
        <amending-operation>amended</amending-operation>
        <amendment-date>1 January 2024</amendment-date>
        <amending-leg>Example Act 2024 (2024 No 1)</amending-leg>
      </history-note></notes>
    </prov>
    <prov id="S2"><label>2</label><heading>Added</heading></prov>
  </body>
</act>
"""
    before = parse_nz_source_document(
        before_xml,
        xml_locator=(
            "https://www.legislation.govt.nz/act/public/1957/87/en/2024-01-01.xml"
        ),
        version_id=before_version,
    )
    after = parse_nz_source_document(
        after_xml,
        xml_locator=(
            "https://www.legislation.govt.nz/act/public/1957/87/en/2026-04-05B.xml"
        ),
        version_id=after_version,
    )
    return work_id, before, after


def test_local_nz_corpus_version_pair_retains_exact_source_history_blockers() -> None:
    work_id, before, after = _documents()
    diff = diff_source_documents(before, after)

    report = qualify_nz_source_history(
        work_id=work_id,
        before=before,
        after=after,
        diff=diff,
    )

    assert report.status is NZSourceHistoryQualificationStatus.BLOCKED_MISSING_OWNER
    assert report.qualified is False
    assert report.source_facts.work_id == "act_public_1957_87"
    assert report.source_facts.before.version_id.endswith("2024-01-01")
    assert report.source_facts.after.version_id.endswith("2026-04-05B")
    assert {item.change_kind.value for item in report.source_facts.changes} == {
        "added",
        "changed",
    }
    assert report.source_facts.before.history_witness_count == 1
    assert report.source_facts.after.history_witness_count == 1
    assert {item.code for item in report.requirements} == set(
        NZSourceHistoryRequirementCode
    )
    assert report.has_requirement(
        NZSourceHistoryRequirementCode.CORRECTION_EVENT_OWNER_MISSING
    )
    assert report.has_requirement(
        NZSourceHistoryRequirementCode.MANIFESTATION_BINDING_OWNER_MISSING
    )
    assert report.authorizes_mutation is False
    assert report.replay_authorized is False
    assert report.grants_execution_permit is False
    canonical = report.to_canonical_dict()
    assert canonical["authorizes_mutation"] is False
    assert canonical["replay_authorized"] is False
    assert "Old source wording" not in repr(canonical)


def test_nz_source_history_crosswalk_rejects_mismatched_supplied_diff() -> None:
    work_id, before, after = _documents()
    other = parse_nz_source_document(
        b"<act><body><prov id='S9'><label>9</label><heading>Other</heading></prov></body></act>",
        xml_locator=after.xml_locator,
        version_id=after.version_id,
    )
    mismatched = diff_source_documents(before, other)

    with pytest.raises(
        NZSourceHistoryQualificationError,
        match="does not match the typed source documents",
    ):
        qualify_nz_source_history(
            work_id=work_id,
            before=before,
            after=after,
            diff=mismatched,
        )
