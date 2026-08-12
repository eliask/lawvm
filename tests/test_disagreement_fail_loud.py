"""Production-path witnesses for the disagreement miner's failure ledger."""

import json

from lawvm.tools import disagreement


def test_populate_retains_capture_failure(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(disagreement, "_load_bench_run", lambda _label: [("1990/1", 0.5)])
    monkeypatch.setattr(disagreement, "_disagreement_dir", lambda _label: tmp_path)

    def _broken_capture(_sid: str):
        raise RuntimeError("capture backend unavailable")

    monkeypatch.setattr("lawvm.tools.capture.build_capture", _broken_capture)

    result = disagreement.populate("failure-ledger", top=1, force=True)

    assert result.captured == 0
    assert result.skipped == 0
    assert len(result.failures) == 1
    failure = result.failures[0]
    assert failure.rule_id == "lawvm_disagreement_capture_failed"
    assert failure.stage == "populate_capture"
    assert "capture backend unavailable" in failure.detail


def test_analyze_persists_capture_read_failure(monkeypatch, tmp_path, capsys) -> None:
    (tmp_path / "1990_1.json").write_text("not json", encoding="utf-8")
    monkeypatch.setattr(disagreement, "_disagreement_dir", lambda _label: tmp_path)

    disagreement.analyze("failure-ledger")

    payload = json.loads((tmp_path / "worklist.json").read_text(encoding="utf-8"))
    assert payload["findings"] == []
    assert len(payload["failures"]) == 1
    failure = payload["failures"][0]
    assert failure["rule_id"] == "lawvm_disagreement_capture_read_failed"
    assert failure["stage"] == "analyze_capture"
    assert "JSONDecodeError" in failure["detail"]
    assert "Capture failures retained: 1" in capsys.readouterr().err


def test_disagreement_failure_witness_is_bounded() -> None:
    failure = disagreement.DisagreementFailure(
        statute_id="s" * 500,
        stage="t" * 200,
        detail="d" * 500,
        path="p" * 500,
    )

    assert len(failure.statute_id) == 200
    assert len(failure.stage) == 120
    assert len(failure.detail) == 400
    assert len(failure.path) == 400
    assert failure.to_dict()["rule_id"] == "lawvm_disagreement_failure"
