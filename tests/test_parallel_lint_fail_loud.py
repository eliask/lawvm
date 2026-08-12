"""Production-path coverage for parallel-lint worker/scheduler boundaries."""
from __future__ import annotations

from pathlib import Path

from lawvm.tools import parallel_lint


def _pair() -> parallel_lint.LintPair:
    left = parallel_lint.ExpressionArtifact(
        path=Path("left.db"),
        work_id="2020/1",
        language="fi",
        schema_version=parallel_lint.TRANSITION_GRAPH_SCHEMA,
        dates=("2020-01-01",),
        state_fingerprint="left",
    )
    right = parallel_lint.ExpressionArtifact(
        path=Path("right.db"),
        work_id="2020/1",
        language="sv",
        schema_version=parallel_lint.TRANSITION_GRAPH_SCHEMA,
        dates=("2020-01-01",),
        state_fingerprint="right",
    )
    return parallel_lint.LintPair(left, right)


class _FailingFuture:
    def result(self):
        raise RuntimeError("worker exploded")


class _WorkerFailurePool:
    def __init__(self, **kwargs):
        return None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None

    def submit(self, *args, **kwargs):
        return _FailingFuture()


class _SchedulerFailurePool:
    def __init__(self, **kwargs):
        return None

    def __enter__(self):
        raise RuntimeError("scheduler exploded")

    def __exit__(self, *args):
        return None


def test_worker_boundary_retains_typed_diagnostic(monkeypatch) -> None:
    monkeypatch.setattr(parallel_lint, "ProcessPoolExecutor", _WorkerFailurePool)
    monkeypatch.setattr(
        parallel_lint,
        "wait",
        lambda futures, return_when: (set(futures), set()),
    )

    results, diagnostics = parallel_lint.scan_pairs(
        [_pair(), _pair()],
        spec=parallel_lint.InvariantSpec(
            name="fixture", compare_kinds=(parallel_lint.KIND_CITATION,)
        ),
        workers=2,
    )

    assert results == ()
    assert diagnostics[0].code == "parallel_lint_pair_failed"
    assert "worker exploded" in diagnostics[0].message


def test_scheduler_boundary_retains_typed_diagnostic(monkeypatch) -> None:
    monkeypatch.setattr(parallel_lint, "ProcessPoolExecutor", _SchedulerFailurePool)

    results, diagnostics = parallel_lint.scan_pairs(
        [_pair(), _pair()],
        spec=parallel_lint.InvariantSpec(
            name="fixture", compare_kinds=(parallel_lint.KIND_CITATION,)
        ),
        workers=2,
    )

    assert results == ()
    assert diagnostics[0].code == "parallel_lint_pair_failed"
    assert "scheduler exploded" in diagnostics[0].message
