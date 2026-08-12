from __future__ import annotations

from pathlib import Path

from lawvm.tools import coverage_totality_report as report


def test_sampler_failure_is_retained_as_typed_witness(monkeypatch, tmp_path: Path) -> None:
    def _raise(_root: Path, _limit: int):
        raise RuntimeError("sampler unavailable")

    monkeypatch.setitem(report._SAMPLERS, "synthetic", _raise)

    result = report.compute_jurisdiction_rate("synthetic", data_root=tmp_path)

    assert result.errors == ("synthetic:sampler:RuntimeError: sampler unavailable",)
    assert len(result.failures) == 1
    assert result.failures[0].rule_id == "lawvm_coverage_totality_sampler_failed"
    assert result.as_jsonable()["failures"] == [result.failures[0].to_dict()]


def test_statute_failure_is_retained_as_typed_witness(monkeypatch, tmp_path: Path) -> None:
    def _sample(_root: Path, _limit: int):
        return [("synthetic/1", object())]

    monkeypatch.setitem(report._SAMPLERS, "synthetic", _sample)

    result = report.compute_jurisdiction_rate("synthetic", data_root=tmp_path)

    assert result.errors[0].startswith("synthetic/1:statute:TypeError:")
    assert result.failures[0].stage == "statute"
    assert result.failures[0].statute_id == "synthetic/1"
