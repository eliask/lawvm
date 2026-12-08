"""Offline discovery over the Riigi Teataja public API JSON lanes."""

import json
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from farchive import Farchive

from lawvm.estonia import rt_discovery as discovery
from lawvm.estonia.rt_archive import RT_API, RTSourceError, api_act_locator

_FIXTURES = Path(__file__).parent / "fixtures" / "ee_public_api"
_GROUP = "1022995"
_LIST = f"{RT_API}/akt/{_GROUP}/redaktsioonid"
_EMPTY_LIST = f"{RT_API}/akt/999999999/redaktsioonid"
_MONTH = f"{RT_API}/akt/kronoloogia/kuupaevad?aasta=2026&kuu=11"
_P0 = f"{RT_API}/akt/kronoloogia?date=2026-11-03&searchAfter=0"
_P30 = f"{RT_API}/akt/kronoloogia?date=2026-11-03&searchAfter=30"
_TERMINAL = f"{RT_API}/akt/kronoloogia?date=2026-11-03&searchAfter=38"
_HTML = b'<!doctype html><html data-critters-container><head></head><body>Riigi Teataja</body></html>'


def _body(name: str) -> bytes:
    return (_FIXTURES / name).read_bytes()


def _collection(
    archive: Farchive,
    day: str,
    offsets: list[int],
    *,
    collection_id: str = "observed-day",
) -> discovery.RTDayCollection:
    """Record what a writer acquired for one day, exactly as the archive holds it."""

    pages: list[discovery.RTDayCollectionPage] = []
    for offset in offsets:
        span = archive.resolve(discovery.chronology_page_locator(day, offset))
        assert span is not None
        pages.append(discovery.RTDayCollectionPage(offset=offset, span_id=span.span_id, digest=span.digest))
    return discovery.RTDayCollection(
        collection_id=collection_id,
        day=date.fromisoformat(day),
        pages=tuple(pages),
    )


def _revision_at(found: discovery.RTRedactionList, day: str) -> str:
    entry = found.revision_at(day)
    assert entry is not None
    return entry.revision


def _detail_text(finding: discovery.RTDiscoveryFinding, key: str) -> str:
    value = finding.detail[key]
    assert isinstance(value, str)
    return value


class _RecordingArchive:
    """Record every locator the reader asks for, so 'never read' is checkable."""

    def __init__(self, inner: Farchive) -> None:
        self.inner = inner
        self.locators: list[str] = []

    def resolve(self, locator: str):
        self.locators.append(locator)
        return self.inner.resolve(locator)

    def read(self, digest: str):
        return self.inner.read(digest)

    def history(self, locator: str):
        return self.inner.history(locator)


def _redaction_entry(revision: int, effective: str | None, **overrides: object) -> dict[str, object]:
    entry: dict[str, object] = {
        "id": revision,
        "tavatekstAlgus": None,
        "kehtivuseAlgus": effective,
        "avaldamiseKuupaev": None,
        "kehtivKehtetus": False,
        "mitteJoustunud": False,
        "onHetkelKehtivKuvada": False,
    }
    entry.update(overrides)
    return entry


def _redaction_document(entries: list[dict[str, object]], current: int | None) -> bytes:
    return json.dumps({"redaktsioonid": entries, "kehtivRedaktsioon": current}).encode()


def _act_xml(revision: str, group: str) -> bytes:
    return (
        f'<oigusakt xmlns="Juurakt"><metaandmed><globaalID>{revision}</globaalID>'
        f"<avaldamismarge><aktViide>{revision}</aktViide></avaldamismarge>"
        f"<terviktekstiGrupiID>{group}</terviktekstiGrupiID></metaandmed><sisu/></oigusakt>"
    ).encode()


def _notice(id_number: str, day: str = "03.11.2026", part: str = "RT I") -> str:
    return f"{part}, {day}, {id_number}"


def _chronology_row(
    revision: int,
    *,
    notice: str | None = None,
    published: str = "2026-11-02T22:00:00Z",
    text_type: str = "algtekst",
) -> dict[str, object]:
    return {
        "id": revision,
        "title": f"Act {revision}",
        "publicationNotice": notice or _notice(str(revision)[-1]),
        "issuer": "Vabariigi Valitsus",
        "number": "1",
        "validityDateStart": "2026-11-05T22:00:00Z",
        "validityDateEnd": None,
        "status": "avaldatud",
        "reportType": "määrus",
        "avaldamiseKp": published,
        "kehtivKehtetus": False,
        "tekstiliik": text_type,
    }


def _chronology_page(total: int, rows: list[dict[str, object]]) -> bytes:
    return json.dumps({"kokku": total, "tulemused": rows}).encode()


def test_locators_match_the_captured_archive_keys():
    assert discovery.redaction_list_locator(_GROUP) == _LIST
    assert discovery.publication_month_locator(2026, 11) == _MONTH
    assert discovery.chronology_page_locator(date(2026, 11, 3), 0) == _P0
    assert discovery.chronology_page_locator("2026-11-03", 30) == _P30
    assert discovery.chronology_page_locator("2026-11-03", 38) == _TERMINAL
    with pytest.raises(ValueError):
        discovery.redaction_list_locator("10a")
    with pytest.raises(ValueError):
        discovery.publication_month_locator(2026, 13)
    with pytest.raises(ValueError):
        discovery.chronology_page_locator("2026-11-3", 0)
    with pytest.raises(ValueError):
        discovery.chronology_page_locator("2026-11-03", -1)


