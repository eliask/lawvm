from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Mapping, cast

from lawvm.api.regime_artifact import read_regime_artifact
from lawvm.tools.export_regime_history import export_regime_history


def _db(path: Path, work_id: str, title: str, *, address: str = "section:1") -> None:
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
        CREATE TABLE initial_state (
            address TEXT PRIMARY KEY, content_hash TEXT, source_id TEXT,
            effective_date TEXT, document_order INTEGER
        );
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
        "initial_state_effective": "0000-00-00",
        "initial_state_count": 1,
        "change_dates": [],
    }
    conn.executemany(
        "INSERT INTO meta VALUES (?, ?)",
        [(key, json.dumps(value)) for key, value in values.items()],
    )
    conn.execute(
        "INSERT INTO initial_state VALUES (?, ?, ?, ?, ?)",
        (address, f"hash:{work_id}", work_id, "0000-00-00", 0),
    )
    conn.execute(
        "INSERT INTO content_blobs VALUES (?, ?)",
        (f"hash:{work_id}", json.dumps({"text": title, "children": []})),
    )
    conn.commit()
    conn.close()


def _edge(predecessor: str, successor: str, witness: str) -> dict[str, object]:
    return {
        "predecessor_work_id": predecessor,
        "successor_work_id": successor,
        "effective_from": "2020-01-01",
        "witness_id": witness,
        "witness_text": f"source witness {witness}",
        "rule_id": "test.regime.edge",
    }


def test_export_regime_history_preserves_branch_endpoints(tmp_path: Path) -> None:
    old = tmp_path / "old.db"
    successor_a = tmp_path / "a.db"
    successor_b = tmp_path / "b.db"
    _db(old, "old/2000", "Old")
    _db(successor_a, "a/2020", "A")
    _db(successor_b, "b/2020", "B")
    edges = tmp_path / "edges.jsonl"
    edges.write_text(
        "\n".join(
            json.dumps(_edge("old/2000", successor, witness))
            for successor, witness in (("a/2020", "witness:a"), ("b/2020", "witness:b"))
        )
        + "\n",
        encoding="utf-8",
    )
    output = tmp_path / "regime.json"
    payload = export_regime_history(
        regime_id="fi:test-regime",
        title="Test regime",
        segment_specs=(
            ("old/2000", old),
            ("a/2020", successor_a),
            ("b/2020", successor_b),
        ),
        edge_path=edges,
        out_path=output,
    )
    assert payload["schema"] == "lawvm.regime_transition_graph.v1"
    transitions = payload.get("transitions")
    assert isinstance(transitions, list)
    assert len(transitions) == 2
    transition_rows = [cast(Mapping[str, object], row) for row in transitions if isinstance(row, dict)]
    assert {tuple(cast(list[object], row["successor_work_ids"])) for row in transition_rows} == {
        ("a/2020",),
        ("b/2020",),
    }
    assert json.loads(output.read_text(encoding="utf-8"))["artifact_kind"] == "regime_history"
    # The optional top-level comparison index is a validated duplicate of the
    # transition-embedded dossiers, not an ignored ad-hoc payload.
    graph = read_regime_artifact(output)
    assert sum(transition.comparison is not None for transition in graph.transitions) == 2


def test_export_regime_history_accepts_explicit_merge_endpoints(tmp_path: Path) -> None:
    left = tmp_path / "left.db"
    right = tmp_path / "right.db"
    merged = tmp_path / "merged.db"
    _db(left, "left/2000", "Left")
    _db(right, "right/2000", "Right")
    _db(merged, "merged/2020", "Merged")
    edges = tmp_path / "edges.jsonl"
    edges.write_text(
        json.dumps(
            {
                "predecessor_work_ids": ["left/2000", "right/2000"],
                "successor_work_ids": ["merged/2020"],
                "effective_from": "2020-01-01",
                "witness_ids": ["witness:merge"],
                "witness_text": "the source consolidates both works",
                "rule_id": "test.regime.merge",
                "transition_status": "reviewed",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    output = tmp_path / "merge.json"
    payload = export_regime_history(
        regime_id="fi:merge",
        title="Merge",
        segment_specs=(
            ("left/2000", left),
            ("right/2000", right),
            ("merged/2020", merged),
        ),
        edge_path=edges,
        out_path=output,
    )
    transitions = cast(list[Mapping[str, object]], payload["transitions"])
    assert transitions[0]["predecessor_work_ids"] == ["left/2000", "right/2000"]
    assert transitions[0]["successor_work_ids"] == ["merged/2020"]
    assert transitions[0]["disposition"] == "reviewed"


def test_export_regime_history_preserves_claim_scoped_split_crosswalk(tmp_path: Path) -> None:
    old = tmp_path / "old.db"
    new = tmp_path / "new.db"
    _db(old, "old/2000", "Old")
    _db(new, "new/2020", "New")
    edges = tmp_path / "edges.jsonl"
    edges.write_text(
        json.dumps(
            {
                "predecessor_work_id": "old/2000",
                "successor_work_id": "new/2020",
                "effective_from": "2020-01-01",
                "witness_id": "witness:split",
                "witness_text": "the source explicitly recasts the rule",
                "rule_id": "test.regime.split",
                "correspondences": [
                    {
                        "assertion_id": "crosswalk:split",
                        "predecessor_components": [
                            {"work_id": "old/2000", "address": "section:1"}
                        ],
                        "successor_components": [
                            {"work_id": "new/2020", "address": "section:10"},
                            {"work_id": "new/2020", "address": "section:11"},
                        ],
                        "claim_axis": "structural",
                        "relation_kind": "split",
                        "disposition": "source_explicit",
                        "evidence_refs": ["finlex:new/2020:transition:1"],
                    }
                ],
            }
        )
        + "\n",
        encoding="utf-8",
    )
    payload = export_regime_history(
        regime_id="fi:split",
        title="Split",
        segment_specs=(("old/2000", old), ("new/2020", new)),
        edge_path=edges,
        out_path=tmp_path / "split.json",
    )
    transition = cast(Mapping[str, object], cast(list[object], payload["transitions"])[0])
    comparison = cast(Mapping[str, object], transition["comparison"])
    assertions = cast(list[Mapping[str, object]], comparison["assertions"])
    split = next(row for row in assertions if row["assertion_id"] == "crosswalk:split")
    assert len(cast(list[object], split["predecessor_components"])) == 1
    assert len(cast(list[object], split["successor_components"])) == 2
    assert split["disposition"] == "source_explicit"


def test_automatic_comparison_claims_do_not_exclude_their_maximum_axis(
    tmp_path: Path,
) -> None:
    old = tmp_path / "old.db"
    new = tmp_path / "new.db"
    _db(old, "old/2000", "Old", address="section:1")
    _db(new, "new/2020", "New", address="section:2")
    edges = tmp_path / "edges.jsonl"
    edges.write_text(json.dumps(_edge("old/2000", "new/2020", "witness:axis")) + "\n", encoding="utf-8")

    output = tmp_path / "axis.json"
    export_regime_history(
        regime_id="fi:axis",
        title="Axis",
        segment_specs=(("old/2000", old), ("new/2020", new)),
        edge_path=edges,
        out_path=output,
    )
    graph = read_regime_artifact(output)
    comparison = graph.transitions[0].comparison
    assert comparison is not None
    assert comparison.assertions
    for assertion in comparison.assertions:
        assert assertion.claim is not None
        assert assertion.claim.maximum_axis not in assertion.claim.excluded_axes
