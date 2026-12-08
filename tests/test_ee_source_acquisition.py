"""Checked RT source identity through exact, read-only archive locators."""

from datetime import UTC, datetime
import pytest
from farchive import Farchive

from lawvm.estonia.rt_archive import RTSourceError, read_legacy_rt_xml, read_rt_act

_BASE = "https://www.riigiteataja.ee"
_ACT = f"{_BASE}/akt/101.xml"
_API_ACT = f"{_BASE}/public-api/api/v1/akt/101/blob-xml"
_MASTER = f"{_BASE}/ilmunud_ilmumas.xml"
_DAILY = f"{_BASE}/ilmumised_tulemus.xml?kpv=27.03.2026&rtOsaId=2"
_GROUP = f"{_BASE}/akti_redaktsioonid.xml?grupiId=10"
_HTML = b'<!doctype html><html data-critters-container><head></head><body>Riigi Teataja</body></html>'


def _act(revision: str, *, namespace: str = "maarus_1_10.02.2010", group: str = "10") -> bytes:
    return f'''<oigusakt xmlns="{namespace}"><metaandmed><globaalID>{revision}</globaalID>
    <avaldamismarge><aktViide>{revision}</aktViide></avaldamismarge>
    <terviktekstiGrupiID>{group}</terviktekstiGrupiID></metaandmed><sisu/></oigusakt>'''.encode()


def _rss(locator: str) -> bytes:
    href = locator.replace("&", "&amp;")
    return f'''<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">
    <channel><atom:link rel="self" href="{href}"/><title>Riigi Teataja</title></channel></rss>'''.encode()


@pytest.mark.parametrize(("locator", "body"), [
    (_ACT, _HTML),
    (_ACT, _act("101")[:-2]),
    (_ACT, _act("102")),
    (_ACT, _act("101", namespace="unrelated")),
    (_ACT, _rss(_MASTER)),
    (_MASTER, _HTML),
    (_MASTER, _rss(_DAILY)),
    (_DAILY, _rss(_DAILY.replace("27.03", "26.03"))),
    (_GROUP, _rss(_MASTER)),
])
def test_checked_reader_rejects_malformed_or_wrong_identity(tmp_path, locator, body):
    path = tmp_path / "rt.farchive"
    with Farchive(path) as archive:
        archive.store(locator, body)
    with Farchive(path, readonly=True) as archive:
        with pytest.raises(RTSourceError, match="ee_rt_(invalid_xml|revision_mismatch|feed_identity_mismatch)"):
            read_legacy_rt_xml(archive, locator)


def test_recovery_is_exact_and_is_not_confirmation(tmp_path):
    path = tmp_path / "rt.farchive"
    with Farchive(path) as archive:
        for day, body in enumerate((_act("101", group="9"), _act("101"), _act("102"), _HTML), 1):
            archive.store(_ACT, body, observed_at=datetime(2026, 5, day, tzinfo=UTC))
        archive.store(_ACT.replace("101", "102"), _act("101"))
        before = archive.history(_ACT)
    with Farchive(path, readonly=True) as archive:
        checked = read_legacy_rt_xml(archive, _ACT)
        assert checked.data == _act("101") and not checked.current
        assert archive.history(_ACT) == before
        assert archive.get(_ACT) == _HTML


def test_legacy_redactions_recover_bound_history_and_reject_wrong_group(tmp_path):
    good = f'''<rss version="2.0"><channel><item><title>Law (27.03.2026)</title>
    <link>{_BASE}/akt/101</link></item></channel></rss>'''.encode()
    wrong = good.replace(b"/101", b"/102")
    path = tmp_path / "rt.farchive"
    with Farchive(path) as archive:
        archive.store(_ACT, _act("101"))
        archive.store(_ACT.replace("101", "102"), _act("102", group="99"))
        archive.store(_GROUP, wrong, observed_at=datetime(2026, 5, 1, tzinfo=UTC))
        with pytest.raises(RTSourceError, match="ee_rt_feed_identity_mismatch"):
            read_legacy_rt_xml(archive, _GROUP)
        archive.store(_GROUP, good, observed_at=datetime(2026, 5, 2, tzinfo=UTC))
        archive.store(_GROUP, wrong, observed_at=datetime(2026, 5, 3, tzinfo=UTC))
        before = archive.history(_GROUP)
    with Farchive(path, readonly=True) as archive:
        checked = read_legacy_rt_xml(archive, _GROUP)
        assert checked.data == good and not checked.current
        assert archive.history(_GROUP) == before


def test_poisoned_locator_cannot_borrow_valid_bytes_from_another_locator(tmp_path):
    with Farchive(tmp_path / "rt.farchive") as archive:
        archive.store(_ACT, _HTML)
        archive.store(_ACT.replace("101", "102"), _act("101"))
        with pytest.raises(RTSourceError, match="ee_rt_invalid_xml"):
            read_legacy_rt_xml(archive, _ACT)


def test_checked_api_blob_xml_uses_a_separate_locator(tmp_path):
    xml = _act("101", namespace="Juurakt")
    path = tmp_path / "rt.farchive"
    with Farchive(path) as archive:
        archive.store(_ACT, _HTML)
        archive.store(_API_ACT, xml)
        before = archive.history(_ACT)
    with Farchive(path, readonly=True) as archive:
        checked = read_rt_act(archive, "101")
        assert checked.span.locator == _API_ACT and checked.current
        assert checked.data == xml
        assert archive.history(_ACT) == before


@pytest.mark.parametrize("body", [_HTML, b'{"id": 101}', _act("102", namespace="Juurakt")])
def test_api_blob_xml_rejects_non_act_or_wrong_revision(tmp_path, body):
    path = tmp_path / "rt.farchive"
    with Farchive(path) as archive:
        archive.store(_API_ACT, body)
    with Farchive(path, readonly=True) as archive:
        with pytest.raises(RTSourceError, match="ee_rt_(invalid_xml|revision_mismatch)"):
            read_rt_act(archive, "101")


def test_api_reader_recovers_historical_api_span_ahead_of_legacy(tmp_path):
    xml = _act("101", namespace="Juurakt")
    with Farchive(tmp_path / "rt.farchive") as archive:
        archive.store(_ACT, _act("101"))
        archive.store(_API_ACT, xml, observed_at=datetime(2026, 6, 1, tzinfo=UTC))
        archive.store(_API_ACT, _HTML, observed_at=datetime(2026, 6, 2, tzinfo=UTC))
        before = archive.history(_API_ACT)
        checked = read_rt_act(archive, "101")
        assert checked.data == xml and not checked.current
        assert checked.span.span_id == before[1].span_id
        assert archive.history(_API_ACT) == before


def test_legacy_repeated_metadata_binds_only_one_revision(tmp_path):
    xml = _act("101", namespace="yksikakt_1_10.02.2010")
    fields = b'''<metaandmed><globaalID>101</globaalID><avaldamismarge>
    <aktViide>http://www.riigiteataja.ee/akt/101</aktViide></avaldamismarge></metaandmed>'''
    wrong = xml.replace(b"<sisu/>", fields.replace(b"/akt/101", b"/akt/102") + b"<sisu/>")
    right = xml.replace(b"<sisu/>", fields + b"<sisu/>")
    path = tmp_path / "rt.farchive"
    with Farchive(path) as archive:
        archive.store(_ACT, wrong)
        with pytest.raises(RTSourceError, match="ee_rt_revision_mismatch"):
            read_legacy_rt_xml(archive, _ACT)
        archive.store(_ACT, right)
    with Farchive(path, readonly=True) as archive:
        assert read_legacy_rt_xml(archive, _ACT).data == right