def test_redaction_list_keeps_revisions_and_estonian_effective_dates(tmp_path):
    with Farchive(tmp_path / "rt.farchive") as archive:
        archive.store(_LIST, _body("redaction-list-1022995.json"))
        found = discovery.discover_redaction_list(archive, _GROUP)
    assert found.discovery_status is discovery.RTDiscoveryStatus.COMPLETE
    assert found.findings == ()
    assert len(found.revisions) == 14
    assert found.revisions[:3] == ("127032026002", "102042025005", "103042024003")
    assert found.current_revision == "127032026002"
    newest = found.entries[0]
    assert newest.effective is not None
    assert newest.effective.raw == "2026-03-29T21:00:00Z"
    assert newest.effective.legal_date == date(2026, 3, 30)
    assert newest.in_force is False
    assert newest.invalidated is False
    # The UTC date would answer the previous revision on 2026-03-29.
    assert _revision_at(found, "2026-03-29") == "102042025005"
    assert _revision_at(found, "2026-03-30") == "127032026002"
    assert found.revision_at("2014-04-25") is None
    assert _revision_at(found, "2014-04-26") == "123042014014"


def test_empty_redaction_list_is_ambiguous_between_unknown_group_and_no_redactions(tmp_path):
    with Farchive(tmp_path / "rt.farchive") as archive:
        archive.store(_EMPTY_LIST, _body("redaction-list-empty-999999999.json"))
        found = discovery.discover_redaction_list(archive, "999999999")
    assert found.discovery_status is discovery.RTDiscoveryStatus.AMBIGUOUS_EMPTY
    assert found.entries == ()
    assert found.current_revision is None
    assert [finding.rule_id for finding in found.findings] == ["ee_rt_redaction_list_empty_ambiguous"]
    assert found.findings[0].detail["group"] == "999999999"


def test_redaction_list_rejects_the_html_shell_and_keeps_the_witness(tmp_path):
    with Farchive(tmp_path / "rt.farchive") as archive:
        archive.store(_LIST, _HTML)
        found = discovery.discover_redaction_list(archive, _GROUP)
    assert found.discovery_status is discovery.RTDiscoveryStatus.MALFORMED
    assert found.entries == ()
    finding = found.findings[0]
    assert finding.rule_id == "ee_rt_redaction_list_malformed"
    assert finding.detail["source_error_kind"] == "invalid_json"
    assert "<!doctype html>" in _detail_text(finding, "source_error")
    assert finding.as_detail()["detail"]["source_error_kind"] == "invalid_json"


def test_redaction_list_missing_is_not_an_empty_answer(tmp_path):
    with Farchive(tmp_path / "rt.farchive") as archive:
        found = discovery.discover_redaction_list(archive, _GROUP)
    assert found.discovery_status is discovery.RTDiscoveryStatus.MISSING
    assert [finding.rule_id for finding in found.findings] == ["ee_rt_redaction_list_missing"]
    assert found.entries == ()


def test_redaction_list_duplicate_revision_blocks_a_complete_claim(tmp_path):
    document = _redaction_document(
        [
            _redaction_entry(127032026002, "2026-03-29T21:00:00Z"),
            _redaction_entry(102042025005, "2025-04-04T21:00:00Z"),
            _redaction_entry(102042025005, "2024-04-05T21:00:00Z"),
        ],
        127032026002,
    )
    with Farchive(tmp_path / "rt.farchive") as archive:
        archive.store(_LIST, document)
        found = discovery.discover_redaction_list(archive, _GROUP)
    assert found.discovery_status is discovery.RTDiscoveryStatus.DUPLICATE
    assert [finding.rule_id for finding in found.findings] == ["ee_rt_redaction_list_duplicate_revision"]
    assert found.findings[0].detail["revisions"] == ("102042025005",)
    assert len(found.entries) == 3


def test_redaction_list_current_revision_must_be_a_member(tmp_path):
    document = _redaction_document([_redaction_entry(127032026002, "2026-03-29T21:00:00Z")], 102042025005)
    with Farchive(tmp_path / "rt.farchive") as archive:
        archive.store(_LIST, document)
        found = discovery.discover_redaction_list(archive, _GROUP)
    assert found.discovery_status is discovery.RTDiscoveryStatus.INCONSISTENT
    assert [finding.rule_id for finding in found.findings] == ["ee_rt_redaction_list_current_not_member"]


def test_redaction_list_without_an_effective_start_cannot_be_used_for_a_point_in_time(tmp_path):
    document = _redaction_document(
        [
            _redaction_entry(127032026002, None),
            _redaction_entry(102042025005, "2025-04-04T21:00:00Z"),
        ],
        127032026002,
    )
    with Farchive(tmp_path / "rt.farchive") as archive:
        archive.store(_LIST, document)
        found = discovery.discover_redaction_list(archive, _GROUP)
    assert found.discovery_status is discovery.RTDiscoveryStatus.INCONSISTENT
    assert [finding.rule_id for finding in found.findings] == ["ee_rt_redaction_list_missing_effective"]
    assert found.findings[0].detail["revisions"] == ("127032026002",)
    assert _revision_at(found, "2099-01-01") == "102042025005"


def test_redaction_list_effective_collision_is_ambiguous_not_list_order(tmp_path):
    document = _redaction_document(
        [
            _redaction_entry(127032026002, "2026-03-29T21:00:00Z"),
            _redaction_entry(102042025005, "2026-03-29T22:00:00Z"),
        ],
        127032026002,
    )
    with Farchive(tmp_path / "rt.farchive") as archive:
        archive.store(_LIST, document)
        found = discovery.discover_redaction_list(archive, _GROUP)
    assert found.discovery_status is discovery.RTDiscoveryStatus.INCONSISTENT
    assert [finding.rule_id for finding in found.findings] == ["ee_rt_redaction_list_effective_collision"]
    assert found.findings[0].detail["collisions"] == ("2026-03-30:127032026002,102042025005",)


