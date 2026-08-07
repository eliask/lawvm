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


def make_synthetic_transition_db(path: Path) -> None:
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
        """
    )
    meta_rows = {
        "statute_id": "9/2023",
        "title": "Luonnonsuojelulaki",
        "jurisdiction": "fi",
        "lang": "fi",
        "schema_version": "transition-graph.v1",
        "change_dates": ["2023-06-01", "2024-01-01"],
    }
    for key, value in meta_rows.items():
        con.execute("INSERT INTO meta VALUES (?, ?)", (key, json.dumps(value)))
    transitions = [
        ("t1", 1, "2023-06-01", None, "set_subtree", "section:1", "h0", "h1", None, "insert", "insert", "a/2022", "", "A 1/2022", None),
        ("t2", 2, "2024-01-01", None, "set_subtree", "section:1", "h1", "h2", None, "amend", "amend", "b/2023", "", "B 2/2023", None),
    ]
    for row in transitions:
        con.execute("INSERT INTO transitions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", row)
    active_at = [
        ("2023-06-01", "section:1", "HASH1", "t1"),
        ("2024-01-01", "section:1", "HASH2", "t2"),
    ]
    for date, address, content_hash, transition_id in active_at:
        con.execute("INSERT INTO active_at VALUES (?,?,?,?)", (date, address, content_hash, transition_id))
    checkpoints = [
        ("2023-06-01", "", "root1", 1),
        ("2024-01-01", "", "root2", 1),
    ]
    for date, prefix, tree_hash, count in checkpoints:
        con.execute("INSERT INTO checkpoints VALUES (?,?,?,?)", (date, prefix, tree_hash, count))
    con.commit()
    con.close()


def make_transition_dir(tmp_path: Path) -> Path:
    """Write a synthetic transition db using the viewer naming convention."""
    directory = tmp_path / "viewer-data"
    directory.mkdir()
    make_synthetic_transition_db(directory / "9-2023.db")
    return directory
