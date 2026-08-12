"""Fail-loud production-path coverage for HE payload adjudication."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import lawvm.tools.fi_he_payload_adjudicate as payload


def test_pdf_read_failure_is_retained_by_residual_pair_scan(monkeypatch) -> None:
    class BrokenArchive:
        def __init__(self, _path: str) -> None:
            return None

        def get(self, _locator: str) -> bytes:
            return b"<xml />"

        def close(self) -> None:
            return None

    monkeypatch.setitem(sys.modules, "farchive", SimpleNamespace(Farchive=BrokenArchive))
    monkeypatch.setattr(
        payload,
        "he_pdf_reading_text",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("pdf unavailable")),
    )
    failures: list[payload.HEPayloadAdjudicationFailure] = []
    unit = SimpleNamespace(he_id="HE 1/2024 vp", he_year=2024, he_number=1)

    pairs = payload._residual_body_pairs("fixture.farchive", [unit], max_pages=2, failures=failures)

    assert pairs == []
    assert failures[0].rule_id == "lawvm_fi_he_payload_pdf_read_failed"
    assert failures[0].stage == "read_pdf"
    assert "pdf unavailable" in failures[0].detail


def test_adjudication_failure_is_retained_in_run_output(
    monkeypatch, tmp_path: Path, capsys
) -> None:
    pair = ("HE 1/2024 vp", 2024, ("123/2020", "1"), "xml body", "pdf body")
    monkeypatch.setattr(payload, "enumerate_he_units", lambda *args, **kwargs: [])
    monkeypatch.setattr(payload, "_residual_body_pairs", lambda *args, **kwargs: [pair])
    monkeypatch.setattr(payload, "_make_chat_fn", lambda _base_url: (lambda *_: "", "fixture"))
    monkeypatch.setattr(
        payload,
        "adjudicate_payload_divergence_cached",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("LLM transport down")),
    )
    verdicts_path = tmp_path / "verdicts.jsonl"
    args = argparse.Namespace(
        farchive="fixture.farchive",
        sample=False,
        seed=0,
        limit=None,
        max_pages=2,
        base_url=None,
        verdict_cache=str(tmp_path / "cache.sqlite"),
        verdicts_jsonl=str(verdicts_path),
    )

    payload.main(args)

    output = capsys.readouterr()
    assert "## typed failures: 1" in output.out
    row = json.loads(verdicts_path.read_text(encoding="utf-8"))
    assert row["failure"]["rule_id"] == "lawvm_fi_he_payload_adjudication_failed"
    assert row["failure"]["stage"] == "adjudicate_payload_divergence"


def test_failure_witness_fields_are_bounded() -> None:
    failure = payload.HEPayloadAdjudicationFailure(
        "h" * 500,
        "s" * 200,
        "d" * 600,
        ("x" * 500, "y" * 500),
        "r" * 200,
    )

    assert len(failure.he_id) == 200
    assert len(failure.stage) == 120
    assert len(failure.detail) == 400
    assert failure.label == ("x" * 200, "y" * 200)
    assert len(failure.rule_id) == 120