def test_redaction_member_verification_uses_the_act_xml_group(tmp_path):
    with Farchive(tmp_path / "rt.farchive") as archive:
        archive.store(_LIST, _body("redaction-list-1022995.json"))
        archive.store(api_act_locator("127032026002"), _act_xml("127032026002", _GROUP))
        archive.store(api_act_locator("102042025005"), _act_xml("102042025005", "777"))
        found = discovery.discover_redaction_list(archive, _GROUP, verify_members=True)
    assert found.discovery_status is discovery.RTDiscoveryStatus.INCONSISTENT
    assert found.members_checked == ("127032026002",)
    wrong_group = [member for member in found.members if member.revision == "102042025005"]
    assert len(wrong_group) == 1
    assert wrong_group[0].disposition is discovery.RTMemberDisposition.WRONG_GROUP
    assert wrong_group[0].group == "777"
    assert wrong_group[0].current is True and wrong_group[0].span_id > 0
    assert len(found.members_unheld) == 12
    rules = [finding.rule_id for finding in found.findings]
    assert rules == [
        "ee_rt_redaction_list_member_group_mismatch",
        "ee_rt_redaction_list_members_unheld",
    ]
    members = found.findings[0].detail["members"]
    assert isinstance(members, tuple)
    witness = members[0]
    assert isinstance(witness, str)
    assert "102042025005" in witness
    assert ":group=777" in witness
    assert found.findings[1].blocking is False


def test_redaction_member_verification_is_opt_in(tmp_path):
    with Farchive(tmp_path / "rt.farchive") as archive:
        archive.store(_LIST, _body("redaction-list-1022995.json"))
        found = discovery.discover_redaction_list(archive, _GROUP)
    assert found.members_checked == () and found.members_unheld == ()
    assert found.findings == ()


def test_publication_month_reports_every_captured_day(tmp_path):
    with Farchive(tmp_path / "rt.farchive") as archive:
        archive.store(_MONTH, _body("publication-days-2026-11.json"))
        found = discovery.discover_publication_month(archive, 2026, 11)
    assert found.discovery_status is discovery.RTDiscoveryStatus.COMPLETE
    assert found.findings == ()
    assert len(found.days) == 20
    assert found.days[0] == date(2026, 11, 3)
    assert found.days[-1] == date(2026, 11, 28)
    assert date(2026, 11, 8) not in found.days


def test_publication_month_rejects_malformed_duplicate_and_foreign_days(tmp_path):
    with Farchive(tmp_path / "rt.farchive") as archive:
        archive.store(_MONTH, b'["2026-11-03", "2026-11-3"]')
        malformed = discovery.discover_publication_month(archive, 2026, 11)
    assert malformed.discovery_status is discovery.RTDiscoveryStatus.MALFORMED
    assert [finding.rule_id for finding in malformed.findings] == ["ee_rt_publication_month_malformed"]

    with Farchive(tmp_path / "duplicate.farchive") as archive:
        archive.store(_MONTH, b'["2026-11-03", "2026-11-03"]')
        duplicate = discovery.discover_publication_month(archive, 2026, 11)
    assert duplicate.discovery_status is discovery.RTDiscoveryStatus.DUPLICATE
    assert duplicate.findings[0].detail["days"] == ("2026-11-03",)

    with Farchive(tmp_path / "foreign.farchive") as archive:
        archive.store(_MONTH, b'["2026-11-03", "2026-12-01"]')
        foreign = discovery.discover_publication_month(archive, 2026, 11)
    assert foreign.discovery_status is discovery.RTDiscoveryStatus.INCONSISTENT
    assert foreign.findings[0].detail["days"] == ("2026-12-01",)


def test_publication_month_missing_is_reported_as_missing(tmp_path):
    with Farchive(tmp_path / "rt.farchive") as archive:
        found = discovery.discover_publication_month(archive, 2026, 11)
    assert found.discovery_status is discovery.RTDiscoveryStatus.MISSING
    assert found.days == ()
    assert [finding.rule_id for finding in found.findings] == ["ee_rt_publication_month_missing"]
    assert found.findings[0].locator == _MONTH


def test_chronology_complete_30_plus_8_without_a_terminal_page(tmp_path):
    with Farchive(tmp_path / "rt.farchive") as archive:
        archive.store(_P0, _body("chronology-2026-11-03-p0.json"))
        archive.store(_P30, _body("chronology-2026-11-03-p30.json"))
        collection = _collection(archive, "2026-11-03", [0, 30])
        recorder = _RecordingArchive(archive)
        found = discovery.discover_chronology(recorder, "2026-11-03", collection=collection)
    assert found.discovery_status is discovery.RTDiscoveryStatus.COMPLETE
    assert found.findings == ()
    assert found.reported_total == 38
    assert [page.offset for page in found.pages] == [0, 30]
    assert [len(page.rows) for page in found.pages] == [30, 8]
    assert found.accounted_rows == 38
    assert found.unaccounted_rows == 0 and found.excess_rows == 0
    assert found.rows[0].revision == "103112026001"
    assert found.rows[-1].revision == "403112026022"
    assert len({row.revision for row in found.rows}) == 38
    assert not [locator for locator in recorder.locators if "searchAfter=38" in locator]
    first = found.rows[0]
    assert first.publication_notice.part == "RT I"
    assert first.publication_notice.day == date(2026, 11, 3)
    assert first.published_at.legal_date == date(2026, 11, 3)
    assert first.validity_start is not None and first.validity_start.legal_date == date(2026, 11, 6)
    assert first.text_type == "algtekst-terviktekst"


