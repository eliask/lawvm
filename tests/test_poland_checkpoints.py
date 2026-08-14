from __future__ import annotations

import json
from hashlib import sha256
from pathlib import Path

from lawvm.poland.checkpoints import (
    PLCheckpointAttachmentDisposition,
    PLCheckpointDisposition,
    PLCheckpointPreambleStatus,
    PLConsolidatedCheckpointCandidate,
    index_poland_checkpoints,
    load_poland_checkpoint_attachment,
    parse_poland_checkpoint_preamble,
)


_DETAIL = "https://api.sejm.gov.pl/eli/acts/DU/2020/1280"
_FIXTURE = Path("tests/fixtures/poland/eli_detail_2020_1280.json")


class _Archive:
    def __init__(self, payloads: dict[str, bytes]) -> None:
        self.payloads = payloads

    def locators(self, pattern: str = "%") -> list[str]:
        return sorted(self.payloads)

    def get(self, locator: str) -> bytes | None:
        return self.payloads.get(locator)


def test_checkpoint_index_preserves_missing_legal_status_date() -> None:
    payload = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    payload["references"]["Tekst jednolity dla aktu"] = [{"id": "DU/2017/1591"}]
    archive = _Archive({_DETAIL: json.dumps(payload).encode("utf-8")})

    report = index_poland_checkpoints(archive)

    assert len(report.candidates) == 1
    candidate = report.candidates[0]
    assert candidate.disposition is PLCheckpointDisposition.MISSING_LEGAL_STATUS_DATE
    assert candidate.legal_as_of == ""
    assert report.to_jsonable()["replay_authorized"] is False


def test_checkpoint_preamble_keeps_inclusion_and_exclusion_witnesses() -> None:
    candidate = PLConsolidatedCheckpointCandidate(
        notice_publication_id="DU/2025/10",
        target_publication_id="DU/2000/2",
        notice_publication_date="2025-03-01",
        legal_as_of="2025-02-15",
        notice_metadata_locator="meta",
        notice_html_locator="html",
        notice_pdf_locator="pdf",
        target_present=True,
        disposition=PLCheckpointDisposition.CANDIDATE_PENDING_PREAMBLE,
        rule_id="test",
    )
    parsed = parse_poland_checkpoint_preamble(
        "ogłasza się jednolity tekst z uwzględnieniem zmian wprowadzonych. "
        "DU/2024/1. Tekst nie obejmuje: 1) art. 5 ust. 2.",
        candidate,
        known_amenders=("DU/2024/1",),
    )
    assert parsed.preamble_status is PLCheckpointPreambleStatus.PARSED
    assert parsed.incorporated_amenders == ("DU/2024/1",)
    assert parsed.preamble_publication_ids == ("DU/2024/1",)
    assert parsed.excluded_source_provisions == ("1) art. 5 ust. 2",)
    assert parsed.to_jsonable()["replay_authorized"] is False


def test_checkpoint_preamble_parses_polish_dziennik_ustaw_citation() -> None:
    candidate = PLConsolidatedCheckpointCandidate(
        notice_publication_id="DU/2025/10",
        target_publication_id="DU/2000/2",
        notice_publication_date="2025-03-01",
        legal_as_of="2025-02-15",
        notice_metadata_locator="meta",
        notice_html_locator="html",
        notice_pdf_locator="pdf",
        target_present=True,
        disposition=PLCheckpointDisposition.CANDIDATE_PENDING_PREAMBLE,
        rule_id="test",
    )
    parsed = parse_poland_checkpoint_preamble(
        "Ogłasza się jednolity tekst z uwzględnieniem zmian wprowadzonych "
        "ustawą Dz. U. z 2024 r. poz. 17.",
        candidate,
    )

    assert parsed.preamble_publication_ids == ("DU/2024/17",)
    assert parsed.to_jsonable()["replay_authorized"] is False


def test_checkpoint_attachment_requires_explicit_t_u_choice_and_records_api_fallback() -> None:
    notice_id = "DU/2025/10"
    target_id = "DU/2020/1280"
    notice_detail = f"https://api.sejm.gov.pl/eli/acts/{notice_id}"
    target_detail = f"https://api.sejm.gov.pl/eli/acts/{target_id}"
    notice = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    notice.update(
        {
            "address": "WDU20250000010",
            "announcementDate": "2025-02-01",
            "promulgation": "2025-02-10",
            "legalStatusDate": "2025-01-31",
            "pos": 10,
            "year": 2025,
            "ELI": notice_id,
            "title": "Obwieszczenie w sprawie ogłoszenia jednolitego tekstu ustawy",
            "references": {
                "Tekst jednolity dla aktu": [{"id": target_id}],
                "Akty zmieniające": [{"id": "DU/2024/1"}],
            },
            "texts": [
                {"fileName": "notice.html", "type": "H"},
                {"fileName": "consolidated.pdf", "type": "T"},
                {"fileName": "codified.pdf", "type": "U"},
            ],
        }
    )
    candidate = PLConsolidatedCheckpointCandidate(
        notice_publication_id=notice_id,
        target_publication_id=target_id,
        notice_publication_date="2025-02-10",
        legal_as_of="2025-01-31",
        notice_metadata_locator=notice_detail,
        notice_html_locator="https://eli.gov.pl/eli/DU/2025/10/tj/pol/html",
        notice_pdf_locator="https://eli.gov.pl/eli/DU/2025/10/tj/pol/pdf",
        target_present=True,
        disposition=PLCheckpointDisposition.CANDIDATE_PENDING_PREAMBLE,
        rule_id="test",
    )
    html = (
        "<html><body>Ogłasza się jednolity tekst z uwzględnieniem zmian "
        "wprowadzonych przez ustawę.</body></html>"
    ).encode()
    archive = _Archive(
        {
            notice_detail: json.dumps(notice).encode(),
            target_detail: json.dumps(json.loads(_FIXTURE.read_text(encoding="utf-8"))).encode(),
            f"{notice_detail}/text.html": html,
            f"{notice_detail}/text.pdf": b"notice-pdf",
            f"{notice_detail}/text/T/consolidated.pdf": b"t-pdf",
            f"{notice_detail}/text/U/codified.pdf": b"u-pdf",
        }
    )

    ambiguous = load_poland_checkpoint_attachment(archive, candidate)
    assert ambiguous.disposition is PLCheckpointAttachmentDisposition.PARTIAL
    assert ambiguous.notice_html_lane is not None
    assert ambiguous.notice_html_lane.value == "api_text"
    assert ambiguous.checkpoint is not None
    assert ambiguous.selected_attachment is None
    assert any(row.rule_id == "POLAND.CHECKPOINT.ATTACHMENT_TEXT_CODE_AMBIGUOUS" for row in ambiguous.residuals)

    selected = load_poland_checkpoint_attachment(archive, candidate, attachment_text_type_code="T")
    assert selected.disposition is PLCheckpointAttachmentDisposition.ATTACHED
    assert selected.selected_attachment is not None
    assert selected.selected_attachment.text_type_code == "T"
    assert selected.attachment_sha256 == sha256(b"t-pdf").hexdigest()
    assert selected.to_jsonable()["replay_authorized"] is False
