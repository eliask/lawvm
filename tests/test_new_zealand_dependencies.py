import json
from argparse import Namespace
from typing import cast

from lawvm.core.source_lane import SourceLaneSelectionEvidence, nest_source_lane_selection_detail
from lawvm.new_zealand import dependencies as nz_dependencies
from lawvm.new_zealand.corpus_cache import corpus_run_cache
from lawvm.new_zealand.dependencies import (
    _latest_xml_locator_candidate_diagnostic,
    _latest_xml_locator_candidate_source_lane_selection,
    extract_dependency_report,
    latest_xml_locator_selection_for_work,
    parse_public_act_citation,
)


def _assert_nz_latest_xml_source_lane_stays_typed_until_nest(
    typed: SourceLaneSelectionEvidence,
) -> dict[str, object]:
    assert type(typed) is SourceLaneSelectionEvidence
    expected_wire = typed.to_diagnostic_detail()
    nest = nest_source_lane_selection_detail(typed)
    assert nest == expected_wire
    assert nest["family"] == "source_lane_selection"
    return nest

class _MemoryArchive:
    def __init__(self, rows: dict[str, bytes]):
        self._rows = rows
        self.locator_calls = 0

    def get(self, locator: str, *, at: object | None = None) -> bytes | None:
        return self._rows.get(locator)

    def locators(self, pattern: str = "%") -> list[str]:
        self.locator_calls += 1
        prefix = pattern[:-1] if pattern.endswith("%") else pattern
        return [locator for locator in self._rows if locator.startswith(prefix)]

    def close(self) -> None:
        return None


def test_parse_public_act_citation_memo_preserves_positive_and_negative_shapes() -> None:
    parse_public_act_citation.cache_clear()
    try:
        citation = "Example Amendment Act 2025 (2025 No 54)"
        assert parse_public_act_citation(citation) == (
            "Example Amendment Act",
            "2025",
            "54",
        )
        assert parse_public_act_citation(citation) == (
            "Example Amendment Act",
            "2025",
            "54",
        )
        assert parse_public_act_citation("Unusual instrument without public Act number") is None
        assert parse_public_act_citation("Example Act 2025 (2024 No 54)") is None
        info = parse_public_act_citation.cache_info()
        assert info.maxsize == 131072
        assert info.hits == 1
        assert info.misses == 3
    finally:
        parse_public_act_citation.cache_clear()


def test_extract_dependency_report_uses_reprint_and_history_surfaces() -> None:
    xml = b"""\
<act>
  <end>
    <reprint.notes>
      <reprint.amend><citation>Example Amendment Act 2025 (2025 No 54): section 78</citation></reprint.amend>
      <reprint.amend><citation>Second Example Act 2024 (2024 No 10): Part 2</citation></reprint.amend>
    </reprint.notes>
  </end>
  <body>
    <prov>
      <history-note>Section 1: amended, on 1 January 2025, by section 78 of the Example Amendment Act 2025 (2025 No 54).</history-note>
    </prov>
  </body>
</act>
"""

    report = extract_dependency_report(
        xml_bytes=xml,
        xml_locator="https://example.test/latest.xml",
        work_id="act_public_1957_87",
        version_id="act_public_1957_87_en_2026-04-05B",
    )

    assert report.reprint_amendment_count == 2
    assert report.history_note_count == 1
    assert [ref.work_id for ref in report.amending_works] == [
        "act_public_2025_54",
        "act_public_2024_10",
    ]
    assert report.amending_works[0].occurrence_count == 2
    assert report.amending_works[0].source == "reprint.amend"


def test_extract_dependency_report_records_unparsed_reprint_amend() -> None:
    xml = b"""\
<act>
  <end>
    <reprint.notes>
      <reprint.amend><citation>Unusual instrument without public Act number</citation></reprint.amend>
    </reprint.notes>
  </end>
</act>
"""

    report = extract_dependency_report(xml_bytes=xml, xml_locator="loc")

    assert report.amending_works == ()
    assert [diag["rule_id"] for diag in report.diagnostics] == ["nz_dependency_reprint_amend_unparsed"]