def test_chronology_ignores_a_stored_terminal_page(tmp_path):
    with Farchive(tmp_path / "rt.farchive") as archive:
        archive.store(_P0, _body("chronology-2026-11-03-p0.json"))
        archive.store(_P30, _body("chronology-2026-11-03-p30.json"))
        archive.store(_TERMINAL, _body("chronology-2026-11-03-terminal.json"))
        collection = _collection(archive, "2026-11-03", [0, 30])
        recorder = _RecordingArchive(archive)
        found = discovery.discover_chronology(recorder, "2026-11-03", collection=collection)
    assert found.discovery_status is discovery.RTDiscoveryStatus.COMPLETE
    assert found.accounted_rows == 38
    assert not [locator for locator in recorder.locators if "searchAfter=38" in locator]


def test_chronology_part_filter_keeps_the_pagination_accounting(tmp_path):
    with Farchive(tmp_path / "rt.farchive") as archive:
        archive.store(_P0, _body("chronology-2026-11-03-p0.json"))
        archive.store(_P30, _body("chronology-2026-11-03-p30.json"))
        collection = _collection(archive, "2026-11-03", [0, 30])
        found = discovery.discover_chronology(archive, "2026-11-03", collection=collection)
    assert len(found.rows_for_parts(["RT I"])) == 13
    assert len(found.rows_for_parts(["RT III"])) == 3
    assert len(found.rows_for_parts(["RT IV"])) == 22
    assert len(found.rows_for_parts(["RT I", "RT III"])) == 16
    assert found.accounted_rows == 38 and found.reported_total == 38
    assert found.discovery_status is discovery.RTDiscoveryStatus.COMPLETE
    assert len(found.rows_for_parts(["RT I", "RT III", "RT IV"])) == 38
    with pytest.raises(ValueError):
        found.rows_for_parts(["RT VI"])
    assert discovery.validate_publication_part("RT I lisa") == "RT I lisa"


def test_chronology_incomplete_when_a_page_is_missing(tmp_path):
    with Farchive(tmp_path / "rt.farchive") as archive:
        archive.store(_P0, _body("chronology-2026-11-03-p0.json"))
        collection = _collection(archive, "2026-11-03", [0])
        found = discovery.discover_chronology(archive, "2026-11-03", collection=collection)
    assert found.discovery_status is discovery.RTDiscoveryStatus.INCOMPLETE
    assert found.reported_total == 38
    assert found.accounted_rows == 30
    assert found.unaccounted_rows == 8
    assert [finding.rule_id for finding in found.findings] == ["ee_rt_chronology_page_missing"]
    assert found.findings[0].detail["offset"] == 30
    assert found.findings[0].locator == _P30


def test_chronology_missing_when_no_page_is_stored(tmp_path):
    with Farchive(tmp_path / "rt.farchive") as archive:
        collection = discovery.RTDayCollection(
            collection_id="lost-read",
            day=date(2026, 11, 3),
            pages=(discovery.RTDayCollectionPage(offset=0, span_id=1, digest="0" * 64),),
        )
        found = discovery.discover_chronology(archive, "2026-11-03", collection=collection)
    assert found.discovery_status is discovery.RTDiscoveryStatus.MISSING
    assert found.pages == () and found.reported_total is None and found.accounted_rows == 0
    assert [finding.rule_id for finding in found.findings] == ["ee_rt_chronology_page_missing"]
    assert found.findings[0].detail["offset"] == 0


def test_chronology_malformed_page_does_not_contribute_rows(tmp_path):
    with Farchive(tmp_path / "first.farchive") as archive:
        archive.store(_P0, _HTML)
        collection = _collection(archive, "2026-11-03", [0])
        first = discovery.discover_chronology(archive, "2026-11-03", collection=collection)
    assert first.discovery_status is discovery.RTDiscoveryStatus.MALFORMED
    assert first.pages == ()
    assert first.findings[0].rule_id == "ee_rt_chronology_page_malformed"
    assert "<!doctype html>" in _detail_text(first.findings[0], "source_error")

    with Farchive(tmp_path / "second.farchive") as archive:
        archive.store(_P0, _body("chronology-2026-11-03-p0.json"))
        archive.store(_P30, _HTML)
        collection = _collection(archive, "2026-11-03", [0, 30])
        second = discovery.discover_chronology(archive, "2026-11-03", collection=collection)
    assert second.discovery_status is discovery.RTDiscoveryStatus.MALFORMED
    assert second.accounted_rows == 30
    assert second.findings[0].detail["offset"] == 30


def test_chronology_terminal_response_before_the_total_is_inconsistent(tmp_path):
    with Farchive(tmp_path / "rt.farchive") as archive:
        archive.store(_P0, _body("chronology-2026-11-03-terminal.json"))
        collection = _collection(archive, "2026-11-03", [0])
        found = discovery.discover_chronology(archive, "2026-11-03", collection=collection)
    assert found.discovery_status is discovery.RTDiscoveryStatus.INCONSISTENT
    assert found.reported_total == 38 and found.accounted_rows == 0
    assert [finding.rule_id for finding in found.findings] == ["ee_rt_chronology_empty_page"]
    assert found.findings[0].detail["reported_total"] == 38


