from __future__ import annotations

from pathlib import Path

from lawvm.poland.census import PLCorrespondenceStatus, census_poland_archive
from lawvm.poland.eli_api import official_journal_landing_locator
from lawvm.poland.identifiers import PLPublicationRef


_FIXTURE = Path("tests/fixtures/poland/eli_detail_2020_1280.json")
_DETAIL = "https://api.sejm.gov.pl/eli/acts/DU/2020/1280"


class _Archive:
    def __init__(self) -> None:
        self.payloads: dict[str, bytes] = {
            _DETAIL: _FIXTURE.read_bytes(),
            f"{_DETAIL}/text.html": b"<html lang='pl'><body>html</body></html>",
            f"{_DETAIL}/text.pdf": b"%PDF-test",
            f"{_DETAIL}/struct": b"{}",
            f"{_DETAIL}/text/H/text.html": b"<html lang='pl'>fixture</html>",
            f"{_DETAIL}/text/O/D20201280.pdf": b"%PDF-O",
            f"{_DETAIL}/text/I/D20201280.pdf": b"%PDF-I",
        }

    def locators(self, pattern: str = "%") -> list[str]:
        return sorted(self.payloads)

    def get(self, locator: str) -> bytes | None:
        return self.payloads.get(locator)

    def has(self, locator: str) -> bool:
        return locator in self.payloads


def test_census_accounts_metadata_and_keeps_text_codes_opaque() -> None:
    report = census_poland_archive(_Archive(), sample_size=1)

    assert report.total_detail_locators == 1
    assert report.parsed_detail_locators == 1
    assert report.rows[0].raw_text_codes == ("H", "O", "I")
    assert report.rows[0].has_structure_artifact is True
    assert report.correspondence[0].status is PLCorrespondenceStatus.BOTH_PRESENT_UNCOMPARED
    assert report.text_observations[0].payload_present is True
    assert report.to_jsonable()["replay_authorized"] is False


def test_census_retains_missing_listed_manifestation_as_residual() -> None:
    archive = _Archive()
    del archive.payloads[f"{_DETAIL}/text/I/D20201280.pdf"]

    report = census_poland_archive(archive, sample_size=1)

    assert any(residual.rule_id == "POLAND.CENSUS_TEXT_MANIFESTATION_MISSING" for residual in report.residuals)
    missing = [row for row in report.text_observations if row.raw_type_code == "I"]
    assert len(missing) == 1
    assert missing[0].payload_present is False


def test_census_compares_api_pdf_with_archived_official_journal_pdf() -> None:
    archive = _Archive()
    publication = PLPublicationRef.parse("DU/2020/1280")
    landing = official_journal_landing_locator(publication)
    official_pdf = f"{landing}/D2020000128001.pdf"
    archive.payloads[landing] = (
        f"<html><a href='{official_pdf}'>official</a></html>".encode()
    )
    archive.payloads[official_pdf] = b"%PDF-test"

    identical = census_poland_archive(archive, sample_size=1).correspondence[0]
    assert identical.status is PLCorrespondenceStatus.BOTH_PRESENT_BYTE_IDENTICAL
    assert identical.official_pdf_locators == (official_pdf,)
    assert identical.comparison_status == "api_pdf_matches_official_pdf_bytes"

    archive.payloads[official_pdf] = b"%PDF-different"
    different = census_poland_archive(archive, sample_size=1).correspondence[0]
    assert different.status is PLCorrespondenceStatus.BOTH_PRESENT_BYTE_DIFFERENT
    assert different.comparison_status == "api_pdf_differs_from_official_pdf_bytes"
