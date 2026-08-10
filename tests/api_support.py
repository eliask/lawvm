"""Shared test support for the LawVM API package (not collected as a test module)."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator


@contextmanager
def serve_app(app: Any) -> Iterator[str]:
    """Run a FastAPI app on an ephemeral port in a background thread.

    Yields the ``http://127.0.0.1:<port>`` base URL. The SDK parity tests need
    a real HTTP server (httpx's ``ASGITransport`` is async-only and this SDK is
    sync).
    """
    import uvicorn

    config = uvicorn.Config(app, host="127.0.0.1", port=0, log_level="error")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        deadline = time.time() + 30
        while not server.started:
            if time.time() > deadline:
                raise RuntimeError("uvicorn did not start")
            time.sleep(0.01)
        port = server.servers[0].sockets[0].getsockname()[1]
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(timeout=30)


def make_synthetic_transition_db(
    path: Path,
    *,
    statute_id: str = "9/2023",
    jurisdiction: str = "fi",
) -> None:
    """Build a minimal transition-graph.v1 SQLite export for reader tests."""
    con = sqlite3.connect(path)
    con.executescript(
        """
        CREATE TABLE meta (
            key   TEXT PRIMARY KEY,
            value TEXT
        );
        CREATE TABLE transitions (
            transition_id   TEXT PRIMARY KEY,
            sequence        INTEGER,
            effective_date  TEXT,
            expires_date    TEXT,
            action          TEXT,
            target_address  TEXT,
            pre_hash        TEXT,
            post_hash       TEXT,
            payload_hash    TEXT,
            legal_op_kind   TEXT,
            legal_op_summary TEXT,
            source_id       TEXT,
            he_ref          TEXT,
            source_ref      TEXT,
            flags           TEXT
        );
        CREATE TABLE active_at (
            date         TEXT,
            address      TEXT,
            content_hash TEXT,
            transition_id TEXT,
            PRIMARY KEY (date, address)
        );
        CREATE TABLE checkpoints (
            date             TEXT PRIMARY KEY,
            address_prefix   TEXT,
            tree_hash        TEXT,
            active_node_count INTEGER
        );
        CREATE TABLE source_artifacts (
            source_id    TEXT PRIMARY KEY,
            kind         TEXT,
            canonical_id TEXT,
            title        TEXT,
            url          TEXT,
            content_hash TEXT,
            date         TEXT
        );
        CREATE TABLE display_nodes (
            date    TEXT,
            address TEXT,
            kind    TEXT,
            label   TEXT,
            num     TEXT,
            heading TEXT,
            PRIMARY KEY (date, address)
        );
        CREATE TABLE content_blobs (
            content_hash TEXT PRIMARY KEY,
            content_json BLOB
        );
        """
    )
    meta_rows = {
        "statute_id": statute_id,
        "title": "Luonnonsuojelulaki",
        "jurisdiction": jurisdiction,
        "lang": "fi",
        "schema_version": "transition-graph.v1",
        "change_dates": ["2023-06-01", "2024-01-01"],
    }
    for key, value in meta_rows.items():
        con.execute("INSERT INTO meta VALUES (?, ?)", (key, json.dumps(value)))
    transitions = [
        (
            "t1",
            1,
            "2023-06-01",
            None,
            "set_subtree",
            "section:1",
            "h0",
            "h1",
            None,
            "insert",
            "insert",
            "",
            "",
            "",
            None,
        ),
        (
            "t2",
            2,
            "2024-01-01",
            None,
            "set_subtree",
            "section:1",
            "h1",
            "h2",
            None,
            "amend",
            "amend",
            "100/2024",
            "",
            "HE 42/2023 vp",
            None,
        ),
        (
            "t3",
            3,
            "2024-01-01",
            None,
            "set_subtree",
            "section:2",
            "h0",
            "h2",
            None,
            "insert",
            "insert",
            "100/2024",
            "",
            "HE 42/2023 vp",
            None,
        ),
    ]
    for row in transitions:
        con.execute("INSERT INTO transitions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", row)
    active_at = [
        ("2023-06-01", "section:1", "HASH1", "t1"),
        ("2024-01-01", "section:1", "HASH2", "t2"),
        ("2024-01-01", "section:2", "HASH2", "t3"),
    ]
    for date, address, content_hash, transition_id in active_at:
        con.execute("INSERT INTO active_at VALUES (?,?,?,?)", (date, address, content_hash, transition_id))
    checkpoints = [
        ("2023-06-01", "", "root1", 1),
        ("2024-01-01", "", "root2", 2),
    ]
    for date, prefix, tree_hash, count in checkpoints:
        con.execute("INSERT INTO checkpoints VALUES (?,?,?,?)", (date, prefix, tree_hash, count))
    source_artifacts = [
        ("9/2023", "statute", "9/2023", "Luonnonsuojelulaki", "https://www.finlex.fi/fi/lainsaadanto/2023/9", None, ""),
        (
            "100/2024",
            "amendment",
            "100/2024",
            "Laki luonnonsuojelulain muuttamisesta",
            "https://www.finlex.fi/fi/lainsaadanto/saadoskokoelma/2024/100",
            None,
            "2024-06-01",
        ),
    ]
    for row in source_artifacts:
        con.execute("INSERT INTO source_artifacts VALUES (?,?,?,?,?,?,?)", row)
    display_nodes = [
        ("2023-06-01", "section:1", "section", "1", "1 §", "Soveltamisala"),
        ("2023-06-01", "section:2", "section", "2", "2 §", "Määritelmät"),
        ("2024-01-01", "section:1", "section", "1", "1 §", "Soveltamisala"),
        ("2024-01-01", "section:2", "section", "2", "2 §", "Määritelmät"),
    ]
    for row in display_nodes:
        con.execute("INSERT INTO display_nodes VALUES (?,?,?,?,?,?)", row)
    blob_text = {
        "text": "Tämän lain tarkoituksena on metsien hyvän terveydentilan ylläpitäminen ja metsätuhojen torjuminen.",
        "attrs": {},
        "children": [],
        "kind": "content",
        "label": None,
    }
    con.execute(
        "INSERT INTO content_blobs VALUES (?, ?)", ("HASH2", json.dumps(blob_text, ensure_ascii=False).encode("utf-8"))
    )
    con.commit()
    con.close()


def make_synthetic_family_db(path: Path, *, family_id: str = "fi:test-family") -> None:
    """Build a minimal namespaced family graph for read-only API tests."""
    con = sqlite3.connect(path)
    con.executescript(
        """
        CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
        CREATE TABLE family_segments (
            segment_id TEXT PRIMARY KEY, ordinal INTEGER UNIQUE, work_id TEXT,
            title TEXT, lang TEXT, jurisdiction TEXT, effective_from TEXT,
            effective_to TEXT, artifact TEXT, source_schema TEXT,
            baseline_tree_hash TEXT, baseline_count INTEGER, change_dates TEXT
        );
        CREATE TABLE family_boundaries (
            boundary_id TEXT PRIMARY KEY, predecessor_segment_id TEXT,
            successor_segment_id TEXT, effective_from TEXT, witness_id TEXT,
            witness_text TEXT, rule_id TEXT, relation_status TEXT, effects_json TEXT
        );
        CREATE TABLE family_boundary_effects (
            boundary_id TEXT, effect_ordinal INTEGER, effect TEXT,
            witness_id TEXT, witness_text TEXT, rule_id TEXT,
            source_locator TEXT, scope TEXT, effective_until TEXT,
            PRIMARY KEY (boundary_id, effect_ordinal)
        );
        CREATE TABLE family_matches (
            boundary_id TEXT, row_ordinal INTEGER, predecessor_address TEXT,
            successor_address TEXT, status TEXT, raw_status TEXT, rule_id TEXT,
            evidence_json TEXT, candidates_json TEXT, predecessor_text TEXT,
            successor_text TEXT, PRIMARY KEY (boundary_id, row_ordinal)
        );
        CREATE TABLE family_timeline_points (
            point_id TEXT PRIMARY KEY, axis_ordinal INTEGER UNIQUE, axis_date TEXT,
            segment_id TEXT, point_kind TEXT, local_checkpoint_date TEXT,
            verification_kind TEXT, tree_hash TEXT, active_node_count INTEGER,
            boundary_id TEXT
        );
        """
    )
    metadata = {
        "schema": "statute-family-graph.v1",
        "schema_version": "statute-family-graph.v1",
        "family_id": family_id,
        "statute_id": family_id,
        "title": "Synthetic regime",
        "jurisdiction": "fi",
        "lang": "fi",
        "family_aliases": ["1/2000", "2/2020"],
        "family_segments": ["segment:1/2000", "segment:2/2020"],
    }
    con.executemany(
        "INSERT INTO meta VALUES (?, ?)",
        [(key, json.dumps(value)) for key, value in metadata.items()],
    )
    con.executemany(
        "INSERT INTO family_segments VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        [
            ("segment:1/2000", 0, "1/2000", "Old", "fi", "fi", None, "2020-01-01", "old.db", "transition-graph.v1", "h1", 1, "[]"),
            ("segment:2/2020", 1, "2/2020", "New", "fi", "fi", "2020-01-01", None, "new.db", "transition-graph.v1", "h2", 1, "[]"),
        ],
    )
    con.execute(
        "INSERT INTO family_boundaries VALUES (?,?,?,?,?,?,?,?,?)",
        ("boundary:1", "segment:1/2000", "segment:2/2020", "2020-01-01", "witness:1", "old ends", "test.edge", "accepted", '["work_repeal"]'),
    )
    con.execute(
        "INSERT INTO family_boundary_effects VALUES (?,?,?,?,?,?,?,?,?)",
        ("boundary:1", 0, "work_repeal", "witness:repeal", "old ends", "test.repeal", "section:200", "predecessor_work", None),
    )
    con.execute(
        "INSERT INTO family_matches VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        ("boundary:1", 0, "section:1", None, "unmapped_predecessor", "unmapped_predecessor", "test.match", "{}", "[]", "old", None),
    )
    con.executemany(
        "INSERT INTO family_timeline_points VALUES (?,?,?,?,?,?,?,?,?,?)",
        [
            ("point:old", 0, None, "segment:1/2000", "origin", None, "baseline_hash", "h1", 1, None),
            ("point:new", 1, "2020-01-01", "segment:2/2020", "origin", None, "baseline_hash", "h2", 1, "boundary:1"),
        ],
    )
    con.commit()
    con.close()


def make_transition_dir(tmp_path: Path) -> Path:
    """Write a synthetic transition db using the viewer naming convention."""
    directory = tmp_path / "viewer-data"
    directory.mkdir(exist_ok=True)
    if not (directory / "9-2023.db").exists():
        make_synthetic_transition_db(directory / "9-2023.db")
    return directory
