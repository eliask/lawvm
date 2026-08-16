"""Synthetic accounting tests for the generic viewer-corpus export command."""

from __future__ import annotations

import json
import sqlite3
import dataclasses
import hashlib
from concurrent.futures import Future
from pathlib import Path

import pytest

from lawvm.tools import export_viewer_corpus as exporter
from lawvm.tools.export_transition_graph import ExportStats
from lawvm.tools.transition_graph_jurisdictions import transition_graph_task_scope
from lawvm.finland import title_metadata
from tests.api_support import (
    FixtureCatalog,
    FixtureCatalogError,
    FixtureResolutionStatus,
    FixtureSpec,
    make_synthetic_family_db,
    make_synthetic_transition_db,
)


def _api_viewer_fixture_catalog() -> FixtureCatalog:
    root = Path(__file__).resolve().parents[1]
    return FixtureCatalog.from_file(
        root / "tests" / "data" / "api_viewer_fixture_catalog_v1.json",
        root=root,
    )


def test_api_viewer_fixture_catalog_is_explicit_and_content_bound() -> None:
    catalog = _api_viewer_fixture_catalog()
    assert catalog.catalog_id == "lawvm.api_viewer_minimal.v1"
    assert catalog.entry_manifest_root == "d7b7d62608a7996e3124b32f90a22159143f1c11b44b4eb9fc0ec29f04e1ed49"

    resolutions = tuple(catalog.resolve(entry.fixture_id) for entry in catalog.entries)
    assert all(result.status is FixtureResolutionStatus.AVAILABLE for result in resolutions)
    assert {entry.purpose for entry in catalog.entries} == {
        "api_wire_fixture",
        "fi_timeline_identity",
        "viewer_manifest",
    }
    api_fixture = catalog.resolve("api.synthetic_release")
    assert api_fixture.path is not None
    payload = json.loads(api_fixture.path.read_text(encoding="utf-8"))
    assert payload["schema"] == "lawvm.api.fixture.v1"
    assert payload["work_id"] == "9/2023"


def test_fixture_catalog_reports_missing_and_tampered_content_without_scanning(tmp_path: Path) -> None:
    good = tmp_path / "good.json"
    good.write_bytes(b"good")
    expected = hashlib.sha256(b"good").hexdigest()
    catalog = FixtureCatalog.from_entries(
        tmp_path,
        catalog_id="test.fixture_catalog",
        entries=(
            FixtureSpec(
                fixture_id="tampered",
                purpose="negative",
                relative_path="good.json",
                sha256=expected,
                byte_length=4,
            ),
        ),
    )
    good.write_bytes(b"bad!")
    tampered = catalog.resolve("tampered")
    assert tampered.status is FixtureResolutionStatus.MISMATCH
    assert tampered.reason == "FIXTURE_CONTENT_MISMATCH"
    missing = catalog.resolve("not-declared")
    assert missing.status is FixtureResolutionStatus.UNAVAILABLE
    assert missing.reason == "FIXTURE_ID_NOT_DECLARED"

    unavailable_catalog = FixtureCatalog.from_entries(
        tmp_path,
        catalog_id="test.unavailable",
        entries=(
            FixtureSpec(
                fixture_id="declared-but-missing",
                purpose="negative",
                relative_path="missing.json",
                sha256=expected,
                byte_length=4,
            ),
        ),
    )
    unavailable = unavailable_catalog.resolve("declared-but-missing")
    assert unavailable.status is FixtureResolutionStatus.UNAVAILABLE
    assert unavailable.reason == "FIXTURE_CONTENT_UNAVAILABLE"


