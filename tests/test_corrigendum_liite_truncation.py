"""The corrigendum text lane records the span it cuts at a "lisätään liite" line."""

import argparse
import asyncio
import json
from pathlib import Path
from shutil import which
from typing import Any, cast

import pytest

from lawvm.ingest.farchive_paths import resolve_farchive_path
from lawvm.tools import corrigendum

_PREAMBLE = (
    "OIKAISU\n"
    "Suomen säädöskokoelmassa julkaistussa laissa on virhe.\n"
    "3 §:n 1 momentissa lukee: väärä sana, pitää olla: oikea sana.\n"
)
_APPENDIX = (
    "Lisätään liite seuraavasti:\n"
    "LIITE 1\n"
    "5 §:n 2 momentissa lukee: myöhempi virhe, pitää olla: myöhempi korjaus.\n"
)


def test_cut_records_offset_length_and_snippet_of_dropped_text() -> None:
    text = _PREAMBLE + _APPENDIX

    kept, truncation = corrigendum.cut_corrigendum_text_at_liite(text)

    assert kept == _PREAMBLE[:-1]
    assert truncation is not None
    assert truncation.rule_id == "tools.corrigendum.liite_cut"
    assert truncation.offset == len(_PREAMBLE) - 1
    assert truncation.dropped_chars == len(text) - truncation.offset
    assert kept + text[truncation.offset:] == text
    assert truncation.dropped_snippet.startswith("Lisätään liite seuraavasti:")
    assert "myöhempi korjaus" in truncation.dropped_snippet


def test_cut_snippet_is_bounded_to_400_chars() -> None:
    text = _PREAMBLE + "Lisätään liite:\n" + ("x" * 2000)

    _kept, truncation = corrigendum.cut_corrigendum_text_at_liite(text)

    assert truncation is not None
    assert len(truncation.dropped_snippet) == 400
    assert truncation.dropped_chars > 2000


def test_text_without_liite_line_is_not_cut() -> None:
    kept, truncation = corrigendum.cut_corrigendum_text_at_liite(_PREAMBLE)

    assert kept == _PREAMBLE
    assert truncation is None


def test_liite_mentioned_on_first_line_is_not_a_cut_boundary() -> None:
    # The rule anchors on a line break, so a heading that itself names the
    # appendix addition is kept in the text lane.
    text = "Lisätään liite 2.\n" + _PREAMBLE

    kept, truncation = corrigendum.cut_corrigendum_text_at_liite(text)

    assert kept == text
    assert truncation is None


def test_truncation_rejects_empty_span_and_oversized_snippet() -> None:
    with pytest.raises(ValueError):
        corrigendum.CorrigendumTextTruncation(
            rule_id=corrigendum.LIITE_CUT_RULE_ID, offset=3, dropped_chars=0, dropped_snippet=""
        )
    with pytest.raises(ValueError):
        corrigendum.CorrigendumTextTruncation(
            rule_id=corrigendum.LIITE_CUT_RULE_ID, offset=3, dropped_chars=500, dropped_snippet="y" * 401
        )


def _classify(monkeypatch: pytest.MonkeyPatch, text: str) -> tuple[dict[str, Any], list[str]]:
    sent_to_text_lane: list[str] = []

    async def fake_call_llm(_session: object, _sem: object, numbered_text: str) -> str:
        sent_to_text_lane.append(numbered_text)
        return ""

    monkeypatch.setattr(corrigendum, "_pdf_to_text", lambda _pdf: text)
    monkeypatch.setattr(corrigendum, "_pdf_page_count", lambda _pdf: 2)
    monkeypatch.setattr(corrigendum, "_pdf_to_images_base64", lambda _pdf: [])
    monkeypatch.setattr(corrigendum, "_call_llm", fake_call_llm)

    async def run() -> dict[str, Any]:
        return await corrigendum._classify_pdf(
            session=cast(Any, None),
            sem=asyncio.Semaphore(1),
            source_pdf="akn/fi/act/statute-consolidated/2020/1/media/corrigenda/sk20200001.pdf",
            pdf_bytes=b"%PDF",
            statute_id="2020/1",
            lang="fi",
            dry_run=True,
            verbose=False,
            xml_amendment_id="2020/5",
        )

    return asyncio.run(run()), sent_to_text_lane


def test_classify_result_carries_the_dropped_span(monkeypatch: pytest.MonkeyPatch) -> None:
    result, sent = _classify(monkeypatch, _PREAMBLE + _APPENDIX)

    assert result["pdf_status"] == "OK"
    row = result["text_truncation"]
    assert row["rule_id"] == "tools.corrigendum.liite_cut"
    assert row["offset"] == len(_PREAMBLE) - 1
    assert "myöhempi korjaus" in row["dropped_snippet"]
    # The text lane saw the preamble and not the appendix correction.
    assert len(sent) == 1
    assert "oikea sana" in sent[0]
    assert "myöhempi korjaus" not in sent[0]


def test_classify_result_without_liite_has_no_truncation(monkeypatch: pytest.MonkeyPatch) -> None:
    result, sent = _classify(monkeypatch, _PREAMBLE)

    assert result["pdf_status"] == "OK"
    assert result["text_truncation"] is None
    assert "oikea sana" in sent[0]


def test_completeness_counts_corrections_on_pages_four_and_five(tmp_path: Path) -> None:
    archive, _ = resolve_farchive_path("finlex.farchive")
    if not archive.is_file() or which("pdftotext") is None:
        pytest.skip("requires the Finlex archive and pdftotext")
    source_pdf = "akn/fi/act/statute-consolidated/2002/1250/media/corrigenda/sk20021250_1.pdf"
    db = tmp_path / "corrections.jsonl"
    record = next(row for row in corrigendum.load_official_records() if row["source_pdf"] == source_pdf)
    db.write_text(json.dumps(dict(record, expected_pair_count=0)) + "\n")

    corrigendum._cmd_recompute_completeness(argparse.Namespace(db=str(db), dry_run=False))

    assert json.loads(db.read_text())["expected_pair_count"] == 9
