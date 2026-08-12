"""Fail-loud ownership tests for the Finland frontier report."""

from __future__ import annotations

import sqlite3

import pytest

from lawvm.tools import frontier


def test_oracle_cache_failure_is_typed(monkeypatch, tmp_path) -> None:
    def _raise(*_args, **_kwargs):
        raise OSError("cache unreadable")

    monkeypatch.setattr(sqlite3, "connect", _raise)
    db_path = tmp_path / "divergences.db"
    db_path.write_bytes(b"not-a-real-db")
    with pytest.raises(frontier.FrontierCacheLoadError) as caught:
        frontier._load_oracle_check_cache(db_path)
    assert "cache unreadable" in caught.value.detail


def test_oracle_refresh_residual_survives_frontier_projection() -> None:
    rows = frontier._build_frontier(
        bench_data=[
            {"statute_id": "2099/1", "similarity": 0.2, "amendments": 1}
        ],
        oracle_checks={
            "2099/1": {
                "oracle_check_error": "frontier_oracle_check_failed:RuntimeError: unavailable",
                "total_divergences": -1,
                "suspect_fraction": 1.0,
                "top_diagnosis": "ORACLE_CHECK_FAILED",
                "replay_bug_count": 0,
                "replay_bug_unblamed_count": 0,
                "replay_bug_unblamed_fraction": 0.0,
            }
        },
        version_gates={},
        strict_data=None,
        score_threshold=0.95,
        top=10,
        exclude_suspect=False,
    )
    assert rows[0]["bucket"] == "no_oracle_check"
    assert rows[0]["oracle_check_error"].startswith("frontier_oracle_check_failed:")


@pytest.mark.parametrize("lane", ("oracle", "score"))
def test_parallel_refresh_failure_is_retained(monkeypatch, lane: str) -> None:
    class _Future:
        def result(self):
            raise RuntimeError("worker unavailable")

    class _Pool:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def submit(self, *_args):
            return _Future()

    monkeypatch.setattr(
        frontier.concurrent.futures,
        "ProcessPoolExecutor",
        lambda **_kwargs: _Pool(),
    )
    monkeypatch.setattr(
        frontier.concurrent.futures,
        "as_completed",
        lambda futures: tuple(futures),
    )

    if lane == "oracle":
        result = frontier._run_oracle_checks_parallel(
            ["2099/1"], workers=1, progress=False
        )
        assert result["2099/1"]["total_divergences"] == -1
        assert result["2099/1"]["oracle_check_error"].startswith(
            "frontier_oracle_check_failed:"
        )
    else:
        result = frontier._run_score_refresh_parallel(
            ["2099/1"], workers=1, progress=False
        )
        assert result["2099/1"]["similarity"] == -1.0
        assert result["2099/1"]["refresh_status"].startswith(
            "frontier_score_refresh_failed:"
        )
