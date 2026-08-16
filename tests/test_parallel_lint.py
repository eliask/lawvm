"""Tests for the language-neutral replay-artifact invariant lint."""
from __future__ import annotations

import json
import sqlite3
from io import StringIO
from pathlib import Path

from lawvm.ingest.parallel_text_witness import (
    InvariantSpec,
    KIND_CITATION,
    KIND_DATE,
    KIND_INTEGER,
)
from lawvm.tools.parallel_lint import (
    FAMILY_GRAPH_SCHEMA,
    TRANSITION_GRAPH_SCHEMA,
    discover_artifacts,
    run,
    select_pairs,
    scan_pair,
)
from lawvm.tools.parallel_lint import _node_projection_text


def _meta(conn: sqlite3.Connection, values: dict[str, object]) -> None:
    conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    conn.executemany(
        "INSERT INTO meta(key, value) VALUES (?, ?)",
        [(key, json.dumps(value, ensure_ascii=False)) for key, value in values.items()],
    )


def _write_transition(
    path: Path,
    *,
    work_id: str,
    language: str,
    text: str,
    parallel_projection: bool = False,
    extra_row: bool = False,
) -> None:
    conn = sqlite3.connect(path)
    _meta(
        conn,
        {
            "schema_version": TRANSITION_GRAPH_SCHEMA,
            "statute_id": work_id,
            "title": "Synthetic work",
            "jurisdiction": "synthetic",
            "lang": language,
            "change_dates": ["2020-01-01"],
        },
    )
    conn.execute(
        "CREATE TABLE active_at (date TEXT, address TEXT, content_hash TEXT)"
    )
    conn.execute(
        "CREATE TABLE content_blobs (content_hash TEXT PRIMARY KEY, content_json BLOB)"
    )
    rows = [("2020-01-01", "section:1", "h1")]
    if extra_row:
        rows.append(("2020-01-01", "section:2", "h2"))
    conn.executemany("INSERT INTO active_at VALUES (?, ?, ?)", rows)
    conn.execute(
        "INSERT INTO content_blobs VALUES (?, ?)",
        ("h1", json.dumps({"kind": "content", "text": text})),
    )
    if extra_row:
        conn.execute(
            "INSERT INTO content_blobs VALUES (?, ?)",
            ("h2", json.dumps({"kind": "content", "text": "stable"})),
        )
    if parallel_projection:
        conn.execute("CREATE TABLE parallel_findings (finding_id TEXT)")
    conn.commit()
    conn.close()


def _write_transition_units(
    path: Path,
    *,
    work_id: str,
    language: str,
    units: dict[str, str | dict[str, object]],
) -> None:
    conn = sqlite3.connect(path)
    _meta(
        conn,
        {
            "schema_version": TRANSITION_GRAPH_SCHEMA,
            "statute_id": work_id,
            "title": "Synthetic work",
            "jurisdiction": "synthetic",
            "lang": language,
            "change_dates": ["2020-01-01"],
        },
    )
    conn.execute("CREATE TABLE active_at (date TEXT, address TEXT, content_hash TEXT)")
    conn.execute(
        "CREATE TABLE content_blobs (content_hash TEXT PRIMARY KEY, content_json BLOB)"
    )
    rows: list[tuple[str, str, str]] = []
    blobs: list[tuple[str, str]] = []
    for index, (address, value) in enumerate(sorted(units.items())):
        content_hash = f"h{index}"
        rows.append(("2020-01-01", address, content_hash))
        node = (
            {"kind": "content", "text": value}
            if isinstance(value, str)
            else value
        )
        blobs.append((content_hash, json.dumps(node)))
    conn.executemany("INSERT INTO active_at VALUES (?, ?, ?)", rows)
    conn.executemany("INSERT INTO content_blobs VALUES (?, ?)", blobs)
    conn.commit()
    conn.close()


