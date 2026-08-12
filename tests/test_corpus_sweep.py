from __future__ import annotations

from lawvm.tools.corpus_sweep import SweepFailure, sweep_corpus_ordered


def test_serial_sweep_retains_typed_worker_failure_and_legacy_error() -> None:
    def worker(sid: str) -> str:
        if sid == "bad/1":
            raise ValueError("x" * 500)
        return sid.upper()

    result = sweep_corpus_ordered(["ok/1", "bad/1"], worker, workers=1)

    assert result.rows == ("OK/1",)
    assert result.errors == (("bad/1", "ValueError: " + ("x" * 388)),)
    assert len(result.failures) == 1
    failure = result.failures[0]
    assert isinstance(failure, SweepFailure)
    assert failure.rule_id == "lawvm_corpus_sweep_worker_failed"
    assert failure.statute_id == "bad/1"
    assert len(failure.detail) == 400
    assert failure.to_dict()["detail"] == failure.detail


def test_empty_sweep_has_no_failure_witnesses() -> None:
    result = sweep_corpus_ordered([], lambda sid: sid, workers=1)

    assert result.errors == ()
    assert result.failures == ()
