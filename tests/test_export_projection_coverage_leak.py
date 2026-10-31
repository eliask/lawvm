"""Rank-21 projection-plane leak gates (untyped_boundary + silent_drop).

Four coupled fixes, one per projection-plane leak the ledger named or exposed:

  (a) ``export_fi_refs._try_write_parquet`` pins the EXPLICIT 20+1-field schema on
      the POPULATED write path, so a column rename/add/drop in the projected rows
      fails LOUD instead of silently writing a from_pylist-inferred schema.

  (b) ``export_parquet`` attaches a per-table ``projection_coverage`` leaf at
      write (parquet metadata + sidecar), so a partial emission cannot read as an
      all-provision-clean artifact.

  (c) ``export_parquet`` retains a failed statute row and emits a typed finding
      at both the worker and future boundaries, so a parallel failure cannot
      silently shrink the corpus denominator.

These exercise the writers directly on synthetic rows — no corpus.
"""
import json
import sys
import types
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from lawvm.core.manual_claims.primitive import _ProfileTagDeprecated as ProfileTag

def _minimal_compile_metadata():
    from lawvm.core.compile_metadata import CompileMetadata

    return CompileMetadata(
        provenance_graph_hash="a" * 64,
        strict_profile_fingerprint="b" * 64,
        evidence_policy_fingerprint="c" * 64,
        source_bundle_hash="d" * 64,
        attestation_kind_registry_hash="e" * 64,
        build_id="rank21-projection-coverage-test",
    )


def _canonical_fi_refs_row() -> dict[str, object]:
    """A populated fi_refs row whose key-set matches the pinned schema exactly.

    Mirrors ``reference_mention_to_row`` (14) + ``_DETERMINISTIC_ROW_EXTRAS`` (6)
    + ``emit_profile`` (1).
    """
    from lawvm.tools.export_fi_refs import _DETERMINISTIC_ROW_EXTRAS

    base: dict[str, object] = {
        "source_statute_id": "999/2099",
        "source_provision_ref_str": "999/2099 1 §",
        "target_statute_id": "527/2014",
        "target_provision_ref_str": "527/2014 5 §",
        "cite_kind": "explicit",
        "cite_confidence": "high",
        "edge_subtype": "internal",
        "phrase_lemma": "sovelletaan",
        "source_span_file": "f.xml",
        "source_span_byte_offset": 10,
        "source_span_len": 7,
        "valid_at_start": "2020-01-01",
        "valid_at_end": None,
        "target_stat_hash": "deadbeef",
    }
    row = dict(base)
    row.update(_DETERMINISTIC_ROW_EXTRAS)
    row["emit_profile"] = ProfileTag.DETERMINISTIC_ONLY.value
    return row


# ---------------------------------------------------------------------------
# (a) fi_refs populated-path schema pin
# ---------------------------------------------------------------------------


def test_fi_refs_populated_path_pins_explicit_schema(tmp_path: Path) -> None:
    """A canonical populated write yields the exact pinned 21-field schema."""
    pa = pytest.importorskip("pyarrow")
    pq = pytest.importorskip("pyarrow.parquet")
    from lawvm.tools.export_fi_refs import _fi_refs_arrow_schema, _try_write_parquet

    out = tmp_path / "fi_refs.parquet"
    ok = _try_write_parquet(
        out,
        [_canonical_fi_refs_row()],
        ProfileTag.DETERMINISTIC_ONLY,
        _minimal_compile_metadata(),
    )
    assert ok
    written = pq.read_table(str(out))
    expected = [f.name for f in _fi_refs_arrow_schema(pa)]
    assert written.schema.names == expected


def test_fi_refs_column_drift_fails_loud(tmp_path: Path) -> None:
    """A renamed/added/dropped column makes the populated write raise (not infer)."""
    pytest.importorskip("pyarrow")
    from lawvm.tools.export_fi_refs import _try_write_parquet

    # Rename a column (drop the canonical name, add a drifted one): the row
    # key-set no longer equals the pinned schema field-set → loud ValueError.
    drifted = _canonical_fi_refs_row()
    drifted["source_statute_id_RENAMED"] = drifted.pop("source_statute_id")

    with pytest.raises(ValueError) as exc:
        _try_write_parquet(
            tmp_path / "drift.parquet",
            [drifted],
            ProfileTag.DETERMINISTIC_ONLY,
            _minimal_compile_metadata(),
        )
    msg = str(exc.value)
    assert "schema drift" in msg
    assert "source_statute_id" in msg  # the missing column is named
    assert "source_statute_id_RENAMED" in msg  # the extra column is named


