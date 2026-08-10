"""Synthetic accounting tests for the generic viewer-corpus export command."""

from __future__ import annotations

import json
import sqlite3
import dataclasses
from concurrent.futures import Future
from pathlib import Path

import pytest

from lawvm.tools import export_viewer_corpus as exporter
from lawvm.tools.export_transition_graph import ExportStats
from lawvm.tools.transition_graph_jurisdictions import transition_graph_task_scope
from lawvm.finland import title_metadata
from tests.api_support import make_synthetic_family_db


def _stats(path: Path, work_id: str) -> ExportStats:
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
        if out_path.name.startswith("sv-"):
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
    assert payload["statutes"][0]["statute_id"] == "2000/1"
    assert payload["statutes"][0]["db"] == "db/fi-2000-1.db"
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
    _write_reusable_db(out_dir / "fi-2000-1.db")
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
    out_dir.mkdir()
    (out_dir / "fi-2000-1.db").write_bytes(b"not sqlite")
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
    assert entry["schema"] == "statute-family-graph.v1"
    assert entry["family_db"] == "db/fi-family-test.db"
    assert {row["work_id"] for row in entry["segments"]} == {"1/2000", "2/2020"}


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
    assert [row["schema"] for row in payload["statutes"]] == ["statute-family-graph.v1"]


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
