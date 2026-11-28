import json
import sqlite3
from datetime import date
from pathlib import Path

import pytest

from lawvm.core.statute_family import (
    FamilyTransitionEffect,
    FamilyTransitionEffectEvidence,
    FamilyMatchStatus,
    FamilyValidationError,
    NodeSnapshot,
    StatuteFamily,
    StatuteFamilyEdge,
    StatuteFamilySegment,
    compare_segment_nodes,
    rank_cross_work_correspondence,
)
from lawvm.tools.export_statute_family import (
    DEFAULT_EDGE_RULE_ID,
    StatuteFamilyExportError,
    _read_edges,
    export_statute_family,
    export_statute_family_db,
    parse_segment_spec,
    read_baseline,
)
from lawvm.tools.export_transition_graph import reproducible_tree_hash
from lawvm.substrate.model_code_derivation import Provision, derive_model_code_edges
from lawvm.tools.export_transition_graph import (
    DerivationEdgeSet,
    build_derivation_residual_rows,
)

def _segment(work_id: str, artifact: str) -> StatuteFamilySegment:
    return StatuteFamilySegment(work_id=work_id, title=work_id, jurisdiction="fi", artifact=artifact)


def _edge(left: str, right: str) -> StatuteFamilyEdge:
    return StatuteFamilyEdge(predecessor_work_id=left, successor_work_id=right, effective_from=date(2024, 1, 1), witness_id="witness:1", witness_text="the source says so", rule_id="rule:1")


def test_successor_edge_effects_are_explicit_work_lifecycle_evidence() -> None:
    repeal = FamilyTransitionEffectEvidence(
        effect=FamilyTransitionEffect.WORK_REPEAL,
        witness_id="finlex:200:2",
        witness_text="the predecessor is repealed",
        rule_id="fi.test.repeal",
        source_locator="section:200/subsection:2",
        scope="predecessor_work",
    )
    with pytest.raises(FamilyValidationError, match="missing savings_rule"):
        StatuteFamilyEdge(
            predecessor_work_id="1/2000",
            successor_work_id="2/2000",
            effective_from=date(2024, 1, 1),
            witness_id="witness:1",
            witness_text="the source repeals the predecessor",
            rule_id="rule:1",
            effects=(FamilyTransitionEffect.WORK_REPEAL, FamilyTransitionEffect.SAVINGS_RULE),
            effect_evidence=(repeal,),
        )
    savings = FamilyTransitionEffectEvidence(
        effect=FamilyTransitionEffect.SAVINGS_RULE,
        witness_id="finlex:201:1",
        witness_text="saved instruments continue",
        rule_id="fi.test.savings",
        source_locator="section:201/subsection:1",
        scope="subordinate_instruments",
    )
    edge = StatuteFamilyEdge(
        predecessor_work_id="1/2000",
        successor_work_id="2/2000",
        effective_from=date(2024, 1, 1),
        witness_id="witness:1",
        witness_text="the source repeals the predecessor",
        rule_id="rule:1",
        effects=(FamilyTransitionEffect.WORK_REPEAL, FamilyTransitionEffect.SAVINGS_RULE),
        effect_evidence=(repeal, savings),
    )
    assert edge.ends_predecessor_work()
    assert FamilyTransitionEffect.WORK_REPEAL in edge.effects


def test_partial_repeal_does_not_end_the_whole_predecessor_work() -> None:
    partial = FamilyTransitionEffectEvidence(
        effect=FamilyTransitionEffect.PARTIAL_REPEAL,
        witness_id="finlex:partial",
        witness_text="a scoped unit is repealed",
        rule_id="fi.test.partial_repeal",
        source_locator="section:10",
        scope="predecessor_work:section:10",
    )
    edge = StatuteFamilyEdge(
        predecessor_work_id="1/2000",
        successor_work_id="2/2000",
        effective_from=date(2024, 1, 1),
        witness_id="witness:partial",
        witness_text="the source repeals a scoped unit",
        rule_id="rule:partial",
        effects=(FamilyTransitionEffect.PARTIAL_REPEAL,),
        effect_evidence=(partial,),
    )
    assert not edge.ends_predecessor_work()