def test_chronology_day_with_no_rows_and_no_total_is_complete(tmp_path):
    with Farchive(tmp_path / "rt.farchive") as archive:
        archive.store(_P0, _chronology_page(0, []))
        collection = _collection(archive, "2026-11-03", [0])
        found = discovery.discover_chronology(archive, "2026-11-03", collection=collection)
    assert found.discovery_status is discovery.RTDiscoveryStatus.COMPLETE
    assert found.findings == ()
    assert found.reported_total == 0 and found.accounted_rows == 0


def test_chronology_page_totals_must_agree(tmp_path):
    page0 = _chronology_page(38, [_chronology_row(101112026001), _chronology_row(101112026002)])
    page1 = _chronology_page(39, [_chronology_row(101112026003)])
    with Farchive(tmp_path / "rt.farchive") as archive:
        archive.store(_P0, page0)
        archive.store(f"{RT_API}/akt/kronoloogia?date=2026-11-03&searchAfter=2", page1)
        collection = _collection(archive, "2026-11-03", [0, 2])
        found = discovery.discover_chronology(archive, "2026-11-03", collection=collection)
    assert found.discovery_status is discovery.RTDiscoveryStatus.INCONSISTENT
    assert found.findings[0].rule_id == "ee_rt_chronology_total_mismatch"
    assert found.findings[0].detail["offset"] == 2
    assert found.findings[0].detail["first_total"] == 38
    assert found.findings[0].detail["page_total"] == 39
    assert found.accounted_rows == 3


def test_chronology_duplicate_row_across_pages_is_not_a_complete_distinct_set(tmp_path):
    page0 = _chronology_page(3, [_chronology_row(101112026001), _chronology_row(101112026002)])
    page1 = _chronology_page(3, [_chronology_row(101112026002)])
    with Farchive(tmp_path / "rt.farchive") as archive:
        archive.store(_P0, page0)
        archive.store(f"{RT_API}/akt/kronoloogia?date=2026-11-03&searchAfter=2", page1)
        collection = _collection(archive, "2026-11-03", [0, 2])
        found = discovery.discover_chronology(archive, "2026-11-03", collection=collection)
    assert found.discovery_status is discovery.RTDiscoveryStatus.DUPLICATE
    assert found.accounted_rows == 3
    assert len({row.revision for row in found.rows}) == 2
    assert [finding.rule_id for finding in found.findings] == ["ee_rt_chronology_duplicate_revision"]
    assert found.findings[0].detail["accounted_rows"] == 3


def test_chronology_more_rows_than_the_reported_total_is_inconsistent(tmp_path):
    page0 = _chronology_page(1, [_chronology_row(101112026001), _chronology_row(101112026002)])
    with Farchive(tmp_path / "rt.farchive") as archive:
        archive.store(_P0, page0)
        collection = _collection(archive, "2026-11-03", [0])
        found = discovery.discover_chronology(archive, "2026-11-03", collection=collection)
    assert found.discovery_status is discovery.RTDiscoveryStatus.INCONSISTENT
    assert found.findings[0].rule_id == "ee_rt_chronology_over_total"
    assert found.accounted_rows == 2 and found.excess_rows == 1


def test_chronology_row_of_another_day_is_kept_and_flagged(tmp_path):
    page0 = _chronology_page(
        1,
        [_chronology_row(101112026001, notice=_notice("1", day="04.11.2026"), published="2026-11-03T22:00:00Z")],
    )
    with Farchive(tmp_path / "rt.farchive") as archive:
        archive.store(_P0, page0)
        collection = _collection(archive, "2026-11-03", [0])
        found = discovery.discover_chronology(archive, "2026-11-03", collection=collection)
    assert found.discovery_status is discovery.RTDiscoveryStatus.INCONSISTENT
    assert [finding.rule_id for finding in found.findings] == ["ee_rt_chronology_row_outside_day"]
    assert len(found.rows) == 1


def test_chronology_publication_instant_must_match_its_notice(tmp_path):
    page0 = _chronology_page(
        1, [_chronology_row(101112026001, notice=_notice("1"), published="2026-11-02T21:00:00Z")]
    )
    with Farchive(tmp_path / "rt.farchive") as archive:
        archive.store(_P0, page0)
        collection = _collection(archive, "2026-11-03", [0])
        found = discovery.discover_chronology(archive, "2026-11-03", collection=collection)
    assert found.discovery_status is discovery.RTDiscoveryStatus.INCONSISTENT
    assert [finding.rule_id for finding in found.findings] == ["ee_rt_chronology_publication_instant_mismatch"]


def test_chronology_recovers_a_historical_page_and_says_so(tmp_path):
    path = tmp_path / "rt.farchive"
    with Farchive(path) as archive:
        archive.store(_P0, _body("chronology-2026-11-03-p0.json"), observed_at=datetime(2026, 12, 1, tzinfo=UTC))
        archive.store(_P0, _HTML, observed_at=datetime(2026, 12, 2, tzinfo=UTC))
        archive.store(_P30, _body("chronology-2026-11-03-p30.json"), observed_at=datetime(2026, 12, 2, tzinfo=UTC))
    with Farchive(path, readonly=True) as archive:
        before = archive.history(_P0)
        older = archive.history(_P0)[-1]
        newest = archive.resolve(_P30)
        assert newest is not None
        collection = discovery.RTDayCollection(
            collection_id="read-before-the-rejected-page",
            day=date(2026, 11, 3),
            pages=(
                discovery.RTDayCollectionPage(offset=0, span_id=older.span_id, digest=older.digest),
                discovery.RTDayCollectionPage(offset=30, span_id=newest.span_id, digest=newest.digest),
            ),
        )
        found = discovery.discover_chronology(archive, "2026-11-03", collection=collection)
    assert found.pages[0].current is False
    assert found.pages[1].current is True
    assert found.accounted_rows == 38
    assert found.discovery_status is discovery.RTDiscoveryStatus.HISTORICAL
    assert [finding.rule_id for finding in found.findings] == ["ee_rt_chronology_page_historical"]
    assert found.findings[0].detail["offsets"] == (0,)
    with Farchive(path, readonly=True) as archive:
        assert archive.history(_P0) == before


