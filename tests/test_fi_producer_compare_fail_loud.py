"""Fail-loud witnesses for producer comparison boundaries."""
from __future__ import annotations

from datetime import datetime

from lawvm.core.source_document import SourceManifestation
from lawvm.tools.fi_producer_compare import (
    PdfXmlPair,
    ProducerFailure,
    plan_run,
    score_producer,
)

_GOLD = "14 § body with 400 euros on 1.1.2026"


def _manifestation() -> SourceManifestation:
    return SourceManifestation(
        artifact_digest="0" * 64,
        source_bytes=b"",
        locator="fixture.pdf",
        source_role="attachment",
        fetched_at=datetime(2020, 1, 1),
    )


class _RaisingProbe:
    name = "probe"

    def is_available(self) -> bool:
        raise RuntimeError("probe unavailable")

    def reconstruct_pages(self, manifestation, pages):
        return []


class _RaisingProducer:
    name = "producer"

    def is_available(self) -> bool:
        return True

    def reconstruct_pages(self, manifestation, pages):
        raise RuntimeError("producer failed")


def test_score_failure_retains_typed_witness() -> None:
    score = score_producer(_RaisingProducer(), _manifestation(), (None,), _GOLD)

    assert score.score_status == "failed"
    assert score.failure is not None
    assert score.failure.rule_id == "lawvm_fi_producer_reconstruct_failed"
    assert score.failure.stage == "reconstruct_pages"


def test_probe_failure_is_retained_in_plan() -> None:
    pair = PdfXmlPair("pdf", "xml", "archive", "archive")

    plan = plan_run([pair], {"probe": _RaisingProbe()})

    assert "lawvm_fi_producer_availability_probe_failed" in plan
    assert "probe unavailable" in plan


def test_failure_witness_fields_are_bounded() -> None:
    failure = ProducerFailure("p" * 200, "s" * 200, "d" * 600, "r" * 200)

    assert len(failure.producer) == 120
    assert len(failure.stage) == 120
    assert len(failure.detail) == 400
    assert len(failure.rule_id) == 120