def test_scoped_work_repeal_does_not_end_the_whole_predecessor_work() -> None:
    scoped = FamilyTransitionEffectEvidence(
        effect=FamilyTransitionEffect.WORK_REPEAL,
        witness_id="finlex:scoped",
        witness_text="section 10 is repealed",
        rule_id="fi.test.scoped_work_repeal",
        source_locator="section:10",
        scope="predecessor_work:section:10",
    )
    edge = StatuteFamilyEdge(
        predecessor_work_id="1/2000",
        successor_work_id="2/2000",
        effective_from=date(2024, 1, 1),
        witness_id="witness:scoped",
        witness_text="the source repeals a scoped unit",
        rule_id="rule:scoped",
        effects=(FamilyTransitionEffect.WORK_REPEAL,),
        effect_evidence=(scoped,),
    )
    assert not edge.ends_predecessor_work()


def test_family_requires_explicit_single_chain() -> None:
    family = StatuteFamily(family_id="fi:test", segments=(_segment("1/2000", "a.db"), _segment("2/2000", "b.db")), edges=(_edge("1/2000", "2/2000"),))
    assert family.ordered_segments()[0].work_id == "1/2000"
    assert family.ordered_segments()[1].work_id == "2/2000"

    with pytest.raises(FamilyValidationError, match="branches"):
        StatuteFamily(
            family_id="fi:branch",
            segments=(_segment("1/2000", "a.db"), _segment("2/2000", "b.db"), _segment("3/2000", "c.db")),
            edges=(_edge("1/2000", "2/2000"), _edge("1/2000", "3/2000")),
        )

    with pytest.raises(FamilyValidationError, match="strictly increasing"):
        StatuteFamily(
            family_id="fi:reverse-time",
            segments=(
                _segment("1/2000", "a.db"),
                _segment("2/2000", "b.db"),
                _segment("3/2000", "c.db"),
            ),
            edges=(
                StatuteFamilyEdge(
                    predecessor_work_id="1/2000",
                    successor_work_id="2/2000",
                    effective_from=date(2024, 1, 1),
                    witness_id="witness:1",
                    witness_text="first boundary",
                    rule_id="rule:1",
                ),
                StatuteFamilyEdge(
                    predecessor_work_id="2/2000",
                    successor_work_id="3/2000",
                    effective_from=date(2023, 1, 1),
                    witness_id="witness:2",
                    witness_text="reversed boundary",
                    rule_id="rule:1",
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
    assert by_left["section:1"].status is FamilyMatchStatus.SAME_COORDINATE_EQUAL_CONTENT
    assert by_left["section:2"].status is FamilyMatchStatus.SAME_CONTENT_CANDIDATE
    assert by_left["section:2"].successor_address == "section:20"
    assert by_left["section:3"].status is FamilyMatchStatus.SAME_COORDINATE_DIFFERENT_CONTENT
    assert any(row.status is FamilyMatchStatus.UNMAPPED_SUCCESSOR for row in rows)


def test_comparison_prefers_content_witness_over_equal_coordinate() -> None:
    rows = compare_segment_nodes(
        (NodeSnapshot("section:4", "old-content", "old-text"),),
        (
            NodeSnapshot("section:4", "unrelated-new-content", "unrelated-new-text"),
            NodeSnapshot("section:12", "old-content", "old-text"),
        ),
    )
    predecessor = next(row for row in rows if row.predecessor_address == "section:4")
    assert predecessor.status is FamilyMatchStatus.SAME_CONTENT_CANDIDATE
    assert predecessor.successor_address == "section:12"
    assert any(
        row.status is FamilyMatchStatus.UNMAPPED_SUCCESSOR
        and row.successor_address == "section:4"
        for row in rows
    )


def test_cross_work_correspondence_is_ranked_but_never_identity() -> None:
    rows = rank_cross_work_correspondence(
        (
            NodeSnapshot(
                "section:1",
                "old",
                "old-text",
                "The authority may issue a permit for radiation work.",
            ),
        ),
        (
            NodeSnapshot(
                "section:7",
                "new-a",
                "new-a-text",
                "The authority may issue a permit for radiation work and inspection.",
            ),
            NodeSnapshot("section:8", "new-b", "new-b-text", "A completely unrelated tax provision."),
        ),
    )
    assert rows
    assert rows[0].successor_address == "section:7"
    assert rows[0].rule_id.endswith("text_correspondence_candidate_v1")
    assert rows[0].score > 0.18
    assert "identity" in rows[0].evidence


def test_comparison_preserves_conflicting_hash_and_text_evidence() -> None:
    rows = compare_segment_nodes(
        (NodeSnapshot("section:1", "same-hash", "old-text-hash", "old"),),
        (NodeSnapshot("section:1", "same-hash", "new-text-hash", "new"),),
    )
    assert len(rows) == 1
    assert rows[0].status is FamilyMatchStatus.CONFLICTING_EVIDENCE
    assert rows[0].predecessor_text_hash != rows[0].successor_text_hash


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
    derivation_residual_rows: list[tuple[str, int, str, str]] | None = None,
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
        CREATE TABLE derivation_edges (
            edge_id TEXT, derivation_kind TEXT, relation_kind TEXT,
            authority_plane TEXT, verification_level TEXT, assessment_id TEXT,
            source_ref TEXT, target_ref TEXT, edge_status TEXT, edge_json TEXT
        );
        CREATE TABLE derivation_assessments (
            assessment_id TEXT, status TEXT, basis_ref TEXT, derived_ref TEXT,
            assessment_json TEXT
        );
        CREATE TABLE derivation_residuals (
            residual_id TEXT, occurrence_index INTEGER, kind TEXT, residual_json TEXT
        );
        """
    )
    values = {
        "statute_id": work_id,
        "title": title,
        "jurisdiction": "fi",
        "lang": "fi",
        "schema_version": "transition-graph.v2",
        "initial_state_kind": "snapshot_genesis_unamended_baseline",
        "initial_state_effective": "0000-00-00",
        "initial_state_count": len(rows),
        "change_dates": dates,
    }
    conn.executemany("INSERT INTO meta VALUES (?, ?)", [(key, json.dumps(value)) for key, value in values.items()])
    if derivation_residual_rows:
        conn.executemany(
            "INSERT INTO derivation_residuals VALUES (?, ?, ?, ?)",
            derivation_residual_rows,
        )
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


def test_duplicate_model_residual_occurrences_survive_export_and_family_copy(
    tmp_path: Path,
) -> None:
    """A duplicate-address model residual is content-equal but not one row."""
    baseline = [
        Provision(address="337.17", header="same", body="same")
        for _ in range(3)
    ]
    sibling = [Provision(address="337.17", header="same", body="same")]
    model_result = derive_model_code_edges(
        baseline_work_id="LOCUS:baseline",
        sibling_work_id="LOCUS:sibling",
        baseline_provisions=baseline,
        sibling_provisions=sibling,
        corpus_version="test:duplicate-residual-export",
    )
    assert len(model_result.residuals) == 2
    edge_set = DerivationEdgeSet()
    edge_set.residuals.extend(model_result.residuals)
    rows = build_derivation_residual_rows(edge_set)
    assert [row.occurrence_index for row in rows] == [0, 1]
    assert rows[0].residual_id == rows[1].residual_id

    first = tmp_path / "first-duplicate.db"
    second = tmp_path / "second-duplicate.db"
    residual_values = [
        (row.residual_id, row.occurrence_index, row.kind, row.residual_json)
        for row in rows
    ]
    _write_db(
        first,
        "1/2000",
        "Old Act",
        [("section:1", "hash-a", "same")],
        derivation_residual_rows=residual_values,
    )
    _write_db(
        second,
        "2/2000",
        "New Act",
        [("section:1", "hash-a", "same")],
        derivation_residual_rows=residual_values,
    )
    edges = tmp_path / "duplicate-edges.jsonl"
    edges.write_text(
        json.dumps(
            {
                "predecessor_work_id": "1/2000",
                "successor_work_id": "2/2000",
                "effective_from": "2024-01-01",
                "witness_id": "witness:duplicate",
                "witness_text": "explicit successor",
                "rule_id": "rule:duplicate",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    out = tmp_path / "duplicate-family.db"
    export_statute_family_db(
        family_id="fi:duplicate-residual-family",
        segment_specs=(
            parse_segment_spec(f"1/2000={first}"),
            parse_segment_spec(f"2/2000={second}"),
        ),
        edge_path=edges,
        out_path=out,
    )
    conn = sqlite3.connect(out)
    try:
        grouped = conn.execute(
            "SELECT segment_id, residual_id, occurrence_index "
            "FROM segment_derivation_residuals ORDER BY segment_id, occurrence_index"
        ).fetchall()
    finally:
        conn.close()
    assert grouped == [
        ("segment:1/2000", rows[0].residual_id, 0),
        ("segment:1/2000", rows[1].residual_id, 1),
        ("segment:2/2000", rows[0].residual_id, 0),
        ("segment:2/2000", rows[1].residual_id, 1),
    ]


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
                "effects": ["work_repeal", "reference_substitution"],
                "effect_evidence": [
                    {
                        "effect": "work_repeal",
                        "witness_id": "finlex:test:repeal",
                        "witness_text": "the predecessor ends",
                        "rule_id": "test.repeal",
                        "source_locator": "section:200/subsection:2",
                        "scope": "predecessor_work",
                    },
                    {
                        "effect": "reference_substitution",
                        "witness_id": "finlex:test:reference",
                        "witness_text": "references redirect",
                        "rule_id": "test.reference",
                        "source_locator": "section:200/subsection:3",
                        "scope": "references_to_predecessor",
                    },
                ],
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
    assert projection["boundaries"][0]["boundary_kind"] == "legislative_transition"
    assert projection["boundaries"][0]["ends_predecessor_work"] is True
    assert "comparison" not in projection["boundaries"][0]
    matches = projection["comparisons"][0]["matches"]
    assert any(row["status"] == "same_coordinate_equal_content" for row in matches)
    unchanged = next(row for row in matches if row["status"] == "same_coordinate_equal_content")
    assert "mapping_rule_id" not in unchanged["evidence"]
    assert unchanged["evidence"]["identity_status"] == "unmapped_across_works"
    assert projection["boundaries"][0]["effect_evidence"][0]["effect"] == "work_repeal"
    assert json.loads(out.read_text(encoding="utf-8"))["family_id"] == "fi:test-family"
    assert read_baseline(first).initial_state[0].text_hash


def test_export_family_db_is_one_namespaced_axis_with_aliasable_segments(tmp_path: Path) -> None:
    first = tmp_path / "first.db"
    second = tmp_path / "second.db"
    _write_db(
        first,
        "1/2000",
        "Old Act",
        [("section:1", "hash-a", "same")],
        active_rows=[("2020-01-01", "section:1", "hash-a")],
    )
    _write_db(
        second,
        "2/2000",
        "New Act",
        [("section:1", "hash-a", "same"), ("section:2", "hash-b", "new")],
        active_rows=[
            ("2024-01-01", "section:1", "hash-a"),
            ("2024-01-01", "section:2", "hash-b"),
        ],
    )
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
                "effects": ["work_repeal"],
                "effect_evidence": [
                    {
                        "effect": "work_repeal",
                        "witness_id": "finlex:test:repeal",
                        "witness_text": "the predecessor ends",
                        "rule_id": "test.repeal",
                        "source_locator": "section:200/subsection:2",
                        "scope": "predecessor_work",
                    }
                ],
            }
        )
        + "\n",
        encoding="utf-8",
    )
    out = tmp_path / "family.db"
    stats = export_statute_family_db(
        family_id="fi:test-family",
        segment_specs=(parse_segment_spec(f"1/2000={first}"), parse_segment_spec(f"2/2000={second}")),
        edge_path=edges,
        out_path=out,
    )
    assert stats.segment_count == 2
    conn = sqlite3.connect(out)
    try:
        meta = {key: json.loads(value) for key, value in conn.execute("SELECT key, value FROM meta")}
        assert meta["schema"] == "statute-family-graph.v2"
        assert {"1/2000", "2/2000"}.issubset(meta["family_aliases"])
        segments = conn.execute(
            "SELECT segment_id, work_id FROM family_segments ORDER BY ordinal"
        ).fetchall()
        assert segments == [("segment:1/2000", "1/2000"), ("segment:2/2000", "2/2000")]
        points = conn.execute(
            "SELECT point_kind, axis_date, segment_id FROM family_timeline_points ORDER BY axis_ordinal"
        ).fetchall()
        assert points == [
            # The source checkpoint hash is deliberately not the baseline
            # hash in this fixture, so the family axis keeps an explicit,
            # independently verifiable origin before the dated checkpoint.
            ("origin", None, "segment:1/2000"),
            ("checkpoint", "2020-01-01", "segment:1/2000"),
            ("origin", "2024-01-01", "segment:2/2000"),
            # The successor checkpoint also carries a non-baseline witness in
            # this fixture, so it remains an explicit second state at the
            # boundary instead of being silently collapsed into the origin.
            ("checkpoint", "2024-01-01", "segment:2/2000"),
        ]
        assert conn.execute("SELECT COUNT(*) FROM segment_transitions").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM family_matches").fetchone()[0] == 2
        assert conn.execute("SELECT COUNT(*) FROM family_correspondence_candidates").fetchone()[0] >= 0
        assert conn.execute("SELECT effect, scope FROM family_boundary_effects").fetchall() == [
            ("work_repeal", "predecessor_work")
        ]
        assert conn.execute("SELECT COUNT(*) FROM segment_content_blobs").fetchone()[0] == 3
    finally:
        conn.close()


def test_export_family_axis_retains_origin_and_identical_checkpoint_pair(tmp_path: Path) -> None:
    first = tmp_path / "first.db"
    second = tmp_path / "second.db"
    _write_db(
        first,
        "1/2000",
        "Old Act",
        [("section:1", "hash-a", "old")],
        active_rows=[("2020-01-01", "section:1", "hash-a")],
    )
    _write_db(
        second,
        "2/2000",
        "New Act",
        [("section:1", "hash-b", "new")],
        active_rows=[("2024-01-01", "section:1", "hash-b")],
    )
    for path in (first, second):
        baseline = read_baseline(path)
        baseline_hash = reproducible_tree_hash(
            [(node.address, node.content_hash) for node in baseline.initial_state]
        )
        conn = sqlite3.connect(path)
        conn.execute("UPDATE checkpoints SET tree_hash = ?", (baseline_hash,))
        conn.commit()
        conn.close()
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
    out = tmp_path / "family.db"
    export_statute_family_db(
        family_id="fi:test-family",
        segment_specs=(parse_segment_spec(f"1/2000={first}"), parse_segment_spec(f"2/2000={second}")),
        edge_path=edges,
        out_path=out,
    )
    conn = sqlite3.connect(out)
    try:
        points = conn.execute(
            "SELECT point_kind, axis_date, segment_id FROM family_timeline_points ORDER BY axis_ordinal"
        ).fetchall()
    finally:
        conn.close()
    assert points == [
        ("origin", None, "segment:1/2000"),
        ("checkpoint", "2020-01-01", "segment:1/2000"),
        ("origin", "2024-01-01", "segment:2/2000"),
        ("checkpoint", "2024-01-01", "segment:2/2000"),
    ]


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
    # initial rows; this is a validated pre-boundary state, not a family guess.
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
    assert row["status"] == "same_coordinate_different_content"
    assert row["raw_status"] == "same_coordinate_different_content"
    assert projection["comparisons"][0]["predecessor_snapshot_date"] == "2023-01-01"


def test_read_baseline_preserves_hash_checked_empty_checkpoint(tmp_path: Path) -> None:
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


def test_read_baseline_rejects_invalid_transition_artifact(tmp_path: Path) -> None:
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


def test_read_baseline_rejects_v2_without_derivation_accounting_tables(
    tmp_path: Path,
) -> None:
    artifact = tmp_path / "missing-derivation-tables.db"
    _write_db(artifact, "1/2000", "Old Act", [("section:1", "hash", "text")])
    conn = sqlite3.connect(artifact)
    conn.execute("DROP TABLE derivation_residuals")
    conn.commit()
    conn.close()
    with pytest.raises(StatuteFamilyExportError, match="derivation_residuals"):
        read_baseline(artifact)


def test_read_baseline_rejects_invented_original_effective_date(tmp_path: Path) -> None:
    artifact = tmp_path / "dated-original.db"
    _write_db(artifact, "1/2000", "Old Act", [("section:1", "hash", "text")])
    conn = sqlite3.connect(artifact)
    conn.execute(
        "UPDATE meta SET value = ? WHERE key = 'initial_state_effective'",
        (json.dumps("2020-01-01"),),
    )
    conn.commit()
    conn.close()
    with pytest.raises(StatuteFamilyExportError, match="snapshot-genesis sentinel"):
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