def test_chronology_without_a_day_collection_is_accounted_but_unverified(tmp_path):
    with Farchive(tmp_path / "rt.farchive") as archive:
        archive.store(_P0, _body("chronology-2026-11-03-p0.json"))
        archive.store(_P30, _body("chronology-2026-11-03-p30.json"))
        found = discovery.discover_chronology(archive, "2026-11-03")
    assert found.discovery_status is discovery.RTDiscoveryStatus.UNVERIFIED
    assert found.collection_bound is False and found.collection_id == ""
    assert found.reported_total == 38 and found.accounted_rows == 38
    assert found.unaccounted_rows == 0
    assert len(found.rows_for_parts(["RT I"])) == 13
    assert [finding.rule_id for finding in found.findings] == ["ee_rt_chronology_collection_unbound"]
    assert found.findings[0].detail["accounted_rows"] == 38
    assert found.findings[0].detail["pages"] == tuple(
        f"{page.offset}:{page.span_id}:{page.digest}:current=true" for page in found.pages
    )


def _day_rows(first: int, count: int) -> list[dict[str, object]]:
    return [_chronology_row(first + index) for index in range(count)]


def test_chronology_equal_totals_from_two_collections_are_not_one_day(tmp_path):
    path = tmp_path / "rt.farchive"
    a_rows, a_tail = _day_rows(101112026001, 30), _day_rows(101112026031, 8)
    b_rows, b_tail = _day_rows(201112026001, 30), _day_rows(201112026031, 8)
    with Farchive(path) as archive:
        archive.store(_P0, _chronology_page(38, a_rows), observed_at=datetime(2026, 12, 1, tzinfo=UTC))
        archive.store(_P30, _chronology_page(38, a_tail), observed_at=datetime(2026, 12, 1, tzinfo=UTC))
        collection_a = _collection(archive, "2026-11-03", [0, 30], collection_id="collection-a")
        coherent = discovery.discover_chronology(archive, "2026-11-03", collection=collection_a)
        assert coherent.discovery_status is discovery.RTDiscoveryStatus.COMPLETE
        assert coherent.accounted_rows == coherent.reported_total == 38

        archive.store(_P0, _chronology_page(38, b_rows), observed_at=datetime(2026, 12, 2, tzinfo=UTC))
        b0 = archive.resolve(_P0)
        assert b0 is not None
        collection_b = discovery.RTDayCollection(
            collection_id="collection-b",
            day=date(2026, 11, 3),
            pages=(
                discovery.RTDayCollectionPage(offset=0, span_id=b0.span_id, digest=b0.digest),
                discovery.RTDayCollectionPage(offset=30, span_id=b0.span_id + 1000, digest="b" * 64),
            ),
        )
        mixed = discovery.discover_chronology(archive, "2026-11-03", collection=collection_b)

    assert mixed.reported_total == 38 and mixed.accounted_rows == 38
    assert mixed.discovery_status is discovery.RTDiscoveryStatus.INCONSISTENT
    assert mixed.collection_bound is False
    assert [finding.rule_id for finding in mixed.findings] == ["ee_rt_chronology_collection_span_mismatch"]
    revisions = {row.revision for row in mixed.rows}
    assert mixed.rows[0].revision == "201112026001"
    assert "201112026031" not in revisions
    assert revisions != {row.revision for row in coherent.rows}


def test_chronology_collection_for_another_day_is_refused(tmp_path):
    with Farchive(tmp_path / "rt.farchive") as archive:
        archive.store(_P0, _body("chronology-2026-11-03-p0.json"))
        archive.store(_P30, _body("chronology-2026-11-03-p30.json"))
        pages = _collection(archive, "2026-11-03", [0, 30]).pages
        collection = discovery.RTDayCollection(collection_id="wrong-day", day=date(2026, 11, 4), pages=pages)
        found = discovery.discover_chronology(archive, "2026-11-03", collection=collection)
    assert found.discovery_status is discovery.RTDiscoveryStatus.INCONSISTENT
    assert found.collection_bound is False
    assert [finding.rule_id for finding in found.findings] == ["ee_rt_chronology_collection_day_mismatch"]
    assert found.findings[0].detail["collection_day"] == "2026-11-04"
    assert found.accounted_rows == 38


def test_chronology_page_outside_the_admitted_collection_is_refused(tmp_path):
    with Farchive(tmp_path / "rt.farchive") as archive:
        archive.store(_P0, _body("chronology-2026-11-03-p0.json"))
        archive.store(_P30, _body("chronology-2026-11-03-p30.json"))
        collection = _collection(archive, "2026-11-03", [0])
        found = discovery.discover_chronology(archive, "2026-11-03", collection=collection)
    assert found.discovery_status is discovery.RTDiscoveryStatus.INCONSISTENT
    assert found.collection_bound is False
    assert [finding.rule_id for finding in found.findings] == ["ee_rt_chronology_collection_page_unlisted"]
    assert found.findings[0].detail["offsets"] == (30,)
    assert found.accounted_rows == 38


