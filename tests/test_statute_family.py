from __future__ import annotations

import json
import sqlite3
from datetime import date
from pathlib import Path

import pytest

from lawvm.core.statute_family import (
    FamilyMatchStatus,
    FamilyValidationError,
    NodeSnapshot,
    StatuteFamily,
    StatuteFamilyEdge,
    StatuteFamilySegment,
    compare_segment_nodes,
)
from lawvm.tools.export_statute_family import (
    DEFAULT_EDGE_RULE_ID,
    StatuteFamilyExportError,
    _read_edges,
    export_statute_family,
    parse_segment_spec,
    read_baseline,
)


def _segment(work_id: str, artifact: str) -> StatuteFamilySegment:
    return StatuteFamilySegment(work_id, work_id, "fi", artifact)


def _edge(left: str, right: str) -> StatuteFamilyEdge:
    return StatuteFamilyEdge(left, right, date(2024, 1, 1), "witness:1", "the source says so", "rule:1")


def test_family_requires_explicit_single_chain() -> None:
    family = StatuteFamily("fi:test", (_segment("1/2000", "a.db"), _segment("2/2000", "b.db")), (_edge("1/2000", "2/2000"),))
    assert family.ordered_segments[0].work_id == "1/2000"
    assert family.ordered_segments[1].work_id == "2/2000"

    with pytest.raises(FamilyValidationError, match="branches"):
        StatuteFamily(
            "fi:branch",
            (_segment("1/2000", "a.db"), _segment("2/2000", "b.db"), _segment("3/2000", "c.db")),
            (_edge("1/2000", "2/2000"), _edge("1/2000", "3/2000")),
        )

    with pytest.raises(FamilyValidationError, match="strictly increasing"):
        StatuteFamily(
            "fi:reverse-time",
            (
                _segment("1/2000", "a.db"),
                _segment("2/2000", "b.db"),
                _segment("3/2000", "c.db"),
            ),
            (
                StatuteFamilyEdge(
                    "1/2000",
                    "2/2000",
                    date(2024, 1, 1),
                    "witness:1",
                    "first boundary",
                    "rule:1",
                ),
                StatuteFamilyEdge(
                    "2/2000",
                    "3/2000",
                    date(2023, 1, 1),
                    "witness:2",
                    "reversed boundary",
                    "rule:1",
                ),
            ),
        )


def test_comparison_keeps_exact_unchanged_and_cross_address_residuals() -> None:
    predecessor = (
        NodeSnapshot("section:1", "hash-a", "text-a"),
        NodeSnapshot("section:2", "hash-same", "text-same"),
        NodeSnapshot("section:3", "hash-old", "text-old"),
    )
    successor = (
        NodeSnapshot("section:1", "hash-a", "text-a"),
        NodeSnapshot("section:20", "hash-same", "text-same"),
        NodeSnapshot("section:3", "hash-new", "text-new"),
        NodeSnapshot("section:4", "hash-added", "text-added"),
    )
    rows = compare_segment_nodes(predecessor, successor)
    by_left = {row.predecessor_address: row for row in rows if row.predecessor_address}
    assert by_left["section:1"].status is FamilyMatchStatus.UNCHANGED
    assert by_left["section:2"].status is FamilyMatchStatus.SAME_CONTENT_CANDIDATE
    assert by_left["section:2"].successor_address == "section:20"
    assert by_left["section:3"].status is FamilyMatchStatus.CHANGED
    assert any(row.status is FamilyMatchStatus.UNMATCHED_SUCCESSOR for row in rows)


def test_comparison_does_not_reuse_one_cross_address_candidate() -> None:
    rows = compare_segment_nodes(
        (NodeSnapshot("section:1", "same"), NodeSnapshot("section:2", "same")),
        (NodeSnapshot("section:10", "same"),),
    )
    statuses = {row.predecessor_address: row.status for row in rows if row.predecessor_address}
    assert list(statuses.values()).count(FamilyMatchStatus.SAME_CONTENT_CANDIDATE) == 0
    assert list(statuses.values()).count(FamilyMatchStatus.AMBIGUOUS_CONTENT) == 2
    assert not any(row.status is FamilyMatchStatus.UNMATCHED_SUCCESSOR for row in rows)
    assert all(
        "predecessor baseline" in row.evidence
        for row in rows
        if row.status is FamilyMatchStatus.AMBIGUOUS_CONTENT
    )


