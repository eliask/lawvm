"""Source inspection must not create a missing corpus as an empty archive."""

import sqlite3
from pathlib import Path

import pytest


@pytest.mark.parametrize(
    "reader",
    [
        "he_slice", "parse_compare", "amendment", "producer", "scan",
        "attachments", "he_units", "he_context", "statute_context",
        "he_reading", "appendix", "statute_universe",
    ],
)
def test_source_inspection_refuses_missing_archive_without_creating_it(
    tmp_path: Path, reader: str,
) -> None:
    path = str(tmp_path / "missing.farchive")
    with pytest.raises(sqlite3.OperationalError, match="unable to open database file"):
        if reader == "he_slice":
            from lawvm.finland.he_op_equivalence_slice import enumerate_slice_from_farchive

            enumerate_slice_from_farchive(path)
        elif reader == "parse_compare":
            from lawvm.tools.fi_parse_compare import _load_manifestation

            _load_manifestation(path, "test://source")
        elif reader == "amendment":
            from lawvm.tools.fi_amendment_ir_compare import _read_farchive

            _read_farchive(path, "test://source")
        elif reader == "producer":
            from lawvm.tools.fi_producer_compare import enumerate_he_pairs

            enumerate_he_pairs(path)
        elif reader == "scan":
            from lawvm.tools.fi_scan_stratum import iter_finlex_pdf_locators

            list(iter_finlex_pdf_locators(path))
        elif reader == "attachments":
            from lawvm.tools.fi_parse_attachments import iter_finlex_pdf_locators

            list(iter_finlex_pdf_locators(path))
        elif reader == "he_units":
            from lawvm.tools.fi_he_ir_corpus import enumerate_he_units

            enumerate_he_units(path)
        elif reader == "he_context":
            from lawvm.tools.fi_he_cross_repo_publish import corpus_pairing_context

            corpus_pairing_context(path)
        elif reader == "statute_context":
            from lawvm.tools.fi_statute_cross_repo_publish import corpus_pairing_context

            corpus_pairing_context(path)
        elif reader == "he_reading":
            from lawvm.tools.fi_he_ir_compare import he_pdf_reading_text

            he_pdf_reading_text(path, "test://source")
        elif reader == "appendix":
            from lawvm.tools.fi_appendix_structure import media_pdf_locators

            media_pdf_locators("2023/127", lang="fin", finlex_path=path)
        else:
            from lawvm.tools.fi_statute_pdf_acquire import enumerate_sd_universe

            enumerate_sd_universe(path)

    assert list(tmp_path.iterdir()) == []


def test_source_readers_keep_existing_bytes_and_locator_populations(tmp_path: Path) -> None:
    from farchive import Farchive
    from lawvm.tools.fi_amendment_ir_compare import _read_farchive
    from lawvm.tools.fi_parse_compare import _load_manifestation
    from lawvm.tools.fi_scan_stratum import iter_finlex_pdf_locators
    from lawvm.tools.fi_statute_pdf_acquire import enumerate_sd_universe

    path = tmp_path / "existing.farchive"
    xml_locator = "finlex://sd/2023/127/fin/main.xml"
    pdf_locator = "finlex://sd/2023/127/fin/media/source.pdf"
    xml = b"<statute><p>source</p></statute>"
    pdf = b"%PDF-source-witness"
    with Farchive(path) as archive:
        archive.store(xml_locator, xml)
        archive.store(pdf_locator, pdf)

    assert _read_farchive(str(path), xml_locator) == xml
    assert _load_manifestation(str(path), pdf_locator).source_bytes == pdf
    assert list(iter_finlex_pdf_locators(str(path))) == [pdf_locator]
    assert enumerate_sd_universe(str(path)) == ((2023, 127),)


def test_missing_pdf_source_remains_a_typed_unreadable_record(tmp_path: Path) -> None:
    from lawvm.tools.fi_scan_stratum import STRATUM_UNREADABLE, _measure_one

    path = tmp_path / "missing.farchive"
    result = _measure_one("test://source.pdf", finlex_path=str(path))
    assert result.stratum == STRATUM_UNREADABLE
    assert result.locator == "test://source.pdf"
    assert list(tmp_path.iterdir()) == []