def test_chronology_declared_offset_the_read_never_produced_is_refused(tmp_path):
    zero_day = f"{RT_API}/akt/kronoloogia?date=2026-11-04&searchAfter=0"
    with Farchive(tmp_path / "rt.farchive") as archive:
        archive.store(_P0, _body("chronology-2026-11-03-p0.json"))
        archive.store(_P30, _body("chronology-2026-11-03-p30.json"))
        archive.store(zero_day, b'{"kokku":0,"tulemused":[]}')
        declared = list(_collection(archive, "2026-11-03", [0, 30]).pages)
        extra = archive.resolve(zero_day)
        assert extra is not None
        declared.append(discovery.RTDayCollectionPage(offset=38, span_id=extra.span_id, digest=extra.digest))
        collection = discovery.RTDayCollection(
            collection_id="extra-offset", day=date(2026, 11, 3), pages=tuple(declared)
        )
        recorder = _RecordingArchive(archive)
        found = discovery.discover_chronology(recorder, "2026-11-03", collection=collection)
    assert found.discovery_status is discovery.RTDiscoveryStatus.INCONSISTENT
    assert found.collection_bound is False
    assert found.reported_total == 38 and found.accounted_rows == 38 and found.unaccounted_rows == 0
    assert [page.offset for page in found.pages] == [0, 30]
    assert [finding.rule_id for finding in found.findings] == ["ee_rt_chronology_collection_page_unread"]
    finding = found.findings[0]
    assert finding.detail["offsets"] == (38,)
    assert finding.detail["read_offsets"] == (0, 30)
    assert not [locator for locator in recorder.locators if "searchAfter=38" in locator]


def test_redaction_list_without_held_member_xml_does_not_verify_the_group(tmp_path):
    with Farchive(tmp_path / "rt.farchive") as archive:
        archive.store(_LIST, _body("redaction-list-1022995.json"))
        found = discovery.discover_redaction_list(archive, _GROUP, verify_members=True)
    assert found.list_status is discovery.RTDiscoveryStatus.COMPLETE
    assert found.discovery_status is discovery.RTDiscoveryStatus.UNVERIFIED
    assert found.members_checked == ()
    assert len(found.members_unheld) == 14
    assert {member.disposition for member in found.members} == {discovery.RTMemberDisposition.UNHELD}
    assert [finding.rule_id for finding in found.findings] == ["ee_rt_redaction_list_members_unheld"]
    assert found.findings[0].blocking is False


def test_redaction_member_answered_by_an_older_span_is_historical(tmp_path):
    revision = "127032026002"
    path = tmp_path / "rt.farchive"
    with Farchive(path) as archive:
        archive.store(_LIST, _body("redaction-list-1022995.json"))
        archive.store(api_act_locator(revision), _act_xml(revision, _GROUP), observed_at=datetime(2026, 12, 1, tzinfo=UTC))
        archive.store(api_act_locator(revision), _HTML, observed_at=datetime(2026, 12, 2, tzinfo=UTC))
        older = archive.history(api_act_locator(revision))[-1]
        found = discovery.discover_redaction_list(archive, _GROUP, verify_members=True)
    member = next(member for member in found.members if member.revision == revision)
    assert member.disposition is discovery.RTMemberDisposition.HISTORICAL
    assert member.current is False
    assert (member.span_id, member.digest) == (older.span_id, older.digest)
    assert member.locator == api_act_locator(revision)
    assert found.discovery_status is discovery.RTDiscoveryStatus.UNVERIFIED
    assert found.members_checked == ()
    rules = [finding.rule_id for finding in found.findings]
    assert rules == ["ee_rt_redaction_list_member_historical", "ee_rt_redaction_list_members_unheld"]
    members = found.findings[0].detail["members"]
    assert isinstance(members, tuple)
    witness = members[0]
    assert isinstance(witness, str)
    assert revision in witness


def test_redaction_member_without_group_metadata_is_unbound(tmp_path):
    revision = "127032026002"
    with Farchive(tmp_path / "rt.farchive") as archive:
        archive.store(_LIST, _body("redaction-list-1022995.json"))
        archive.store(api_act_locator(revision), _act_xml(revision, ""))
        found = discovery.discover_redaction_list(archive, _GROUP, verify_members=True)
    member = next(member for member in found.members if member.revision == revision)
    assert member.disposition is discovery.RTMemberDisposition.UNBOUND
    assert member.current is True and member.span_id > 0
    assert found.discovery_status is discovery.RTDiscoveryStatus.UNVERIFIED
    assert found.findings[0].rule_id == "ee_rt_redaction_list_member_unbound"
    assert found.members_checked == ()


def test_redaction_members_all_current_and_group_bound_verify_the_group(tmp_path):
    locator = discovery.redaction_list_locator(_GROUP)
    revisions = tuple(
        entry.revision for entry in discovery.decode_redaction_list(_body("redaction-list-1022995.json"), locator)[0]
    )
    with Farchive(tmp_path / "rt.farchive") as archive:
        archive.store(_LIST, _body("redaction-list-1022995.json"))
        for revision in revisions:
            archive.store(api_act_locator(revision), _act_xml(revision, _GROUP))
        found = discovery.discover_redaction_list(archive, _GROUP, verify_members=True)
    assert found.discovery_status is discovery.RTDiscoveryStatus.COMPLETE
    assert found.list_status is discovery.RTDiscoveryStatus.COMPLETE
    assert found.members_checked == revisions
    assert found.members_unheld == ()
    assert found.findings == ()