def test_comparison_ambiguous_successors_are_not_also_insertions() -> None:
    rows = compare_segment_nodes(
        (NodeSnapshot("section:1", "same"),),
        (
            NodeSnapshot("section:10", "same"),
            NodeSnapshot("section:20", "same"),
        ),
    )
    ambiguous = [row for row in rows if row.status is FamilyMatchStatus.AMBIGUOUS_CONTENT]
    assert len(ambiguous) == 1
    assert ambiguous[0].candidate_addresses == ("section:10", "section:20")
    assert "successor baseline" in ambiguous[0].evidence
    assert not any(row.status is FamilyMatchStatus.UNMATCHED_SUCCESSOR for row in rows)


def test_comparison_preserves_all_predecessors_in_text_ambiguity() -> None:
    rows = compare_segment_nodes(
        (
            NodeSnapshot("section:1", "old-a", "same-text"),
            NodeSnapshot("section:2", "old-b", "same-text"),
        ),
        (NodeSnapshot("section:10", "new", "same-text"),),
    )
    assert sum(row.status is FamilyMatchStatus.AMBIGUOUS_TEXT for row in rows) == 2
    assert not any(row.status is FamilyMatchStatus.UNMATCHED_SUCCESSOR for row in rows)


def _write_db(
    path: Path,
    work_id: str,
    title: str,
    rows: list[tuple[str, str, str]],
    *,
    active_rows: list[tuple[str, str, str]] | None = None,
    checkpoint_dates: list[str] | None = None,
) -> None:
    active = active_rows or []
    dates = checkpoint_dates or sorted({row[0] for row in active})
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
        CREATE TABLE initial_state (address TEXT PRIMARY KEY, content_hash TEXT, source_id TEXT, effective_date TEXT, document_order INTEGER);
        CREATE TABLE content_blobs (content_hash TEXT PRIMARY KEY, content_json BLOB);
        CREATE TABLE active_at (date TEXT, address TEXT, content_hash TEXT, transition_id TEXT);
        CREATE TABLE checkpoints (date TEXT PRIMARY KEY, address_prefix TEXT, tree_hash TEXT, active_node_count INTEGER);
        """
    )
    values = {
        "statute_id": work_id,
        "title": title,
        "jurisdiction": "fi",
        "lang": "fi",
        "schema_version": "transition-graph.v1",
        "initial_state_kind": "original_unamended_baseline",
        "initial_state_count": len(rows),
        "change_dates": dates,
    }
    conn.executemany("INSERT INTO meta VALUES (?, ?)", [(key, json.dumps(value)) for key, value in values.items()])
    for ordinal, (address, content_hash, text) in enumerate(rows):
        conn.execute(
            "INSERT INTO initial_state VALUES (?, ?, ?, ?, ?)",
            (address, content_hash, work_id, "0000-00-00", ordinal),
        )
        conn.execute(
            "INSERT INTO content_blobs VALUES (?, ?)",
            (content_hash, json.dumps({"text": text, "children": []})),
        )
    for date_value, address, content_hash in active:
        conn.execute("INSERT INTO active_at VALUES (?, ?, ?, ?)", (date_value, address, content_hash, ""))
    for date_value in dates:
        active_count = sum(1 for row in active if row[0] == date_value)
        conn.execute(
            "INSERT INTO checkpoints VALUES (?, ?, ?, ?)",
            (date_value, "", "test-tree-hash", active_count),
        )
    conn.commit()
    conn.close()


def test_export_family_reads_db_baselines_and_witnesses(tmp_path: Path) -> None:
    first = tmp_path / "first.db"
    second = tmp_path / "second.db"
    _write_db(first, "1/2000", "Old Act", [("section:1", "hash-a", "same")])
    _write_db(second, "2/2000", "New Act", [("section:1", "hash-a", "same"), ("section:2", "hash-b", "new")])
    edges = tmp_path / "edges.jsonl"
    edges.write_text(
        json.dumps(
            {
                "predecessor_work_id": "1/2000",
                "successor_work_id": "2/2000",
                "effective_from": "2024-01-01",
                "witness_id": "finlex:test",
                "witness_text": "the new act replaces the old act",
                "rule_id": "test.successor",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    out = tmp_path / "family.json"
    projection = export_statute_family(
        family_id="fi:test-family",
        segment_specs=(parse_segment_spec(f"1/2000={first}"), parse_segment_spec(f"2/2000={second}")),
        edge_path=edges,
        out_path=out,
    )
    assert projection["schema"] == "statute-family.v1"
    assert projection["boundaries"][0]["major_version"] is True
    assert "comparison" not in projection["boundaries"][0]
    matches = projection["comparisons"][0]["matches"]
    assert any(row["status"] == "unchanged" for row in matches)
    unchanged = next(row for row in matches if row["status"] == "unchanged")
    assert "mapping_rule_id" not in unchanged["evidence"]
    assert unchanged["evidence"]["identity_status"] == "unmapped_across_works"
    assert json.loads(out.read_text(encoding="utf-8"))["family_id"] == "fi:test-family"
    assert read_baseline(first).initial_state[0].text_hash


def test_export_family_binds_unique_reciprocal_endpoint_alias(tmp_path: Path) -> None:
    """Source-facing year/number ids join canonical number/year artifacts audibly."""
    first = tmp_path / "old.db"
    second = tmp_path / "new.db"
    _write_db(first, "592/1991", "Old Act", [("section:1", "hash-a", "old")])
    _write_db(second, "859/2018", "New Act", [("section:1", "hash-a", "old")])
    edges = tmp_path / "edges.jsonl"
    edges.write_text(
        json.dumps(
            {
                "predecessor_work_id": "1991/592",
                "successor_work_id": "2018/859",
                "effective_from": "2018-12-15",
                "witness_id": "finlex:2018/859:section:200",
                "witness_text": "the source names the predecessor",
                "rule_id": "fi.reference_successor.promoted_repealed_by_candidate",
            }
        )
        + "\n",
        encoding="utf-8",
    )

    projection = export_statute_family(
        family_id="fi:592-1991-859-2018",
        segment_specs=(
            parse_segment_spec(f"592/1991={first}"),
            parse_segment_spec(f"859/2018={second}"),
        ),
        edge_path=edges,
        out_path=tmp_path / "family.json",
    )

    boundary = projection["boundaries"][0]
    assert boundary["predecessor_work_id"] == "592/1991"
    assert boundary["successor_work_id"] == "859/2018"
    assert boundary["source_predecessor_work_id"] == "1991/592"
    assert boundary["source_successor_work_id"] == "2018/859"
    assert boundary["work_id_normalization"]["rule_id"] == (
        "core.statute_family.explicit_segment_id_alias_v1"
    )


def test_export_family_rejects_unbound_endpoint_alias(tmp_path: Path) -> None:
    first = tmp_path / "old.db"
    second = tmp_path / "new.db"
    _write_db(first, "592/1991", "Old Act", [("section:1", "hash-a", "old")])
    _write_db(second, "859/2018", "New Act", [("section:1", "hash-a", "old")])
    edges = tmp_path / "edges.jsonl"
    edges.write_text(
        json.dumps(
            {
                "predecessor_work_id": "1991/999",
                "successor_work_id": "2018/859",
                "effective_from": "2018-12-15",
                "witness_id": "witness",
                "witness_text": "explicit witness",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    with pytest.raises(StatuteFamilyExportError, match="does not match an explicit segment"):
        export_statute_family(
            family_id="fi:unbound",
            segment_specs=(
                parse_segment_spec(f"592/1991={first}"),
                parse_segment_spec(f"859/2018={second}"),
            ),
            edge_path=edges,
            out_path=tmp_path / "family.json",
        )


def test_export_family_compares_predecessor_state_before_boundary(tmp_path: Path) -> None:
    first = tmp_path / "first.db"
    second = tmp_path / "second.db"
    _write_db(
        first,
        "1/2000",
        "Old Act",
        [("section:1", "hash-original", "original")],
        active_rows=[("2023-01-01", "section:1", "hash-amended")],
    )
    _write_db(second, "2/2000", "New Act", [("section:1", "hash-original", "original")])
    # Add the amended blob to the predecessor after the helper has written its
    # initial rows; this is a certified pre-boundary state, not a family guess.
    conn = sqlite3.connect(first)
    conn.execute(
        "INSERT INTO content_blobs VALUES (?, ?)",
        ("hash-amended", json.dumps({"text": "amended", "children": []})),
    )
    conn.commit()
    conn.close()
    edges = tmp_path / "edges.jsonl"
    edges.write_text(
        json.dumps(
            {
                "predecessor_work_id": "1/2000",
                "successor_work_id": "2/2000",
                "effective_from": "2024-01-01",
                "witness_id": "witness",
                "witness_text": "explicit successor",
                "rule_id": "rule",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    projection = export_statute_family(
        family_id="fi:boundary",
        segment_specs=(parse_segment_spec(f"1/2000={first}"), parse_segment_spec(f"2/2000={second}")),
        edge_path=edges,
        out_path=tmp_path / "family.json",
    )
    row = projection["comparisons"][0]["matches"][0]
    assert row["status"] == "changed"
    assert projection["comparisons"][0]["predecessor_snapshot_date"] == "2023-01-01"


def test_read_baseline_preserves_certified_empty_checkpoint(tmp_path: Path) -> None:
    artifact = tmp_path / "empty-at-boundary.db"
    _write_db(
        artifact,
        "1/2000",
        "Old Act",
        [("section:1", "hash-original", "original")],
        checkpoint_dates=["2023-01-01"],
    )
    baseline = read_baseline(artifact)
    snapshot_date, nodes = baseline.snapshot_before(date(2024, 1, 1))
    assert snapshot_date == "2023-01-01"
    assert nodes == ()


def test_read_baseline_rejects_uncertified_transition_artifact(tmp_path: Path) -> None:
    artifact = tmp_path / "wrong-schema.db"
    _write_db(artifact, "1/2000", "Old Act", [("section:1", "hash", "text")])
    conn = sqlite3.connect(artifact)
    conn.execute(
        "UPDATE meta SET value = ? WHERE key = 'schema_version'",
        (json.dumps("transition-graph.v0"),),
    )
    conn.commit()
    conn.close()
    with pytest.raises(StatuteFamilyExportError, match="meta.schema_version"):
        read_baseline(artifact)


def test_edge_loader_rejects_promotion_claims_and_non_string_ids(tmp_path: Path) -> None:
    promotion_claim = tmp_path / "promotion-claim.jsonl"
    promotion_claim.write_text(
        json.dumps(
            {
                "predecessor_work_id": "1/2000",
                "repealing_work_id": "2/2000",
                "effective_from": "2024-01-01",
                "promotion_witness_id": "manual:1",
                "promotion_witness_text": "reviewed claim",
                "promotion_rule_id": "rule:promotion",
                "claim_status": "accepted",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    with pytest.raises(StatuteFamilyExportError, match="promotion gate"):
        _read_edges(promotion_claim)

    invalid_edge = tmp_path / "invalid-edge.jsonl"
    invalid_edge.write_text(
        json.dumps(
            {
                "predecessor_work_id": 1,
                "successor_work_id": "2/2000",
                "effective_from": "2024-01-01",
                "witness_id": "witness",
                "witness_text": "explicit successor",
                "rule_id": "rule:1",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    with pytest.raises(StatuteFamilyExportError, match="predecessor_work_id"):
        _read_edges(invalid_edge)

    canonical_edge = tmp_path / "canonical-edge.jsonl"
    canonical_edge.write_text(
        json.dumps(
            {
                "predecessor_work_id": "1/2000",
                "successor_work_id": "2/2000",
                "effective_from": "2024-01-01",
                "witness_id": "witness",
                "witness_text": "explicit successor",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    assert _read_edges(canonical_edge)[0].rule_id == DEFAULT_EDGE_RULE_ID
