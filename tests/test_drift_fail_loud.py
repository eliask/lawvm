"""Production-path witnesses for drift corpus and single-statute failures."""

import json
from typing import cast

import pytest

from lawvm.core.pipeline_capture import CaptureStore
from lawvm.tools import drift


class _FakeCaptureStore:
    def statutes(self) -> list[str]:
        return ["1990/1"]


def test_corpus_drift_retains_statute_failure(monkeypatch, capsys) -> None:
    monkeypatch.setattr(drift, "_load_touched_labels", lambda _store: {"1990/1": set()})
    monkeypatch.setattr(drift, "get_corpus_store", lambda: object())

    def _broken_analysis(_sid, _touched, _store):
        raise RuntimeError("drift backend unavailable")

    monkeypatch.setattr(drift, "_analyse_statute", _broken_analysis)

    result = drift._run_corpus(cast(CaptureStore, _FakeCaptureStore()), verbose=True)

    assert result.results == ()
    assert len(result.failures) == 1
    failure = result.failures[0]
    assert failure.rule_id == "lawvm_drift_statute_failed"
    assert failure.stage == "corpus_statute"
    assert "drift backend unavailable" in failure.detail
    assert "SKIPPED" in capsys.readouterr().err


def test_single_drift_failure_is_typed_before_exit(monkeypatch, capsys) -> None:
    monkeypatch.setattr(drift, "get_corpus_store", lambda: object())
    monkeypatch.setattr(
        drift,
        "_analyse_statute",
        lambda _sid, _touched, _store: (_ for _ in ()).throw(
            RuntimeError("single drift unavailable")
        ),
    )

    with pytest.raises(SystemExit):
        drift._run_single("1990/1", None)

    payload = json.loads(capsys.readouterr().err)
    assert payload["rule_id"] == "lawvm_drift_single_statute_failed"
    assert payload["stage"] == "single_statute"
    assert "single drift unavailable" in payload["detail"]


def test_drift_failure_witness_is_bounded() -> None:
    failure = drift.DriftFailure("s" * 500, "t" * 200, "d" * 500)

    assert len(failure.statute_id) == 200
    assert len(failure.stage) == 120
    assert len(failure.detail) == 400
    assert failure.to_dict()["rule_id"] == "lawvm_drift_statute_failed"
