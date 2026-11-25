"""Exact-archive regression for the review-only i16040 CLI policy."""

import json
import os
from pathlib import Path

import pytest

from lawvm.core.phase_result import PhaseResult
from lawvm.corpus_store import get_corpus_store
from lawvm.finland import amendment_index, process_pipeline
from lawvm.finland.process_request import ProcessAmendmentRequest
from lawvm.finland.process_result_builder import ProcessAmendmentSinks
from lawvm.finland.statute import ReplayState
from lawvm.finland.strict_profile import FINLAND_INGESTION_V1
from lawvm.finland.transparent_direct_section_family_assembly import (
    TransparentDirectSectionFamilyAssemblyRefusal,
)
from lawvm.finland.transparent_store import TransparentCorpusStore
from lawvm.runtime_frame_reserve import cli_main


@pytest.fixture
def frozen_finlex(monkeypatch: pytest.MonkeyPatch) -> None:
    archive = os.environ.get("LAWVM_FARCHIVE_DB")
    index = os.environ.get("LAWVM_FINLAND_AMENDMENT_INDEX_CACHE")
    if not archive or not index or not Path(archive).is_file() or not Path(index).is_file():
        pytest.skip("requires an explicit local Finlex archive and matching amendment index")
    monkeypatch.setenv("LAWVM_TRANSPARENT_CACHE_ONLY", "1")
    store = get_corpus_store(readonly=True)
    try:
        if not amendment_index._amendment_index_cache_is_current(
            Path(index), amendment_index._corpus_source_fingerprint(store),
        ):
            pytest.skip("requires a current frozen Finlex amendment index")
    finally:
        store.close()


@pytest.fixture
def process_requests(monkeypatch: pytest.MonkeyPatch) -> list[ProcessAmendmentRequest]:
    requests: list[ProcessAmendmentRequest] = []
    process = process_pipeline.process_muutoslaki

    def observe(
        request: ProcessAmendmentRequest, sinks: ProcessAmendmentSinks | None = None,
    ) -> PhaseResult[ReplayState]:
        requests.append(request)
        return process(request, sinks)

    monkeypatch.setattr(process_pipeline, "process_muutoslaki", observe)
    return requests


def _dated_section(monkeypatch: pytest.MonkeyPatch, statute: str, section: str, date: str) -> None:
    monkeypatch.setattr(
        "sys.argv", ["lawvm", "provision-state", statute, "--provision", section, "--as-of", date],
    )
    cli_main()


@pytest.mark.usefixtures("frozen_finlex")
def test_bound_cli_selects_amended_section(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    process_requests: list[ProcessAmendmentRequest],
) -> None:
    _dated_section(monkeypatch, "2023/127", "section:4", "2026-01-26")
    (request,) = process_requests
    assert request.strict_profile is FINLAND_INGESTION_V1
    assert request.amendment_id == "2026/87"
    emitted = json.loads(capsys.readouterr().out)
    assert emitted["provision_status"] == "selected"
    assert emitted["version"]["effective"] == "2026-01-26"
    assert emitted["resolved_address"]["text"] == "section:4"
    text = emitted["text"]["rendered"]
    assert "enintään 25 prosenttia" in text and "1384/2022" not in text
    assert emitted["materialization_integrity"]["value_disposition"] == "equal_no_substitution"


@pytest.mark.usefixtures("frozen_finlex")
@pytest.mark.parametrize("changed_work", ["2023/127", "2026/87"], ids=["original", "amendment"])
def test_bound_cli_refuses_changed_source_revision(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    process_requests: list[ProcessAmendmentRequest],
    changed_work: str,
) -> None:
    read_source = TransparentCorpusStore._read_source_bytes

    def read_changed(self: TransparentCorpusStore, sid: str, lang: str = "fin") -> bytes | None:
        data = read_source(self, sid, lang)
        if data is not None and sid == changed_work and lang == "fin":
            # Keep the legal text and work identity, but violate exact revision custody.
            return data + b"\n<!-- changed revision -->\n"
        return data

    monkeypatch.setattr(TransparentCorpusStore, "_read_source_bytes", read_changed)
    reason = "missing_checked_base_origin" if changed_work == "2023/127" else "history_not_compiled"
    with pytest.raises(TransparentDirectSectionFamilyAssemblyRefusal, match=reason):
        _dated_section(monkeypatch, "2023/127", "section:4", "2026-01-26")
    assert capsys.readouterr().out == ""
    (request,) = process_requests
    assert request.amendment_id == "2026/87"
    # The original check owns the original refusal downstream of the handoff.
    # A contradicted amendment read never receives the compiler profile.
    assert request.strict_profile is (FINLAND_INGESTION_V1 if changed_work == "2023/127" else None)


@pytest.mark.usefixtures("frozen_finlex")
def test_bound_cli_does_not_profile_other_registered_use(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    process_requests: list[ProcessAmendmentRequest],
) -> None:
    with pytest.raises(TransparentDirectSectionFamilyAssemblyRefusal):
        _dated_section(monkeypatch, "2024/716", "section:1", "2026-02-01")
    assert capsys.readouterr().out == ""
    (request,) = process_requests
    assert request.amendment_id == "2026/100"
    assert request.strict_profile is None