def _write_family(path: Path, *, language: str) -> None:
    conn = sqlite3.connect(path)
    _meta(
        conn,
        {
            "schema_version": FAMILY_GRAPH_SCHEMA,
            "family_id": f"{language}-family/synthetic",
            "lang": language,
            "jurisdiction": "synthetic",
        },
    )
    conn.execute(
        "CREATE TABLE family_segments ("
        "segment_id TEXT PRIMARY KEY, ordinal INTEGER, work_id TEXT, title TEXT, "
        "lang TEXT, change_dates TEXT)"
    )
    conn.execute(
        "INSERT INTO family_segments VALUES (?, ?, ?, ?, ?, ?)",
        ("segment:2020/1", 0, "2020/1", "Synthetic", language, '["2020-01-01"]'),
    )
    conn.execute(
        "CREATE TABLE segment_active_at (segment_id TEXT, date TEXT, address TEXT, content_hash TEXT)"
    )
    conn.execute(
        "CREATE TABLE segment_content_blobs (segment_id TEXT, content_hash TEXT, content_json BLOB)"
    )
    conn.execute(
        "CREATE TABLE segment_derivation_edges (segment_id TEXT, edge_id TEXT, "
        "target_ref TEXT, PRIMARY KEY (segment_id, edge_id, target_ref))"
    )
    conn.execute(
        "CREATE TABLE segment_derivation_assessments (segment_id TEXT, assessment_id TEXT, "
        "PRIMARY KEY (segment_id, assessment_id))"
    )
    conn.execute(
        "CREATE TABLE segment_derivation_residuals (segment_id TEXT, residual_id TEXT, "
        "occurrence_index INTEGER, PRIMARY KEY (segment_id, residual_id, occurrence_index))"
    )
    conn.execute(
        "INSERT INTO segment_active_at VALUES (?, ?, ?, ?)",
        ("segment:2020/1", "2020-01-01", "section:1", "h1"),
    )
    conn.execute(
        "INSERT INTO segment_content_blobs VALUES (?, ?, ?)",
        (
            "segment:2020/1",
            "h1",
            json.dumps({"kind": "content", "text": "(7/2020)"}),
        ),
    )
    conn.commit()
    conn.close()


def test_pairwise_selection_supports_more_than_two_languages(tmp_path: Path) -> None:
    _write_transition(tmp_path / "fi.db", work_id="2020/1", language="fi", text="(7/2020)")
    _write_transition(tmp_path / "sv.db", work_id="2020/1", language="sv", text="(8/2020)")
    _write_transition(tmp_path / "de.db", work_id="2020/1", language="de", text="(9/2020)")
    discovered = discover_artifacts(tmp_path)
    selection = select_pairs(discovered.artifacts)
    assert [pair.pair_id for pair in selection.pairs] == [
        "2020/1:de<->fi",
        "2020/1:de<->sv",
        "2020/1:fi<->sv",
    ]
    reference = select_pairs(
        discovered.artifacts,
        languages=("fi", "sv", "de"),
        reference_language="fi",
    )
    assert [pair.pair_id for pair in reference.pairs] == [
        "2020/1:fi<->de",
        "2020/1:fi<->sv",
    ]


def test_family_db_is_expanded_to_segment_expressions(tmp_path: Path) -> None:
    _write_family(tmp_path / "fi-family.db", language="fi")
    _write_family(tmp_path / "de-family.db", language="de")
    discovered = discover_artifacts(tmp_path)
    assert not discovered.diagnostics
    assert {(item.work_id, item.language, item.segment_id) for item in discovered.artifacts} == {
        ("2020/1", "fi", "segment:2020/1"),
        ("2020/1", "de", "segment:2020/1"),
    }
    pair = select_pairs(discovered.artifacts).pairs[0]
    result = scan_pair(
        pair,
        spec=InvariantSpec(name="citation", compare_kinds=(KIND_CITATION,)),
    )
    assert result.findings == ()


def test_legacy_family_v1_remains_read_only_compatible(tmp_path: Path) -> None:
    path = tmp_path / "legacy-family.db"
    _write_family(path, language="fi")
    with sqlite3.connect(path) as conn:
        conn.execute(
            "UPDATE meta SET value = ? WHERE key = 'schema_version'",
            (json.dumps("statute-family-graph.v1"),),
        )
        conn.execute("DROP TABLE segment_derivation_edges")
        conn.execute("DROP TABLE segment_derivation_assessments")
        conn.execute("DROP TABLE segment_derivation_residuals")
    discovered = discover_artifacts(tmp_path)
    assert not discovered.diagnostics
    assert discovered.artifacts[0].schema_version == "statute-family-graph.v1"


def test_scan_reports_invariant_candidates_and_keeps_date_equivalence(tmp_path: Path) -> None:
    _write_transition(
        tmp_path / "fi.db",
        work_id="2020/1",
        language="fi",
        text="(7/2020) 42 2020-01-01",
    )
    _write_transition(
        tmp_path / "sv.db",
        work_id="2020/1",
        language="sv",
        text="(8/2020) 43 1.1.2020",
    )
    discovered = discover_artifacts(tmp_path)
    pair = select_pairs(discovered.artifacts).pairs[0]
    result = scan_pair(
        pair,
        spec=InvariantSpec(
            name="all",
            compare_kinds=(KIND_CITATION, KIND_INTEGER, KIND_DATE),
        ),
    )
    assert {(item.disagreement.kind, item.disagreement.canonical) for item in result.findings} == {
        (KIND_CITATION, "7/20"),
        (KIND_CITATION, "8/20"),
        (KIND_INTEGER, "42"),
        (KIND_INTEGER, "43"),
    }


