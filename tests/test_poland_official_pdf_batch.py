import json

import pytest

from lawvm.poland.eli_api import official_journal_landing_locator
from lawvm.poland.identifiers import PLPublicationRef
from scripts import acquire_poland_official_pdfs as batch
from scripts.benchmark_poland_replay import PLReplayBenchmarkCandidate

class _Archive(batch._ArchiveProtocol):
    def __init__(self, payloads: dict[str, bytes]) -> None:
        self.payloads = payloads

    def locators(self, pattern: str = "%") -> list[str]:
        if pattern != "%":
            raise NotImplementedError("the fake archive lists every locator only")
        return list(self.payloads)

    def get(self, locator: str) -> bytes | None:
        return self.payloads.get(locator)

    def has(self, locator: str) -> bool:
        return locator in self.payloads


def _metadata(publication_id: str) -> bytes:
    publisher, year, position = publication_id.split("/")
    return json.dumps(
        {
            "ELI": publication_id,
            "address": f"W{publisher}{year}{int(position):05d}",
            "announcementDate": "2024-01-01",
            "changeDate": "2024-01-02",
            "displayAddress": f"Dz.U. {year} poz. {position}",
            "pos": int(position),
            "publisher": publisher,
            "promulgation": "2024-01-03",
            "title": "Ustawa testowa",
            "type": "Ustawa",
            "year": int(year),
            "texts": [{"fileName": "text.html", "type": "H"}],
            "references": {"Akty zmienione": [{"id": "DU/2023/2"}]},
        }
    ).encode("utf-8")


def test_selection_is_bounded_and_requires_exact_missing_official_pdf(monkeypatch) -> None:
    source = "DU/2024/1"
    base = f"https://api.sejm.gov.pl/eli/acts/{source}"
    landing = official_journal_landing_locator(PLPublicationRef.parse(source))
    pdf = "https://dziennikustaw.gov.pl/DU/2024/1/D2024000000101.pdf"
    archive = _Archive(
        {
            base: _metadata(source),
            landing: f'<a href="{pdf}">publication</a>'.encode(),
        }
    )
    monkeypatch.setattr(
        batch,
        "select_replay_benchmark_candidates",
        lambda _archive: (
            PLReplayBenchmarkCandidate(source_work_id=source, target_work_id="DU/2023/2"),
        ),
    )

    selected = batch._select_missing(archive, max_publications=1)

    assert len(selected) == 1
    assert selected[0].publication.canonical == source
    assert selected[0].official_pdf_locator == pdf


def test_selection_rejects_unbounded_or_empty_batch() -> None:
    with pytest.raises(ValueError, match="max_publications must be positive"):
        batch._select_missing(_Archive({}), max_publications=0)


def test_out_of_scope_receipt_uses_stable_locator_digest() -> None:
    first = batch._out_of_scope_residual(
        account_id="account",
        landing_request_id="landing-request",
        publication=PLPublicationRef.parse("DU/2024/1"),
        locator="https://example.test/privacy.pdf",
        ordinal=0,
    )
    second = batch._out_of_scope_residual(
        account_id="account",
        landing_request_id="landing-request",
        publication=PLPublicationRef.parse("DU/2024/1"),
        locator="https://example.test/privacy.pdf",
        ordinal=0,
    )

    assert first.residual_id == second.residual_id
    assert first.code == "POLAND.JOURNAL.PDF_LINK_OUT_OF_SCOPE"
    assert not first.blocking