def test_fixture_catalog_rejects_duplicate_ids_and_accepts_entry_permutation(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[1]
    source = root / "tests" / "data" / "api_viewer_fixture_catalog_v1.json"
    raw = json.loads(source.read_text(encoding="utf-8"))
    raw["entries"] = list(reversed(raw["entries"]))
    permuted = tmp_path / "permuted.json"
    permuted.write_text(json.dumps(raw), encoding="utf-8")
    catalog = FixtureCatalog.from_file(permuted, root=root)
    assert tuple(entry.fixture_id for entry in catalog.entries) == tuple(
        sorted(entry.fixture_id for entry in catalog.entries)
    )

    entry = catalog.entries[0]
    with pytest.raises(FixtureCatalogError, match="duplicate fixture_id"):
        FixtureCatalog.from_entries(
            tmp_path,
            catalog_id="test.duplicate",
            entries=(entry, entry),
        )


def test_fixture_catalog_rejects_symlink_escape_and_manifest_root_tamper(tmp_path: Path) -> None:
    outside = tmp_path.parent / "fixture-catalog-outside.json"
    outside.write_bytes(b"outside")
    link = tmp_path / "declared.json"
    link.symlink_to(outside)
    catalog = FixtureCatalog.from_entries(
        tmp_path,
        catalog_id="test.escape",
        entries=(
            FixtureSpec(
                fixture_id="escape",
                purpose="negative",
                relative_path="declared.json",
                sha256=hashlib.sha256(b"outside").hexdigest(),
                byte_length=7,
            ),
        ),
    )
    escaped = catalog.resolve("escape")
    assert escaped.status is FixtureResolutionStatus.MISMATCH
    assert escaped.reason == "FIXTURE_PATH_ESCAPES_ROOT"

    manifest = json.loads(
        (Path(__file__).resolve().parent / "data" / "api_viewer_fixture_catalog_v1.json").read_text(
            encoding="utf-8"
        )
    )
    manifest["entry_manifest_root"] = "0" * 64
    tampered = tmp_path / "tampered-catalog.json"
    tampered.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(FixtureCatalogError, match="entry_manifest_root"):
        FixtureCatalog.from_file(tampered, root=Path(__file__).resolve().parents[1])


def _stats(path: Path, work_id: str) -> ExportStats:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(f"{work_id}\n".encode())
    return ExportStats(
        statute_id=work_id,
        title=f"Title {work_id}",
        slice_prefix="",
        granularity="subsection",
        n_change_dates=2,
        n_transitions=3,
        n_content_blobs=1,
        n_content_blob_inserts_attempted=1,
        n_checkpoints=2,
        n_active_at_rows=1,
        n_initial_state_rows=1,
        n_display_nodes=1,
        n_source_artifacts=1,
        n_edges=0,
        n_evidence_events=0,
        n_lawvm_interlinks=0,
        n_lawvm_interlink_targets=0,
        n_lawvm_surface_overlays=0,
        n_derivation_edges=0,
        db_path=str(path),
        db_size_bytes=path.stat().st_size,
        replay_seconds=0.0,
    )


def test_work_list_accepts_json_csv_and_lines(tmp_path: Path) -> None:
    lines = tmp_path / "works.txt"
    lines.write_text("# comment\n2000/2\n2000/1\n", encoding="utf-8")
    assert exporter._read_work_list(lines) == ("1/2000", "2/2000")

    csv_path = tmp_path / "works.csv"
    csv_path.write_text("sid,n\n2001/4,1\n", encoding="utf-8")
    assert exporter._read_work_list(csv_path) == ("4/2001",)

    json_path = tmp_path / "works.json"
    json_path.write_text(json.dumps({"statutes": [{"work_id": "2002/8"}]}), encoding="utf-8")
    assert exporter._read_work_list(json_path) == ("8/2002",)

    headerless = tmp_path / "census.csv"
    headerless.write_text("1,1,2003/9\n", encoding="utf-8")
    assert exporter._read_work_list(headerless) == ("9/2003",)


def test_finnish_work_ids_accept_both_publisher_and_engine_orderings() -> None:
    # The viewer selector uses Finlex's number/year presentation, while the
    # corpus locator uses year/number.  The exporter must canonicalize either
    # spelling without padding the statute number into a different identity.
    assert exporter._canonical_fi_work_id("301/2004") == "301/2004"
    assert exporter._canonical_fi_work_id("2004/301") == "301/2004"
    assert exporter._canonical_fi_work_id("9/2023") == "9/2023"
    assert exporter._canonical_fi_work_id("2023/9") == "9/2023"


def test_swedish_viewer_runner_uses_fi_johtolause_sv_payload_lane(monkeypatch) -> None:
    """The viewer's SV artifact must use FI effects with an SV body.

    This is a production-path guard rather than a constructor-only assertion:
    invoking the runner must pass the typed expression lane into the replay
    seam.  Without it, a regenerated viewer DB can silently revert to the
    native-FI runner or a raw-SV structural replay, recreating the stale
    one-sided addresses in the bundled 301/2004 artifact.
    """

    from lawvm.finland import transition_graph_replay
    from lawvm.finland.expression_lane import FinlandExpressionLane
    from lawvm.finland.language import FinlandExpressionLanguage

    marker = object()
    observed: dict[str, object] = {}

    def fake_replay(statute_id: str, *, profile, expression_lane=None):
        observed["statute_id"] = statute_id
        observed["profile"] = profile
        observed["expression_lane"] = expression_lane
        return marker

    monkeypatch.setattr(
        transition_graph_replay,
        "run_fi_transition_graph_replay",
        fake_replay,
    )

    runner = exporter._fi_runner_for("sv")
    profile = object()
    assert runner("2004/301", profile=profile) is marker
    assert observed["statute_id"] == "2004/301"
    assert observed["profile"] is profile
    lane = observed["expression_lane"]
    assert isinstance(lane, FinlandExpressionLane)
    assert lane.operation_language is FinlandExpressionLanguage.FI
    assert lane.payload_language is FinlandExpressionLanguage.SV
    assert lane.rule_id == "fi.expression_lane.fi_johtolause_payload_body.v1"
    assert lane.allow_missing_payload_source is True


def test_artifact_paths_are_sharded_by_jurisdiction_and_year() -> None:
    assert exporter._artifact_db_path(
        Path("/tmp/viewer-data"),
        work_id="301/2004",
        language="fi",
        jurisdiction="fi",
    ) == Path("/tmp/viewer-data/fi/2004/fi-301-2004.db")
    assert exporter._artifact_db_path(
        Path("/tmp/viewer-data"),
        work_id="ukpga/1998/42",
        language="en",
        jurisdiction="uk",
    ) == Path("/tmp/viewer-data/uk/1998/en-ukpga-1998-42.db")
    with pytest.raises(ValueError, match="VIEWER_ARTIFACT_SHARD_YEAR_UNRESOLVED"):
        exporter._artifact_db_path(
            Path("/tmp/viewer-data"),
            work_id="not-a-statute-id",
            language="fi",
            jurisdiction="fi",
        )


def test_all_scope_enumerates_each_finlex_expression_lane_from_archive(monkeypatch) -> None:
    class FakeStore:
        def list_expression_statute_ids(self, language: str) -> list[str]:
            return {
                "fi": ["2026/312", "2020/1"],
                "sv": ["2020/1", "2026/98"],
            }[language]

        def list_statute_ids(self) -> list[str]:
            raise AssertionError("all-scope enumeration must use explicit expression lanes")

    from lawvm.finland import corpus

    monkeypatch.setattr(corpus, "get_corpus_store", lambda readonly=True: FakeStore())
    result = exporter._work_ids_by_language(
        jurisdiction="fi",
        languages=("fi", "sv"),
        scope="all",
        work_list=None,
    )
    assert result == {
        "fi": ("1/2020", "312/2026"),
        "sv": ("1/2020", "98/2026"),
    }


def test_all_scope_does_not_use_finnish_lane_as_swedish_fallback(monkeypatch) -> None:
    class LegacyStore:
        def list_statute_ids(self) -> list[str]:
            return ["2020/1"]

    from lawvm.finland import corpus

    monkeypatch.setattr(corpus, "get_corpus_store", lambda readonly=True: LegacyStore())
    with pytest.raises(ValueError, match="explicit expression enumerator"):
        exporter.enumerate_work_ids(
            jurisdiction="fi",
            scope="all",
            work_list=None,
            language="sv",
        )


def test_finlex_title_metadata_reads_only_requested_expression(monkeypatch) -> None:
    class FakeCorpus:
        def read_source_expression(self, ref):
            assert ref.language.value == "sv"
            return b"<act><preface><docTitle> Samisk <i>spraklag</i> </docTitle></preface></act>"

    monkeypatch.setattr(title_metadata, "get_corpus", lambda: FakeCorpus())
    result = title_metadata.finlex_title_metadata("1086/2003", "sv")
    assert result.title == "Samisk spraklag"
    assert result.source == "finlex_source_expression"
    assert result.status == "available"
    assert result.locator == "finlex://sd/2003/1086/swe/main.xml"


def test_finlex_title_metadata_keeps_source_absence_explicit(monkeypatch) -> None:
    class FakeCorpus:
        def read_source_expression(self, _ref):
            return None

    monkeypatch.setattr(title_metadata, "get_corpus", lambda: FakeCorpus())
    result = title_metadata.finlex_title_metadata("1086/2003", "sv")
    assert result.title is None
    assert result.source == "replay_bundle"
    assert result.status == "finlex_source_expression_unavailable"


def test_finlex_title_metadata_keeps_malformed_source_explicit(monkeypatch) -> None:
    class FakeCorpus:
        def read_source_expression(self, _ref):
            return b"<act><preface>"

    monkeypatch.setattr(title_metadata, "get_corpus", lambda: FakeCorpus())
    result = title_metadata.finlex_title_metadata("1086/2003", "sv")
    assert result.title is None
    assert result.source == "replay_bundle"
    assert result.status == "finlex_source_expression_title_unavailable"


def test_export_writes_manifest_and_accounts_failed_language_job(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(
        exporter,
        "_work_ids_by_language",
        lambda **_: {"fi": ("2000/1",), "sv": ("2000/1",)},
    )
    adapter = exporter._adapter_for("fi")
    monkeypatch.setattr(
        exporter,
        "_profile_for_jurisdiction",
        lambda *_args: (adapter, object()),
    )
    monkeypatch.setattr(
        exporter,
        "_runner_for_jurisdiction",
        lambda *_args: object(),
    )

    def fake_export(_work_id, out_path, **_kwargs):
        if "sv-" in out_path.name:
            raise RuntimeError("synthetic Swedish source missing")
        return _stats(Path(out_path), "2000/1")

    monkeypatch.setattr(exporter, "export_transition_graph", fake_export)
    manifest = tmp_path / "manifest.json"
    result = exporter.export_viewer_corpus(
        out_dir=tmp_path / "db",
        manifest_path=manifest,
        languages=("fi", "sv"),
        workers=1,
    )
    assert result.requested_count == 2
    assert result.exported_count == 1
    assert result.failure_count == 1
    payload = json.loads(manifest.read_text(encoding="utf-8"))
    assert payload["schema"] == "lawvm.viewer-manifest.v2"
    assert payload["artifact_layout"] == "jurisdiction-year-sharded.v1"
    assert payload["statutes"][0]["statute_id"] == "2000/1"
    assert payload["statutes"][0]["db"] == "db/fi/2000/fi-2000-1.db"
    assert payload["failures"][0]["language"] == "sv"


def test_export_groups_language_artifacts_under_one_selector(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(
        exporter,
        "_work_ids_by_language",
        lambda **_: {"fi": ("2000/1",), "sv": ("2000/1",)},
    )
    adapter = dataclasses.replace(
        exporter._adapter_for("fi"),
        title_resolver=lambda _work_id, language: exporter.ExportTitleMetadata(
            title=f"Source title {language}",
            source="test_source_expression",
            status="available",
        ),
    )
    monkeypatch.setattr(
        exporter,
        "_profile_for_jurisdiction",
        lambda *_args: (adapter, object()),
    )
    monkeypatch.setattr(exporter, "_runner_for_jurisdiction", lambda *_args: object())

    def fake_export(_work_id, out_path, **_kwargs):
        return _stats(Path(out_path), "2000/1")

    monkeypatch.setattr(exporter, "export_transition_graph", fake_export)
    manifest = tmp_path / "manifest.json"
    result = exporter.export_viewer_corpus(
        out_dir=tmp_path / "db",
        manifest_path=manifest,
        languages=("fi", "sv"),
        workers=1,
    )

    assert result.exported_count == 2
    payload = json.loads(manifest.read_text(encoding="utf-8"))
    assert payload["manifest_entry_count"] == 1
    assert [row["statute_id"] for row in payload["statutes"]] == ["2000/1"]
    expressions = payload["statutes"][0]["expressions"]
    assert [row["statute_id"] for row in expressions] == ["2000/1~sv"]
    assert expressions[0]["lang"] == "sv"
    assert expressions[0]["title"] == "Source title sv"
    assert expressions[0]["title_source"] == "test_source_expression"


def test_language_only_group_still_uses_canonical_picker_id(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(
        exporter,
        "_work_ids_by_language",
        lambda **_: {"sv": ("2000/1",)},
    )
    adapter = dataclasses.replace(
        exporter._adapter_for("fi"),
        title_resolver=lambda _work_id, language: exporter.ExportTitleMetadata(
            title=f"Source title {language}", source="test", status="available",
        ),
    )
    monkeypatch.setattr(exporter, "_profile_for_jurisdiction", lambda *_args: (adapter, object()))
    monkeypatch.setattr(exporter, "_runner_for_jurisdiction", lambda *_args: object())
    monkeypatch.setattr(exporter, "export_transition_graph", lambda _id, path, **_: _stats(Path(path), "2000/1"))
    manifest = tmp_path / "manifest.json"
    exporter.export_viewer_corpus(
        out_dir=tmp_path / "db", manifest_path=manifest, languages=("sv",), workers=1,
    )
    payload = json.loads(manifest.read_text(encoding="utf-8"))
    assert [row["statute_id"] for row in payload["statutes"]] == ["2000/1"]
    assert payload["statutes"][0]["lang"] == "sv"


def test_dry_run_is_non_mutating_and_reports_job_count(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(
        exporter,
        "_work_ids_by_language",
        lambda **_: {"fi": ("2000/1", "2000/2")},
    )
    manifest = tmp_path / "manifest.json"
    result = exporter.export_viewer_corpus(
        out_dir=tmp_path / "db",
        manifest_path=manifest,
        languages=("fi",),
        dry_run=True,
        workers=1,
    )
    assert result.requested_count == 2
    assert not manifest.exists()
    assert not (tmp_path / "db").exists()


def _write_reusable_db(path: Path, *, work_id: str = "2000/1", language: str = "fi") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
        values = {
            "schema_version": "transition-graph.v1",
            "statute_id": work_id,
            "title": f"Reusable {work_id}",
            "lang": language,
            "change_dates": ["2000-01-01"],
        }
        conn.executemany(
            "INSERT INTO meta(key, value) VALUES (?, ?)",
            [(key, json.dumps(value)) for key, value in values.items()],
        )


def test_skip_existing_reuses_valid_db_without_double_counting(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(
        exporter,
        "_work_ids_by_language",
        lambda **_: {"fi": ("2000/1",)},
    )
    out_dir = tmp_path / "db"
    _write_reusable_db(out_dir / "fi" / "2000" / "fi-2000-1.db")
    manifest = tmp_path / "manifest.json"
    result = exporter.export_viewer_corpus(
        out_dir=out_dir,
        manifest_path=manifest,
        languages=("fi",),
        skip_existing=True,
        workers=1,
    )
    assert result.requested_count == 1
    assert result.exported_count == 0
    assert result.reused_count == 1
    assert result.skipped_count == 1
    assert result.failure_count == 0
    payload = json.loads(manifest.read_text(encoding="utf-8"))
    assert payload["requested_count"] == payload["newly_exported_count"] + payload["reused_count"] + payload["failure_count"]
    assert payload["manifest_entry_count"] == 1
    assert len(payload["statutes"]) == 1


def test_skip_existing_invalid_db_is_failure_not_reuse(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(
        exporter,
        "_work_ids_by_language",
        lambda **_: {"fi": ("2000/1",)},
    )
    out_dir = tmp_path / "db"
    invalid_path = out_dir / "fi" / "2000" / "fi-2000-1.db"
    invalid_path.parent.mkdir(parents=True)
    invalid_path.write_bytes(b"not sqlite")
    manifest = tmp_path / "manifest.json"
    result = exporter.export_viewer_corpus(
        out_dir=out_dir,
        manifest_path=manifest,
        languages=("fi",),
        skip_existing=True,
        workers=1,
    )
    assert result.requested_count == 1
    assert result.exported_count == 0
    assert result.reused_count == 0
    assert result.skipped_count == 0
    assert result.failure_count == 1
    payload = json.loads(manifest.read_text(encoding="utf-8"))
    assert payload["manifest_entry_count"] == 0
    assert payload["failures"][0]["error_type"] in {"DatabaseError", "OperationalError"}


def test_flat_artifact_is_not_reused_after_layout_cutover(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(
        exporter,
        "_work_ids_by_language",
        lambda **_: {"fi": ("2000/1",)},
    )
    adapter = exporter._adapter_for("fi")
    monkeypatch.setattr(
        exporter,
        "_profile_for_jurisdiction",
        lambda *_args: (adapter, object()),
    )
    monkeypatch.setattr(exporter, "_runner_for_jurisdiction", lambda *_args: object())
    monkeypatch.setattr(
        exporter,
        "export_transition_graph",
        lambda _work_id, path, **_: _stats(Path(path), "2000/1"),
    )
    out_dir = tmp_path / "db"
    legacy_path = out_dir / "fi-2000-1.db"
    _write_reusable_db(legacy_path)

    result = exporter.export_viewer_corpus(
        out_dir=out_dir,
        manifest_path=tmp_path / "manifest.json",
        languages=("fi",),
        skip_existing=True,
        workers=1,
    )

    assert result.reused_count == 0
    assert result.exported_count == 1
    assert (out_dir / "fi" / "2000" / "fi-2000-1.db").exists()
    assert legacy_path.exists()


def _write_parallel_expression_db(
    path: Path,
    text: str,
    language: str,
    *,
    dates: tuple[str, ...] = ("2020-01-01",),
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    node = {"kind": "section", "label": "1", "text": text, "children": []}
    blob = json.dumps(node, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    content_hash = hashlib.sha256(blob).hexdigest()
    with sqlite3.connect(path) as conn:
        conn.executescript(
            "CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);"
            "CREATE TABLE content_blobs (content_hash TEXT PRIMARY KEY, content_json BLOB);"
            "CREATE TABLE active_at (date TEXT, address TEXT, content_hash TEXT, transition_id TEXT);"
        )
        conn.executemany(
            "INSERT INTO meta(key, value) VALUES (?, ?)",
            [
                ("schema_version", json.dumps("transition-graph.v1")),
                ("statute_id", json.dumps("1/2000")),
                ("title", json.dumps("Synthetic act")),
                ("lang", json.dumps(language)),
                ("change_dates", json.dumps(list(dates))),
            ],
        )
        conn.execute(
            "INSERT INTO content_blobs(content_hash, content_json) VALUES (?, ?)",
            (content_hash, blob),
        )
        conn.execute(
            "INSERT INTO active_at(date, address, content_hash, transition_id) VALUES (?, ?, ?, ?)",
            (dates[0], "section:1", content_hash, ""),
        )


def test_parallel_projection_is_quiet_for_matching_sets_and_warns_for_differences(
    tmp_path: Path,
) -> None:
    left_path = tmp_path / "fi.db"
    right_path = tmp_path / "sv.db"
    _write_parallel_expression_db(left_path, "A + B ≥ 10; 2026-01-01; 12,5; 42", "fi")
    _write_parallel_expression_db(right_path, "B + A ≥ 10; 2.1.2026; 13,5; 43", "sv")
    entries: list[dict[str, object]] = [
        {"jurisdiction": "fi", "work_id": "1/2000", "lang": "fi", "db": "fi.db"},
        {"jurisdiction": "fi", "work_id": "1/2000", "lang": "sv", "db": "sv.db"},
    ]
    written = exporter._attach_parallel_findings(
        entries, manifest_path=tmp_path / "manifest.json", default_language="fi",
    )
    assert written > 0
    with sqlite3.connect(left_path) as conn:
        rows = conn.execute(
            "SELECT kind, canonical, present_in, absent_from FROM parallel_findings "
            "ORDER BY kind, canonical, present_in"
        ).fetchall()
    assert {row[0] for row in rows} == {"decimal", "date", "integer"}
    assert all(row[2] in {"fi", "sv"} and row[3] in {"fi", "sv"} for row in rows)

    # Replacing both expression texts with the same invariant sets removes all
    # rows; order and date punctuation alone do not create a warning.
    _write_parallel_expression_db(left_path, "A + B ≥ 10; 2026-01-01; 12,5; 42", "fi")
    _write_parallel_expression_db(right_path, "B + A ≥ 10; 1.1.2026; 12,5; 42", "sv")
    exporter._attach_parallel_findings(
        entries, manifest_path=tmp_path / "manifest.json", default_language="fi",
    )
    with sqlite3.connect(left_path) as conn:
        assert conn.execute("SELECT count(*) FROM parallel_findings").fetchone() == (0,)


def test_effective_clock_mismatch_is_recorded_as_work_clock_assumption(
    tmp_path: Path, monkeypatch,
) -> None:
    """A language gap does not discard an otherwise usable paired artifact."""

    monkeypatch.setattr(
        exporter,
        "_work_ids_by_language",
        lambda **_: {"fi": ("1/2000",), "sv": ("1/2000",)},
    )
    out_dir = tmp_path / "db"
    _write_parallel_expression_db(
        out_dir / "fi" / "2000" / "fi-1-2000.db", "FI", "fi", dates=("2000-01-01",),
    )
    _write_parallel_expression_db(
        out_dir / "fi" / "2000" / "sv-1-2000.db", "SV", "sv", dates=("1999-12-01",),
    )
    manifest = tmp_path / "manifest.json"
    result = exporter.export_viewer_corpus(
        out_dir=out_dir,
        manifest_path=manifest,
        languages=("fi", "sv"),
        skip_existing=True,
        workers=1,
    )

    assert result.requested_count == 2
    assert result.reused_count == 2
    assert result.exported_count == 0
    assert result.failure_count == 0
    payload = json.loads(manifest.read_text(encoding="utf-8"))
    assert payload["manifest_entry_count"] == 1
    assert payload["clock_assumptions"][0]["rule_id"] == "viewer.expression_work_clock_assumption.v1"
    assert payload["clock_assumptions"][0]["work_id"] == "1/2000"
    sv_meta = out_dir / "fi" / "2000" / "sv-1-2000.db"
    with sqlite3.connect(sv_meta) as conn:
        meta = dict(conn.execute("SELECT key, value FROM meta"))
    assert json.loads(meta["change_dates"]) == ["1999-12-01", "2000-01-01"]
    gaps = json.loads(meta["source_gaps"])
    assert any(
        gap["code"] == "viewer.expression_work_clock_checkpoint_gap.v1"
        and gap["effective_date"] == "2000-01-01"
        for gap in gaps
    )
    for row in [*payload["statutes"], *payload["statutes"][0]["expressions"]]:
        artifact = manifest.parent / row["db"]
        assert row["artifact_size_bytes"] == artifact.stat().st_size
        assert row["artifact_sha256"] == hashlib.sha256(artifact.read_bytes()).hexdigest()
    assert payload["requested_count"] == (
        payload["newly_exported_count"]
        + payload["reused_count"]
        + payload["failure_count"]
    )


def test_family_db_is_composed_as_explicit_manifest_entry(tmp_path: Path) -> None:
    out_dir = tmp_path / "db"
    out_dir.mkdir()
    family_path = out_dir / "fi-family-test.db"
    make_synthetic_family_db(family_path)
    work_list = tmp_path / "empty.txt"
    work_list.write_text("", encoding="utf-8")
    manifest = tmp_path / "manifest.json"
    result = exporter.export_viewer_corpus(
        out_dir=out_dir,
        manifest_path=manifest,
        languages=("fi",),
        work_list=work_list,
        family_dbs=(family_path,),
        workers=1,
    )
    assert result.requested_count == 0
    assert result.family_entry_count == 1
    assert result.family_failures == ()
    payload = json.loads(manifest.read_text(encoding="utf-8"))
    assert payload["family_entry_count"] == 1
    entry = payload["statutes"][0]
    assert entry["schema"] == "statute-family-graph.v2"
    assert entry["family_db"] == "db/fi-family-test.db"
    assert {row["work_id"] for row in entry["segments"]} == {"1/2000", "2/2020"}


def test_legacy_family_v1_is_retained_as_a_read_only_manifest_entry(tmp_path: Path) -> None:
    out_dir = tmp_path / "db"
    out_dir.mkdir()
    family_path = out_dir / "fi-family-legacy.db"
    make_synthetic_family_db(
        family_path,
        schema_version="statute-family-graph.v1",
    )
    work_list = tmp_path / "empty.txt"
    work_list.write_text("", encoding="utf-8")
    manifest = tmp_path / "manifest.json"
    result = exporter.export_viewer_corpus(
        out_dir=out_dir,
        manifest_path=manifest,
        languages=("fi",),
        work_list=work_list,
        family_dbs=(family_path,),
        workers=1,
    )
    assert result.family_failures == ()
    payload = json.loads(manifest.read_text(encoding="utf-8"))
    assert payload["statutes"][0]["schema"] == "statute-family-graph.v1"


def test_legacy_family_v1_paired_projection_does_not_mutate_artifact(tmp_path: Path) -> None:
    family_path = tmp_path / "fi-family-legacy.db"
    make_synthetic_family_db(
        family_path,
        schema_version="statute-family-graph.v1",
    )
    expression_path = tmp_path / "sv.db"
    _write_parallel_expression_db(expression_path, "A ≠ B", "sv")
    manifest_path = tmp_path / "manifest.json"
    before = family_path.read_bytes()
    with sqlite3.connect(family_path) as conn:
        before_tables = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
        ).fetchall()

    written = exporter._attach_parallel_findings_to_families(
        [
            {
                "schema": "statute-family-graph.v1",
                "family_db": family_path.name,
                "lang": "fi",
                "segments": [
                    {"work_id": "1/2000", "segment_id": "segment:1/2000"},
                ],
            },
        ],
        [
            {"work_id": "1/2000", "lang": "sv", "db": expression_path.name},
        ],
        manifest_path=manifest_path,
    )

    assert written == 0
    assert family_path.read_bytes() == before
    with sqlite3.connect(family_path) as conn:
        after_tables = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
        ).fetchall()
    assert after_tables == before_tables


def test_family_auto_discovery_can_be_disabled_for_segment_rebuild(tmp_path: Path, monkeypatch) -> None:
    out_dir = tmp_path / "db"
    out_dir.mkdir()
    make_synthetic_family_db(out_dir / "fi-family-test.db")
    work_list = tmp_path / "empty.txt"
    work_list.write_text("", encoding="utf-8")
    monkeypatch.setattr(
        exporter,
        "_work_ids_by_language",
        lambda **_: {"fi": ()},
    )
    result = exporter.export_viewer_corpus(
        out_dir=out_dir,
        manifest_path=tmp_path / "manifest.json",
        languages=("fi",),
        work_list=work_list,
        discover_family_dbs=False,
        workers=1,
    )
    assert result.family_entry_count == 0
    assert result.family_failures == ()


def test_family_auto_discovery_recurses_under_sharded_output(tmp_path: Path) -> None:
    out_dir = tmp_path / "db" / "families" / "fi" / "2000"
    out_dir.mkdir(parents=True)
    make_synthetic_family_db(out_dir / "fi-family-test.db")
    work_list = tmp_path / "empty.txt"
    work_list.write_text("", encoding="utf-8")

    result = exporter.export_viewer_corpus(
        out_dir=tmp_path / "db",
        manifest_path=tmp_path / "manifest.json",
        languages=("fi",),
        work_list=work_list,
        workers=1,
    )

    assert result.family_entry_count == 1
    assert result.family_failures == ()


def test_family_auto_discovery_ignores_flat_cutover_paths(tmp_path: Path) -> None:
    out_dir = tmp_path / "db"
    out_dir.mkdir()
    make_synthetic_family_db(out_dir / "fi-family-test.db")
    work_list = tmp_path / "empty.txt"
    work_list.write_text("", encoding="utf-8")

    result = exporter.export_viewer_corpus(
        out_dir=out_dir,
        manifest_path=tmp_path / "manifest.json",
        languages=("fi",),
        work_list=work_list,
        workers=1,
    )

    assert result.family_entry_count == 0
    assert result.family_failures == ()


def test_family_segments_replace_duplicate_standalone_manifest_entries(
    tmp_path: Path, monkeypatch,
) -> None:
    """A one-DB family owns its segment selectors in the composed manifest."""
    out_dir = tmp_path / "db"
    out_dir.mkdir()
    family_path = out_dir / "fi-family-test.db"
    make_synthetic_family_db(family_path)
    work_list = tmp_path / "works.txt"
    work_list.write_text("1/2000\n2/2020\n", encoding="utf-8")
    monkeypatch.setattr(
        exporter,
        "_work_ids_by_language",
        lambda **_: {"fi": ("1/2000", "2/2020")},
    )
    manifest = tmp_path / "manifest.json"

    result = exporter.export_viewer_corpus(
        out_dir=out_dir,
        manifest_path=manifest,
        languages=("fi",),
        work_list=work_list,
        family_dbs=(family_path,),
        workers=1,
    )

    assert result.requested_count == 0
    assert result.exported_count == 0
    assert result.family_entry_count == 1
    assert result.failures == ()
    payload = json.loads(manifest.read_text(encoding="utf-8"))
    assert payload["manifest_entry_count"] == 1
    assert [row["schema"] for row in payload["statutes"]] == ["statute-family-graph.v2"]


def test_promoted_successor_edges_auto_build_family_manifest_owner(
    tmp_path: Path,
    monkeypatch,
) -> None:
    """The corpus export composes complete explicit edge components once."""

    monkeypatch.setattr(
        exporter,
        "_work_ids_by_language",
        lambda **_: {"fi": ("1/2000", "2/2020")},
    )
    adapter = exporter._adapter_for("fi")
    monkeypatch.setattr(
        exporter,
        "_profile_for_jurisdiction",
        lambda *_args: (adapter, object()),
    )
    monkeypatch.setattr(exporter, "_runner_for_jurisdiction", lambda *_args: object())

    def fake_export(work_id: str, out_path: Path, **_kwargs) -> ExportStats:
        stats = _stats(Path(out_path), work_id)
        Path(out_path).unlink()
        make_synthetic_transition_db(Path(out_path), statute_id=work_id)
        return dataclasses.replace(stats, db_size_bytes=Path(out_path).stat().st_size)

    monkeypatch.setattr(exporter, "export_transition_graph", fake_export)

    def fake_family_export(*, family_id, out_path, **_kwargs) -> None:
        make_synthetic_family_db(Path(out_path), family_id=family_id)

    monkeypatch.setattr(exporter, "export_statute_family_db", fake_family_export)
    edge_path = tmp_path / "successor-edges.jsonl"
    edge_path.write_text(
        json.dumps(
            {
                "predecessor_work_id": "1/2000",
                "successor_work_id": "2/2020",
                "effective_from": "2020-01-01",
                "witness_id": "finlex:test",
                "witness_text": "the source names the successor",
                "rule_id": "test.successor",
            }
        ) + "\n",
        encoding="utf-8",
    )
    out_dir = tmp_path / "db"
    manifest = tmp_path / "manifest.json"
    result = exporter.export_viewer_corpus(
        out_dir=out_dir,
        manifest_path=manifest,
        languages=("fi",),
        successor_edges=edge_path,
        workers=1,
    )

    assert result.requested_count == 2
    assert result.family_entry_count == 1
    assert result.family_bundled_work_count == 2
    assert result.family_failures == ()
    assert result.family_residuals == ()
    payload = json.loads(manifest.read_text(encoding="utf-8"))
    assert payload["family_bundling"]["rule_id"] == (
        "viewer.statute_family.auto_bundle.explicit_edges.v1"
    )
    assert payload["family_bundled_work_count"] == 2
    assert len(payload["statutes"]) == 1
    assert payload["statutes"][0]["schema"] == "statute-family-graph.v2"
    assert {segment["work_id"] for segment in payload["statutes"][0]["segments"]} == {
        "1/2000",
        "2/2020",
    }
    # Bundling is a manifest projection: the independently exported segment
    # graphs remain on disk for audit/rebuild and are not deleted.
    assert (out_dir / "fi" / "2000" / "fi-1-2000.db").is_file()
    assert (out_dir / "fi" / "2020" / "fi-2-2020.db").is_file()


def test_uk_adapter_accepts_explicit_work_list_without_fi_assumptions(tmp_path: Path) -> None:
    work_list = tmp_path / "uk-works.txt"
    work_list.write_text("ukpga/1998/42\n", encoding="utf-8")
    result = exporter.export_viewer_corpus(
        out_dir=tmp_path / "db",
        manifest_path=tmp_path / "manifest.json",
        jurisdiction="uk",
        languages=("en",),
        work_list=work_list,
        dry_run=True,
    )
    assert result.requested_count == 1
    assert result.failures == ()
    assert result.requested_workers == 2
    assert result.effective_workers >= 1
    assert not (tmp_path / "manifest.json").exists()


def test_memory_admission_caps_workers_conservatively(monkeypatch) -> None:
    monkeypatch.setattr(exporter, "_available_memory_mib", lambda: 2048)
    assert exporter._effective_worker_count(
        8, memory_budget_mib=8192, worker_memory_mib=1024,
    ) == 1


def test_parallel_scheduler_recycles_workers_and_bounds_pending_jobs(monkeypatch) -> None:
    jobs = tuple(
        exporter.ViewerExportJob(
            work_id=f"2000/{index}",
            language="fi",
            jurisdiction="fi",
            db_path=Path(f"/tmp/{index}.db"),
            manifest_path=Path("/tmp/manifest.json"),
            granularity="subsection",
        )
        for index in range(5)
    )

    def fake_worker(job: exporter.ViewerExportJob) -> exporter.ViewerExportOutcome:
        return exporter.ViewerExportOutcome(job=job, entry={"statute_id": job.work_id})

    class FakePool:
        init_args: dict[str, object] = {}

        def __init__(self, **kwargs: object) -> None:
            self.init_args = kwargs
            self.pending_sizes: list[int] = []

        def __enter__(self) -> "FakePool":
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def submit(self, function, job):
            future: Future[exporter.ViewerExportOutcome] = Future()
            future.set_result(function(job))
            return future

    pool_holder: list[FakePool] = []

    def make_pool(**kwargs: object) -> FakePool:
        pool = FakePool(**kwargs)
        pool_holder.append(pool)
        return pool

    def fake_wait(futures, *, return_when):
        assert return_when is exporter.FIRST_COMPLETED
        pool_holder[-1].pending_sizes.append(len(futures))
        return set(futures), set()

    monkeypatch.setattr(exporter, "_export_job_worker", fake_worker)
    monkeypatch.setattr(exporter, "ProcessPoolExecutor", make_pool)
    monkeypatch.setattr(exporter, "wait", fake_wait)
    outcomes = exporter._parallel_export_outcomes(jobs, workers=2, max_tasks_per_worker=3)

    assert {outcome.job.work_id for outcome in outcomes} == {job.work_id for job in jobs}
    assert max(pool_holder[0].pending_sizes) <= 4
    assert pool_holder[0].init_args["max_workers"] == 2
    assert pool_holder[0].init_args["max_tasks_per_child"] == 3


@pytest.mark.parametrize("failure_mode", ("submit", "worker", "scheduler"))
def test_parallel_scheduler_retains_boundary_failures(monkeypatch, failure_mode: str) -> None:
    jobs = tuple(
        exporter.ViewerExportJob(
            work_id=f"2000/{index}",
            language="fi",
            jurisdiction="fi",
            db_path=Path(f"/tmp/{index}.db"),
            manifest_path=Path("/tmp/manifest.json"),
            granularity="subsection",
        )
        for index in range(2)
    )

    class FakePool:
        def __enter__(self):
            if failure_mode == "scheduler":
                raise RuntimeError("scheduler start failed")
            return self

        def __exit__(self, *_args):
            return False

        def submit(self, _function, _job):
            if failure_mode == "submit":
                raise RuntimeError("submit failed")
            future: Future[exporter.ViewerExportOutcome] = Future()
            future.set_exception(RuntimeError("worker failed"))
            return future

    monkeypatch.setattr(exporter, "ProcessPoolExecutor", lambda **_kwargs: FakePool())
    monkeypatch.setattr(
        exporter,
        "wait",
        lambda futures, *, return_when: (set(futures), set()),
    )
    outcomes = exporter._parallel_export_outcomes(
        jobs, workers=2, max_tasks_per_worker=1
    )

    assert {outcome.job.work_id for outcome in outcomes} == {
        job.work_id for job in jobs
    }
    assert all(outcome.failure is not None for outcome in outcomes)


def test_transition_graph_task_scope_tears_down_on_failure() -> None:
    calls: list[str] = []
    adapter = dataclasses.replace(
        exporter._adapter_for("fi"),
        task_cleanup=lambda: calls.append("cleanup"),
    )

    with pytest.raises(RuntimeError, match="synthetic task failure"):
        with transition_graph_task_scope(adapter):
            raise RuntimeError("synthetic task failure")

    assert calls == ["cleanup"]


def test_export_worker_runs_task_teardown_after_export(tmp_path: Path, monkeypatch) -> None:
    calls: list[str] = []
    adapter = dataclasses.replace(
        exporter._adapter_for("fi"),
        task_cleanup=lambda: calls.append("cleanup"),
    )
    monkeypatch.setattr(
        exporter,
        "_profile_for_jurisdiction",
        lambda *_args: (adapter, adapter.profile),
    )
    monkeypatch.setattr(exporter, "_runner_for_jurisdiction", lambda *_args: object())
    monkeypatch.setattr(
        exporter,
        "export_transition_graph",
        lambda _work_id, out_path, **_kwargs: _stats(Path(out_path), "2000/1"),
    )
    job = exporter.ViewerExportJob(
        work_id="2000/1",
        language="fi",
        jurisdiction="fi",
        db_path=tmp_path / "fi-2000-1.db",
        manifest_path=tmp_path / "manifest.json",
        granularity="subsection",
    )

    outcome = exporter._export_job_worker(job)

    assert outcome.failure is None
    assert outcome.entry is not None
    assert calls == ["cleanup"]
    assert job.db_path.read_text(encoding="utf-8") == "2000/1\n"


def test_export_worker_does_not_publish_partial_artifact_on_failure(
    tmp_path: Path, monkeypatch
) -> None:
    adapter = exporter._adapter_for("fi")
    monkeypatch.setattr(
        exporter,
        "_profile_for_jurisdiction",
        lambda *_args: (adapter, adapter.profile),
    )
    monkeypatch.setattr(exporter, "_runner_for_jurisdiction", lambda *_args: object())

    def failing_export(_work_id, out_path, **_kwargs):
        Path(out_path).write_bytes(b"partial")
        raise RuntimeError("synthetic export crash")

    monkeypatch.setattr(exporter, "export_transition_graph", failing_export)
    job = exporter.ViewerExportJob(
        work_id="2000/1",
        language="sv",
        jurisdiction="fi",
        db_path=tmp_path / "sv-2000-1.db",
        manifest_path=tmp_path / "manifest.json",
        granularity="subsection",
    )

    outcome = exporter._export_job_worker(job)

    assert outcome.entry is None
    assert outcome.failure is not None
    assert not job.db_path.exists()
    assert not list(job.db_path.parent.glob(f".{job.db_path.name}.*.tmp"))


def test_export_worker_cleans_temp_artifact_on_interrupt(
    tmp_path: Path, monkeypatch
) -> None:
    adapter = exporter._adapter_for("fi")
    monkeypatch.setattr(
        exporter,
        "_profile_for_jurisdiction",
        lambda *_args: (adapter, adapter.profile),
    )
    monkeypatch.setattr(exporter, "_runner_for_jurisdiction", lambda *_args: object())

    def interrupted_export(_work_id, out_path, **_kwargs):
        Path(out_path).write_bytes(b"partial")
        raise KeyboardInterrupt

    monkeypatch.setattr(exporter, "export_transition_graph", interrupted_export)
    job = exporter.ViewerExportJob(
        work_id="2000/1",
        language="sv",
        jurisdiction="fi",
        db_path=tmp_path / "sv-2000-1.db",
        manifest_path=tmp_path / "manifest.json",
        granularity="subsection",
    )

    with pytest.raises(KeyboardInterrupt):
        exporter._export_job_worker(job)

    assert not job.db_path.exists()
    assert not list(job.db_path.parent.glob(f".{job.db_path.name}.*.tmp"))