def test_fi_refs_extra_column_fails_loud(tmp_path: Path) -> None:
    """An EXTRA column (the silent-drop case from_pylist would swallow) raises."""
    pytest.importorskip("pyarrow")
    from lawvm.tools.export_fi_refs import _try_write_parquet

    extra = _canonical_fi_refs_row()
    extra["unexpected_new_column"] = "x"

    with pytest.raises(ValueError) as exc:
        _try_write_parquet(
            tmp_path / "extra.parquet",
            [extra],
            ProfileTag.DETERMINISTIC_ONLY,
            _minimal_compile_metadata(),
        )
    assert "unexpected_new_column" in str(exc.value)


def test_fi_refs_type_drift_fails_loud(tmp_path: Path) -> None:
    """A column whose value type no longer matches the pinned type raises."""
    pytest.importorskip("pyarrow")
    from lawvm.tools.export_fi_refs import _try_write_parquet

    bad = _canonical_fi_refs_row()
    bad["source_span_byte_offset"] = "not-an-int"  # schema pins int64

    with pytest.raises(ValueError) as exc:
        _try_write_parquet(
            tmp_path / "type.parquet",
            [bad],
            ProfileTag.DETERMINISTIC_ONLY,
            _minimal_compile_metadata(),
        )
    assert "TYPE drift" in str(exc.value)


# ---------------------------------------------------------------------------
# (b) export_parquet projection_coverage leaf
# ---------------------------------------------------------------------------


def test_projection_coverage_statutes_omitted_count() -> None:
    """The statutes table owes one row per corpus statute; a shortfall is counted."""
    from lawvm.tools.export_parquet import _projection_coverage

    rows = [
        {"statute_id": "1/2020"},
        {"statute_id": "2/2020"},
    ]
    leaf = _projection_coverage(table_name="statutes", rows=rows, corpus_size=5)
    assert leaf["universe_kind"] == "corpus_statute_set"
    assert leaf["corpus_size"] == 5
    assert leaf["row_count"] == 2
    assert leaf["statutes_with_rows"] == 2
    # 5 corpus statutes, only 2 statute rows → 3 silently-dropped become VISIBLE.
    assert leaf["omitted_row_count"] == 3


def test_projection_coverage_fanout_table_no_false_omission() -> None:
    """Per-statute fan-out tables (sections/ops) don't claim omission for 0-row statutes."""
    from lawvm.tools.export_parquet import _projection_coverage

    rows = [{"statute_id": "1/2020"}, {"statute_id": "1/2020"}]
    leaf = _projection_coverage(table_name="sections", rows=rows, corpus_size=5)
    assert leaf["row_count"] == 2
    assert leaf["statutes_with_rows"] == 1
    assert leaf["omitted_row_count"] == 0  # zero sections for a statute is not a defect


def test_projection_coverage_leaf_attached_to_parquet_metadata(tmp_path: Path) -> None:
    """The coverage leaf is recoverable from the written parquet's schema metadata."""
    pa = pytest.importorskip("pyarrow")
    pq = pytest.importorskip("pyarrow.parquet")
    from lawvm.tools.export_parquet import _projection_coverage, _try_write_parquet

    rows = [
        {
            "statute_id": "1/2020",
            "title": "",
            "amendment_count": 0,
            "oracle_version": "",
            "score": 0.9,
            "run_status": "OK",
            "diff_kind_summary": "",
        }
    ]
    coverage = _projection_coverage(table_name="statutes", rows=rows, corpus_size=3)
    out = tmp_path / "statutes.parquet"
    ok = _try_write_parquet(
        out, rows, _minimal_compile_metadata(), coverage=coverage
    )
    assert ok
    meta = pq.read_table(str(out)).schema.metadata or {}
    assert b"lawvm.projection_coverage" in meta
    recovered = json.loads(meta[b"lawvm.projection_coverage"].decode())
    assert recovered["corpus_size"] == 3
    assert recovered["row_count"] == 1
    assert recovered["omitted_row_count"] == 2


