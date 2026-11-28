"""Frontend corpus sweep reports missing archives and native label shapes."""

import lawvm.tools.corpus_frontend_sweep as corpus_frontend_sweep
from lawvm.tools.corpus_frontend_sweep import exercise_japan_witness, exercise_korea_witness


def test_module_import_keeps_sweep_out_of_dead_set() -> None:
    """Production entrypoints do not own the sweep; tests must keep it reachable."""

    assert corpus_frontend_sweep.sweep_frontends.__name__ == "sweep_frontends"


def test_japan_witness_splits_number_from_display_title() -> None:
    report = exercise_japan_witness()
    labels = {row["kind"]: row for row in report["labels"]}
    assert labels["article"]["label"] == "1"
    assert labels["article"]["residue"] == []
    assert labels["article_title"]["label"] == "第一条"
    assert labels["article_title"]["residue"] == ["not_structural_identifier"]
    assert report["synthetic"] is True


def test_korea_witness_keeps_circled_paragraph_and_flags_full_key() -> None:
    report = exercise_korea_witness()
    labels = {row["kind"]: row for row in report["labels"]}
    assert labels["paragraph"]["label"] == "①"
    assert labels["paragraph"]["residue"] == []
    full = labels["article_key_full"]
    assert full["residue"]
    if "/" in full["label"]:
        assert "path_shaped_label" in full["residue"]
    assert report["replay_operations"] == 0
    assert report["synthetic"] is True


def test_missing_archive_row_reports_probe_status(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(
        corpus_frontend_sweep,
        "slot_path",
        lambda slot: (tmp_path / "absent.farchive", "test"),
    )
    report = corpus_frontend_sweep.sweep_frontends(probe_limit=1)
    assert report["schema"] == "lawvm.frontend_corpus_sweep.v1"
    for row in report["slots"]:
        assert row["probe_status"] == "archive_missing"
        assert "status" not in row