def test_scan_compares_only_the_deepest_pair_frontier(tmp_path: Path) -> None:
    _write_transition_units(
        tmp_path / "fi.db",
        work_id="2020/1",
        language="fi",
        units={
            "section:1": "parent (7/2020)",
            "section:1/subsection:1": "child (7/2020)",
        },
    )
    _write_transition_units(
        tmp_path / "sv.db",
        work_id="2020/1",
        language="sv",
        units={
            "section:1": "parent (8/2020)",
            "section:1/subsection:1": "child (8/2020)",
        },
    )
    pair = select_pairs(discover_artifacts(tmp_path).artifacts).pairs[0]
    result = scan_pair(
        pair,
        spec=InvariantSpec(name="citation", compare_kinds=(KIND_CITATION,)),
    )
    assert result.compared_addresses == 1
    assert {(item.address, item.granularity) for item in result.findings} == {
        ("section:1/subsection:1", "subsection"),
    }


def test_scan_does_not_mix_parent_with_finer_counterpart(tmp_path: Path) -> None:
    _write_transition_units(
        tmp_path / "fi.db",
        work_id="2020/1",
        language="fi",
        units={"section:1": "parent (7/2020)"},
    )
    _write_transition_units(
        tmp_path / "sv.db",
        work_id="2020/1",
        language="sv",
        units={
            "section:1": "parent (8/2020)",
            "section:1/subsection:1": "child (9/2020)",
        },
    )
    pair = select_pairs(discover_artifacts(tmp_path).artifacts).pairs[0]
    result = scan_pair(
        pair,
        spec=InvariantSpec(name="citation", compare_kinds=(KIND_CITATION,)),
    )
    assert result.compared_addresses == 0
    assert result.findings == ()


def test_projection_excludes_num_and_structural_text() -> None:
    node = {
        "kind": "subsection",
        "label": "2",
        "text": "",
        "children": [
            {"kind": "num", "label": None, "text": "2)", "children": []},
            {"kind": "heading", "label": None, "text": "Heading", "children": []},
            {"kind": "content", "label": None, "text": "Euroopan komission ohje.", "children": []},
        ],
    }
    assert _node_projection_text(node) == "Euroopan komission ohje."


def test_scan_expands_subsection_blob_to_deepest_body_units(tmp_path: Path) -> None:
    def subsection(citation: str) -> dict[str, object]:
        return {
            "kind": "subsection",
            "label": "2",
            "text": "",
            "children": [
                {"kind": "num", "label": None, "text": "2)", "children": []},
                {
                    "kind": "paragraph",
                    "label": "1",
                    "text": "",
                    "children": [
                        {"kind": "num", "label": None, "text": "1)", "children": []},
                        {"kind": "content", "label": None, "text": citation, "children": []},
                    ],
                },
                {
                    "kind": "paragraph",
                    "label": "2",
                    "text": "",
                    "children": [
                        {"kind": "num", "label": None, "text": "2)", "children": []},
                        {"kind": "content", "label": None, "text": "stable", "children": []},
                    ],
                },
            ],
        }

    _write_transition_units(
        tmp_path / "fi.db",
        work_id="2020/1",
        language="fi",
        units={"section:1/subsection:2": subsection("(7/2020)")},
    )
    _write_transition_units(
        tmp_path / "sv.db",
        work_id="2020/1",
        language="sv",
        units={"section:1/subsection:2": subsection("(8/2020)")},
    )
    pair = select_pairs(discover_artifacts(tmp_path).artifacts).pairs[0]
    result = scan_pair(
        pair,
        spec=InvariantSpec(name="citation", compare_kinds=(KIND_CITATION,)),
    )
    assert result.compared_addresses == 2
    assert {(item.address, item.granularity) for item in result.findings} == {
        ("section:1/subsection:2/paragraph:1", "paragraph"),
    }


def test_run_streams_jsonl_and_summary(tmp_path: Path) -> None:
    _write_transition(tmp_path / "fi.db", work_id="2020/1", language="fi", text="(7/2020)")
    _write_transition(tmp_path / "sv.db", work_id="2020/1", language="sv", text="(8/2020)")
    output = StringIO()
    summary = run(
        tmp_path,
        languages=("fi", "sv"),
        workers=1,
        output=output,
    )
    records = [json.loads(line) for line in output.getvalue().splitlines()]
    assert summary.pairs_scanned == 1
    assert summary.findings == 2
    assert all(record["record_schema"] == "lawvm.parallel-lint-record.v1" for record in records)


def test_invalid_schema_is_a_typed_discovery_diagnostic(tmp_path: Path) -> None:
    path = tmp_path / "unsupported.db"
    conn = sqlite3.connect(path)
    _meta(conn, {"schema_version": "not-a-replay-schema"})
    conn.commit()
    conn.close()
    discovered = discover_artifacts(tmp_path)
    assert discovered.artifacts == ()
    assert [item.code for item in discovered.diagnostics] == [
        "parallel_lint_artifact_invalid"
    ]
