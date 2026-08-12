from __future__ import annotations

import pytest

from lawvm.tools import bench


def test_levenshtein_metric_failure_emits_bounded_warning(monkeypatch) -> None:
    monkeypatch.setattr(
        bench,
        "_levenshtein_comparison_text",
        lambda _master: (_ for _ in ()).throw(RuntimeError("metric failed")),
    )

    with pytest.warns(RuntimeWarning, match="levenshtein_metric"):
        assert bench._lev_sim_fast("synthetic/1", object()) == -1.0


def test_bench_boundary_failure_projection_is_bounded() -> None:
    failure = bench.BenchBoundaryFailure(
        stage="warm_oracle_refresh",
        statute_id="synthetic/1",
        detail="x" * 500,
    )

    assert len(failure.detail) == 400
    assert failure.to_dict()["rule_id"] == "lawvm_bench_boundary_failed"
