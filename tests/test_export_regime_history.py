from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Mapping, cast

from lawvm.tools.export_regime_history import export_regime_history


def _db(path: Path, work_id: str, title: str) -> None:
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
        ("section:1", f"hash:{work_id}", work_id, "0000-00-00", 0),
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