def test_extract_dependency_report_parses_history_note_act_title_after_connector() -> None:
    xml = b"""\
<act>
  <body>
    <prov>
      <history-note>Section 2(1) paragraph (gaa): editorial change made by the PCO, on 29 April 2026, under sections 86(1) and 87(l) of the Legislation Act 2019 (2019 No 58).</history-note>
    </prov>
  </body>
</act>
"""

    report = extract_dependency_report(xml_bytes=xml, xml_locator="loc")

    assert len(report.amending_works) == 1
    assert report.amending_works[0].work_id == "act_public_2019_58"
    assert report.amending_works[0].title == "Legislation Act"


def test_latest_xml_locator_candidate_source_lane_selection_stays_typed_until_nest() -> None:
    work_id = "act_public_2020_1"
    version_id = "act_public_2020_1_en_2025-01-01"
    version_locator = f"https://api.legislation.govt.nz/v0/versions/{version_id}"
    xml_locator = "https://www.legislation.govt.nz/act/public/2020/1/en/2025-01-01.xml"
    reason_code = "xml_not_archived"
    reason = "XML locator not archived"
    lane_detail = {"xml_locator": xml_locator}
    evidence = _latest_xml_locator_candidate_source_lane_selection(
        work_id=work_id,
        version_id=version_id,
        version_locator=version_locator,
        reason_code=reason_code,
        reason=reason,
        detail=lane_detail,
    )
    nest = _assert_nz_latest_xml_source_lane_stays_typed_until_nest(evidence)
    assert nest["selected_source_lane"] == "no_source_lane_selected_candidate_rejected"
    assert nest["selected_source_locator"] == ""
    attempts = cast(list[dict[str, object]], nest["source_lane_attempts"])
    assert attempts
    first = attempts[0]
    assert first["lane"] == "nz_api_v0_version_detail"
    assert first["lane_attempt_status"] == reason_code
    assert first["xml_locator"] == xml_locator

    diagnostic = _latest_xml_locator_candidate_diagnostic(
        work_id=work_id,
        version_id=version_id,
        version_locator=version_locator,
        reason_code=reason_code,
        reason=reason,
        detail=lane_detail,
    )
    assert diagnostic["source_lane_selection"] == nest


def test_latest_xml_locator_selection_records_rejected_newer_source_lanes() -> None:
    work_id = "act_public_2020_1"
    prefix = f"https://api.legislation.govt.nz/v0/versions/{work_id}_en_"
    newest = f"{prefix}2026-01-01"
    middle = f"{prefix}2025-01-01"
    older = f"{prefix}2024-01-01"
    older_xml = "https://www.legislation.govt.nz/act/public/2020/1/en/2024-01-01.xml"
    archive = _MemoryArchive(
        {
            newest: b"{not json",
            middle: json.dumps(
                {
                    "version_id": "act_public_2020_1_en_2025-01-01",
                    "formats": [{"type": "xml", "url": "https://www.legislation.govt.nz/act/public/2020/1/en/latest.xml"}],
                }
            ).encode("utf-8"),
            older: json.dumps(
                {
                    "version_id": "act_public_2020_1_en_2024-01-01",
                    "formats": [{"type": "xml", "url": "https://www.legislation.govt.nz/act/public/2020/1/en/latest.xml"}],
                }
            ).encode("utf-8"),
            older_xml: b"<act/>",
        }
    )

    selection = latest_xml_locator_selection_for_work(archive, work_id)

    assert selection.version_id == "act_public_2020_1_en_2024-01-01"
    assert selection.xml_locator == older_xml
    assert [diag["detail"]["reason_code"] for diag in selection.diagnostics] == [
        "detail_json_invalid",
        "xml_not_archived",
    ]
    assert [diag["source_lane_selection"]["selected_source_lane"] for diag in selection.diagnostics] == [
        "no_source_lane_selected_candidate_rejected",
        "no_source_lane_selected_candidate_rejected",
    ]
    assert [diag["source_lane_selection"]["source_lane_attempts"][0]["lane_attempt_status"] for diag in selection.diagnostics] == [
        "detail_json_invalid",
        "xml_not_archived",
    ]
    assert selection.diagnostics[1]["source_lane_selection"]["source_lane_attempts"][0]["xml_locator"] == (
        "https://www.legislation.govt.nz/act/public/2020/1/en/2025-01-01.xml"
    )
    assert all(diag["rule_id"] == "nz_latest_xml_locator_candidate_rejected" for diag in selection.diagnostics)
    assert all(diag["strict_disposition"] == "block" for diag in selection.diagnostics)