def test_json_admission_refuses_a_repeated_object_member(tmp_path):
    duplicated = b'{"kokku":38,"kokku":0,"tulemused":[]}'
    with Farchive(tmp_path / "rt.farchive") as archive:
        archive.store(_P0, duplicated)
        found = discovery.discover_chronology(archive, "2026-11-03")
    assert found.discovery_status is discovery.RTDiscoveryStatus.MALFORMED
    assert found.pages == () and found.reported_total is None
    finding = found.findings[0]
    assert finding.rule_id == "ee_rt_chronology_page_malformed"
    assert finding.detail["source_error_kind"] == "duplicate_object_key"
    assert '"kokku"' in _detail_text(finding, "source_error")

    with Farchive(tmp_path / "equal.farchive") as archive:
        archive.store(_LIST, b'{"redaktsioonid":[],"redaktsioonid":[]}')
        redactions = discovery.discover_redaction_list(archive, _GROUP)
    assert redactions.discovery_status is discovery.RTDiscoveryStatus.MALFORMED
    assert redactions.findings[0].detail["source_error_kind"] == "duplicate_object_key"


def test_json_admission_refuses_invalid_utf8_and_keeps_a_zero_row_control(tmp_path):
    body = b'{"kokku":0,"tulemused":[],"note":"\xff"}'
    with Farchive(tmp_path / "rt.farchive") as archive:
        archive.store(_P0, body)
        found = discovery.discover_chronology(archive, "2026-11-03")
    assert found.discovery_status is discovery.RTDiscoveryStatus.MALFORMED
    finding = found.findings[0]
    assert finding.detail["source_error_kind"] == "invalid_utf8"
    assert "\ufffd" in _detail_text(finding, "source_error")
    assert discovery.decode_chronology_page(b'{"kokku":0,"tulemused":[]}', _P0) == (0, ())


def test_json_admission_refuses_non_finite_numbers(tmp_path):
    for index, token in enumerate(("NaN", "Infinity", "-Infinity")):
        body = f'{{"kokku":0,"tulemused":[],"debug":{token}}}'.encode()
        with Farchive(tmp_path / f"non-finite-{index}.farchive") as archive:
            archive.store(_P0, body)
            found = discovery.discover_chronology(archive, "2026-11-03")
        assert found.discovery_status is discovery.RTDiscoveryStatus.MALFORMED
        assert found.pages == () and found.reported_total is None
        finding = found.findings[0]
        assert finding.rule_id == "ee_rt_chronology_page_malformed"
        assert finding.detail["source_error_kind"] == "non_finite_json_constant"
        assert token in _detail_text(finding, "source_error")
    assert discovery.decode_chronology_page(b'{"kokku":0,"tulemused":[]}', _P0) == (0, ())


def test_strict_decoders_refuse_guessed_shapes():
    with pytest.raises(RTSourceError, match="ee_rt_invalid_json_envelope"):
        discovery.decode_redaction_list(b'{"redaktsioonid": [{"id": 1.5}]}', _LIST)
    with pytest.raises(RTSourceError, match="ee_rt_invalid_json_envelope"):
        discovery.decode_chronology_page(b'{"kokku": 1}', _P0)
    with pytest.raises(RTSourceError, match="ee_rt_invalid_json_envelope"):
        discovery.parse_publication_notice("RT VI, 03.11.2026, 1", _P0, "publicationNotice")
    with pytest.raises(RTSourceError, match="ee_rt_invalid_json_envelope"):
        discovery.parse_rt_instant("2026-11-03T22:00:00", _P0, "avaldamiseKp")
    with pytest.raises(RTSourceError, match="ee_rt_invalid_json"):
        discovery.decode_publication_month(_HTML, _MONTH)
    assert discovery.parse_publication_notice("RT I lisa, 03.11.2026, 1", _P0, "n").part == "RT I lisa"
def test_chronology_failed_offset_keeps_its_source_error_and_names_the_unattempted_offsets(tmp_path):
    collection = discovery.RTDayCollection(
        collection_id="declared-before-the-read",
        day=date(2026, 11, 3),
        pages=(
            discovery.RTDayCollectionPage(offset=0, span_id=4, digest="0" * 64),
            discovery.RTDayCollectionPage(offset=30, span_id=5, digest="1" * 64),
        ),
    )

    with Farchive(tmp_path / "empty.farchive") as archive:
        found = discovery.discover_chronology(archive, "2026-11-03", collection=collection)

    assert found.discovery_status is discovery.RTDiscoveryStatus.MISSING
    assert found.pages == () and found.reported_total is None
    assert found.collection_bound is False
    assert [finding.rule_id for finding in found.findings] == [
        "ee_rt_chronology_page_missing",
        "ee_rt_chronology_collection_page_unread",
    ]
    failed, unread = found.findings
    assert failed.locator == _P0
    assert failed.detail["offset"] == 0
    assert failed.detail["source_error_kind"] == "missing_source"
    assert unread.locator == _P30
    assert unread.detail["offsets"] == (30,)
    assert unread.detail["declared_offsets"] == (0, 30)
    assert unread.detail["read_offsets"] == ()


def test_chronology_failed_first_page_does_not_match_a_single_page_collection(tmp_path):
    collection = discovery.RTDayCollection(
        collection_id="one-page-declared",
        day=date(2026, 11, 3),
        pages=(discovery.RTDayCollectionPage(offset=0, span_id=4, digest="0" * 64),),
    )

    with Farchive(tmp_path / "empty.farchive") as archive:
        found = discovery.discover_chronology(archive, "2026-11-03", collection=collection)

    assert found.pages == () and found.reported_total is None
    assert found.collection_bound is False
    assert [finding.rule_id for finding in found.findings] == ["ee_rt_chronology_page_missing"]