def test_projection_worker_failure_is_conserved_as_typed_result(
    monkeypatch, tmp_path: Path
) -> None:
    """A failed worker owns its statute row and emits a diagnostic witness."""
    from lawvm.tools import export_parquet

    def _raise(_item):
        raise RuntimeError("synthetic worker failure")

    monkeypatch.setattr(
        export_parquet, "_load_corpus", lambda _path: [(3, "2099/1")]
    )
    monkeypatch.setattr(export_parquet, "_project_worker", _raise)
    result = export_parquet.export_projections(
        corpus_path="synthetic",
        data_dir=str(tmp_path),
        workers=1,
        use_parquet=False,
    )

    assert result["statutes"] == 1
    assert result["findings"] == 1
    rows = [
        json.loads(line)
        for line in (tmp_path / "statutes.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert rows[0]["run_status"] == "synthetic worker failure"
    findings = [
        json.loads(line)
        for line in (tmp_path / "findings.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert findings[0]["rule_id"] == export_parquet.PROJECTION_WORKER_FAILED_RULE_ID
    coverage = json.loads(
        (tmp_path / "statutes.coverage.json").read_text(encoding="utf-8")
    )
    assert coverage["row_count"] == coverage["corpus_size"] == 1
    assert coverage["omitted_row_count"] == 0


def test_projection_worker_boundary_emits_failure_finding(monkeypatch) -> None:
    """The worker's own exception boundary uses the same typed failure shape."""
    from lawvm.tools import export_parquet

    def _raise(*_args):
        raise TypeError("synthetic projector type failure")

    monkeypatch.setattr(export_parquet, "_project_one_statute", _raise)
    statute_id, result, elapsed = export_parquet._project_worker((4, "2099/2", "x"))

    assert statute_id == "2099/2"
    assert elapsed >= 0
    assert result["statute"][0]["amendment_count"] == 4
    assert result["findings"][0]["rule_id"] == export_parquet.PROJECTION_WORKER_FAILED_RULE_ID
    assert result["findings"][0]["error_type"] == "TypeError"


def test_projection_oracle_lookup_failures_are_typed(monkeypatch) -> None:
    """Missing oracle text/version stays visible instead of becoming empty success."""
    from lawvm.tools import export_parquet

    levenshtein = types.ModuleType("Levenshtein")
    cast(Any, levenshtein).ratio = lambda _left, _right: 1.0

    replay_entrypoint = types.ModuleType("lawvm.finland.replay_entrypoint")
    replay_entrypoint_patch = cast(Any, replay_entrypoint)

    class FakeMaster:
        title = "Synthetic statute"
        materialized_state = SimpleNamespace(ir=object())

        def serialize_text(self) -> str:
            return "synthetic replay text"

    replay_entrypoint_patch.replay_xml = lambda *args, **kwargs: FakeMaster()

    replay_request = types.ModuleType("lawvm.finland.replay_request")
    replay_request_patch = cast(Any, replay_request)
    replay_request_patch.ReplayXmlRequest = lambda **kwargs: SimpleNamespace(**kwargs)
    replay_request_patch.ReplayXmlSinks = lambda **kwargs: SimpleNamespace(**kwargs)
    replay_request_patch.call_replay_xml = lambda *args, **kwargs: FakeMaster()

    section_keys = types.ModuleType("lawvm.tools.section_keys")
    section_keys_patch = cast(Any, section_keys)
    section_keys_patch.extract_ir_sections = lambda _ir: {}
    section_keys_patch.extract_oracle_sections = lambda _root: {}
    section_keys_patch.reconcile_unique_unscoped_aliases = (
        lambda replay_sections, oracle_sections: (replay_sections, oracle_sections)
    )

    corpus = types.ModuleType("lawvm.finland.corpus")
    corpus_patch = cast(Any, corpus)

    def _raise_text(_statute_id: str) -> str:
        raise RuntimeError("oracle text unavailable")

    def _raise_version(_statute_id: str) -> str:
        raise OSError("oracle version unavailable")

    corpus_patch.get_ground_truth = _raise_text
    corpus_patch._oracle_version_label = _raise_version
    corpus_patch.get_ground_truth_tree = lambda _statute_id: None

    monkeypatch.setitem(sys.modules, "Levenshtein", levenshtein)
    monkeypatch.setitem(sys.modules, "lawvm.finland.replay_entrypoint", replay_entrypoint)
    monkeypatch.setitem(sys.modules, "lawvm.finland.replay_request", replay_request)
    monkeypatch.setitem(sys.modules, "lawvm.tools.section_keys", section_keys)
    monkeypatch.setitem(sys.modules, "lawvm.finland.corpus", corpus)

    result = export_parquet._project_one_statute("2099/2", 0)

    assert result["statute"][0]["score"] == -1.0
    assert {
        finding["rule_id"] for finding in result["findings"]
    } == {
        export_parquet.ORACLE_TEXT_READ_FAILED_RULE_ID,
        export_parquet.ORACLE_VERSION_READ_FAILED_RULE_ID,
    }


def test_parallel_future_failure_is_conserved(monkeypatch, tmp_path: Path) -> None:
    """The executor lane retains a statute when a future itself fails."""
    from lawvm.tools import export_parquet
    from lawvm.tools import _worker_pool

    class _FailedFuture:
        def result(self):
            raise RuntimeError("synthetic future failure")

    class _Pool:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def submit(self, _fn, _item):
            return _FailedFuture()

    monkeypatch.setattr(
        export_parquet, "_load_corpus", lambda _path: [(5, "2099/3")]
    )
    monkeypatch.setattr(_worker_pool, "managed_executor", lambda _workers: _Pool())
    monkeypatch.setattr(export_parquet, "as_completed", lambda futures: tuple(futures))
    result = export_parquet.export_projections(
        corpus_path="synthetic",
        data_dir=str(tmp_path),
        workers=2,
        use_parquet=False,
    )

    assert result["statutes"] == 1
    assert result["findings"] == 1
    assert json.loads(
        (tmp_path / "findings.jsonl").read_text(encoding="utf-8")
    )["rule_id"] == export_parquet.PROJECTION_WORKER_FAILED_RULE_ID


@pytest.mark.parametrize(
    ("table_name", "row", "expected_columns"),
    [
        (
            "statutes",
            {
                "statute_id": "1/2020",
                "title": "",
                "amendment_count": 0,
                "oracle_version": "",
                "score": -1.0,
                "run_status": "OK",
                "diff_kind_summary": "",
            },
            (
                "statute_id",
                "title",
                "amendment_count",
                "oracle_version",
                "score",
                "run_status",
                "diff_kind_summary",
            ),
        ),
        (
            "findings",
            {
                "statute_id": "1/2020",
                "claim_kind": "section_diff.editorial_only",
                "claim_rule": "EXPORT.SECTION_DIFF",
                "section_key": "section:1",
                "severity": "info",
                "detail": "similarity=1.0",
            },
            (
                "statute_id",
                "claim_kind",
                "claim_rule",
                "section_key",
                "severity",
                "detail",
                "rule_id",
                "phase",
                "blocking",
                "strict_disposition",
                "quirks_disposition",
                "section_diff_status",
                "error_type",
            ),
        ),
    ],
)
def test_core_projection_parquet_schema_is_pinned(
    tmp_path: Path,
    table_name: str,
    row: dict[str, object],
    expected_columns: tuple[str, ...],
) -> None:
    """Core projection rows use a stable schema, including nullable findings fields."""
    pytest.importorskip("pyarrow")
    import pyarrow.parquet as pq

    from lawvm.tools.export_parquet import _try_write_parquet

    out = tmp_path / f"{table_name}.parquet"
    assert _try_write_parquet(out, [row], _minimal_compile_metadata())
    assert tuple(pq.read_table(str(out)).schema.names) == expected_columns


def test_ops_projection_reads_flat_compiled_scope() -> None:
    """A section op keeps its label. A chapter op does not become that section."""
    from lawvm.tools.export_parquet import _ops_projection_row

    section = _ops_projection_row(
        "1992/734",
        {
            "source_statute": "2020/1",
            "action": "replace",
            "target_unit_kind": "section",
            "target_norm": "7",
            "target_chapter": "2",
            "target_paragraph": "3",
        },
    )
    chapter = _ops_projection_row(
        "1992/734",
        {
            "source_statute": "2020/2",
            "action": "seed",
            "target_unit_kind": "chapter",
            "target_norm": "7",
        },
    )
    part = _ops_projection_row(
        "1992/734",
        {
            "source_statute": "2020/3",
            "action": "replace",
            "target_unit_kind": "part",
            "target_norm": "7",
        },
    )
    assert section == {
        "statute_id": "1992/734",
        "amendment_id": "2020/1",
        "op_type": "replace",
        "target_kind": "section",
        "target_section": "7",
        "target_chapter": "2",
        "target_paragraph": "3",
    }
    assert chapter["target_section"] == ""
    assert chapter["target_chapter"] == "7"
    assert chapter["target_kind"] == "chapter"
    assert part["target_section"] == ""
    assert part["target_chapter"] == ""


def test_core_projection_parquet_unknown_column_fails_loud(tmp_path: Path) -> None:
    """A producer column addition cannot be silently dropped by pyarrow."""
    pytest.importorskip("pyarrow")
    from lawvm.tools.export_parquet import _try_write_parquet

    row = {
        "statute_id": "1/2020",
        "title": "",
        "amendment_count": 0,
        "oracle_version": "",
        "score": -1.0,
        "run_status": "OK",
        "diff_kind_summary": "",
        "unexpected_new_column": "must-not-disappear",
    }
    with pytest.raises(ValueError, match="unexpected columns"):
        _try_write_parquet(
            tmp_path / "statutes.parquet", [row], _minimal_compile_metadata()
        )