def test_latest_xml_locator_selection_emits_no_diagnostics_for_clean_latest_candidate() -> None:
    work_id = "act_public_2020_1"
    version = f"https://api.legislation.govt.nz/v0/versions/{work_id}_en_2026-01-01"
    xml_locator = "https://www.legislation.govt.nz/act/public/2020/1/en/2026-01-01.xml"
    archive = _MemoryArchive(
        {
            version: json.dumps(
                {
                    "version_id": "act_public_2020_1_en_2026-01-01",
                    "formats": [{"type": "xml", "url": "https://www.legislation.govt.nz/act/public/2020/1/en/latest.xml"}],
                }
            ).encode("utf-8"),
            xml_locator: b"<act/>",
        }
    )

    selection = latest_xml_locator_selection_for_work(archive, work_id)

    assert selection.version_id == "act_public_2020_1_en_2026-01-01"
    assert selection.xml_locator == xml_locator
    assert selection.diagnostics == ()


def test_latest_xml_locator_selection_uses_active_corpus_run_cache() -> None:
    work_id = "act_public_2020_1"
    version = f"https://api.legislation.govt.nz/v0/versions/{work_id}_en_2026-01-01"
    xml_locator = "https://www.legislation.govt.nz/act/public/2020/1/en/2026-01-01.xml"
    archive = _MemoryArchive(
        {
            version: json.dumps(
                {
                    "version_id": "act_public_2020_1_en_2026-01-01",
                    "formats": [{"type": "xml", "url": xml_locator}],
                }
            ).encode("utf-8"),
            xml_locator: b"<act/>",
        }
    )

    with corpus_run_cache():
        first = latest_xml_locator_selection_for_work(archive, work_id)
        second = latest_xml_locator_selection_for_work(archive, work_id)

    assert first == second
    assert first.xml_locator == xml_locator
    assert archive.locator_calls == 1


def test_nz_corpus_deps_cli_threads_latest_locator_selection_diagnostics(monkeypatch, capsys) -> None:
    work_id = "act_public_2020_1"
    prefix = f"https://api.legislation.govt.nz/v0/versions/{work_id}_en_"
    newest = f"{prefix}2026-01-01"
    older = f"{prefix}2025-01-01"
    older_xml = "https://www.legislation.govt.nz/act/public/2020/1/en/2025-01-01.xml"
    archive = _MemoryArchive(
        {
            newest: b"{not json",
            older: json.dumps(
                {
                    "version_id": "act_public_2020_1_en_2025-01-01",
                    "formats": [{"type": "xml", "url": "https://www.legislation.govt.nz/act/public/2020/1/en/latest.xml"}],
                }
            ).encode("utf-8"),
            older_xml: b"<act/>",
        }
    )
    monkeypatch.setattr(nz_dependencies, "open_farchive", lambda _path: archive)

    nz_dependencies.main(
        Namespace(
            db="unused.farchive",
            xml_locator="",
            version_id="",
            work_id=work_id,
            output_json="",
            json=True,
            limit=40,
        )
    )
    payload = json.loads(capsys.readouterr().out)

    assert payload["xml_locator"] == older_xml
    assert [diag["detail"]["reason_code"] for diag in payload["diagnostics"]] == ["detail_json_invalid"]
