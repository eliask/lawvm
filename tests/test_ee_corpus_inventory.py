"""The Estonia acquisition-gap report answers each explicitly declared population."""

import hashlib
import json
import sys
from argparse import Namespace
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TypedDict

import pytest
from farchive import Farchive

from lawvm.estonia import corpus_inventory as inventory
from lawvm.estonia import rt_discovery as discovery
from lawvm.estonia.rt_archive import RT_API, api_act_locator
from lawvm.runtime_frame_reserve import cli_main
from lawvm.tools import ee_corpus

_FIXTURES = Path(__file__).parent / "fixtures" / "ee_public_api"
_GROUP = "1022995"
_EMPTY_GROUP = "999999999"
_LIST = f"{RT_API}/akt/{_GROUP}/redaktsioonid"
_EMPTY_LIST = f"{RT_API}/akt/{_EMPTY_GROUP}/redaktsioonid"
_P0 = f"{RT_API}/akt/kronoloogia?date=2026-11-03&searchAfter=0"
_P30 = f"{RT_API}/akt/kronoloogia?date=2026-11-03&searchAfter=30"
_HTML = b"<!doctype html><html data-critters-container><body>Riigi Teataja</body></html>"


def _body(name: str) -> bytes:
    return (_FIXTURES / name).read_bytes()


def _revisions() -> tuple[str, ...]:
    entries = discovery.decode_redaction_list(_body("redaction-list-1022995.json"), _LIST)[0]
    return tuple(entry.revision for entry in entries)


def _act_xml(revision: str, group: str) -> bytes:
    return (
        f'<oigusakt xmlns="Juurakt"><metaandmed><globaalID>{revision}</globaalID>'
        f"<avaldamismarge><aktViide>{revision}</aktViide></avaldamismarge>"
        f"<terviktekstiGrupiID>{group}</terviktekstiGrupiID></metaandmed><sisu/></oigusakt>"
    ).encode()


def _notice(number: str = "1") -> str:
    return f"RT I, 03.11.2026, {number}"


def _chronology_row(revision: int) -> dict[str, object]:
    return {
        "id": revision,
        "title": f"Act {revision}",
        "publicationNotice": _notice(str(revision)[-1]),
        "issuer": "Vabariigi Valitsus",
        "number": "1",
        "validityDateStart": "2026-11-05T22:00:00Z",
        "validityDateEnd": None,
        "status": "avaldatud",
        "reportType": "määrus",
        "avaldamiseKp": "2026-11-02T22:00:00Z",
        "kehtivKehtetus": False,
        "tekstiliik": "algtekst",
    }


def _chronology_page(total: int, rows: list[dict[str, object]]) -> bytes:
    return json.dumps({"kokku": total, "tulemused": rows}).encode()


def _day_rows(first: int, count: int) -> list[dict[str, object]]:
    return [_chronology_row(first + index) for index in range(count)]


class _PageEvidence(TypedDict):
    offset: int
    span_id: int
    digest: str


def _page(archive: Farchive, locator: str, offset: int) -> _PageEvidence:
    span = archive.resolve(locator)
    assert span is not None
    return {"offset": offset, "span_id": span.span_id, "digest": span.digest}


def _run(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    archive_path: Path,
    manifest: Mapping[str, object],
    capsys: pytest.CaptureFixture[str],
    *,
    as_json: bool = True,
) -> Any:
    manifest_path = tmp_path / "acquisition-manifest.json"
    manifest_path.write_text(json.dumps(dict(manifest)), encoding="utf-8")
    argv = ["lawvm", "ee-corpus", "inventory", "--db", str(archive_path), "--manifest", str(manifest_path)]
    if as_json:
        argv.append("--json")
    monkeypatch.setattr(sys, "argv", argv)
    cli_main()
    output = capsys.readouterr().out
    return json.loads(output) if as_json else output


def _run_raw_manifest(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    archive_path: Path,
    data: bytes,
) -> None:
    manifest_path = tmp_path / "raw-manifest.json"
    manifest_path.write_bytes(data)
    monkeypatch.setattr(
        sys,
        "argv",
        ["lawvm", "ee-corpus", "inventory", "--db", str(archive_path), "--manifest", str(manifest_path)],
    )
    cli_main()


def _item(payload: dict[str, Any], key: str) -> dict[str, Any]:
    matches = [item for item in payload["items"] if item["key"] == key]
    assert len(matches) == 1
    return matches[0]


def test_inventory_reports_current_members_declared_collection_and_source_reads(tmp_path, capsys, monkeypatch):
    path = tmp_path / "rt.farchive"
    revisions = _revisions()
    with Farchive(path) as archive:
        archive.store(_LIST, _body("redaction-list-1022995.json"))
        for revision in revisions:
            archive.store(api_act_locator(revision), _act_xml(revision, _GROUP))
        archive.store(_P0, _body("chronology-2026-11-03-p0.json"))
        archive.store(_P30, _body("chronology-2026-11-03-p30.json"))
        collection = {
            "id": "observation-2026-11-03",
            "day": "2026-11-03",
            "pages": [_page(archive, _P0, 0), _page(archive, _P30, 30)],
        }
        archive.store(api_act_locator("777000000001"), _act_xml("777000000001", "777"))
    manifest = {
        "groups": [{"group": _GROUP}],
        "days": [{"day": "2026-11-03", "collection": collection}],
        "pairs": [{"group": _GROUP, "base": revisions[1], "amendments": ["777000000001"], "oracle": revisions[0]}],
    }

    payload = _run(monkeypatch, tmp_path, path, manifest, capsys)

    assert payload["summary"] == {
        "current_members": 1,
        "matches_declared_collection": 1,
        "source_reads_verified": 1,
    }
    assert payload["manifest"]["sha256"] and payload["manifest"]["groups"] == 1
    assert payload["archive"]["readonly"] is True
    group = _item(payload, _GROUP)
    assert group["disposition"] == "current_members"
    assert group["evidence"]["list_status"] == "complete"
    assert len(group["evidence"]["members"]) == 14
    assert {member["disposition"] for member in group["evidence"]["members"]} == {"current"}
    day = _item(payload, "2026-11-03")
    assert day["disposition"] == "matches_declared_collection"
    assert day["evidence"]["accounted_rows"] == day["evidence"]["reported_total"] == 38
    assert day["evidence"]["matches_declared_collection"] is True
    assert "does not establish that the writer acquired those pages in one attempt" in day["reason"]
    assert day["evidence"]["publication_parts"] == {"RT I": 13, "RT III": 3, "RT IV": 22}
    pair = _item(payload, f"{revisions[1]}+777000000001->{revisions[0]} ({_GROUP})")
    assert pair["disposition"] == "source_reads_verified"
    assert [read["role"] for read in pair["evidence"]["reads"]] == ["base", "amendment", "oracle"]
    assert {read["disposition"] for read in pair["evidence"]["reads"]} == {"current"}
    assert pair["evidence"]["comparison_performed"] is False
    assert payload["scoring"]["scoring_status"].startswith("disabled")
    assert len(payload["scoring"]["required_bindings"]) == 6

    text = _run(monkeypatch, tmp_path, path, manifest, capsys, as_json=False)
    assert "EE acquisition-gap inventory (read-only)" in text
    assert "scoring : disabled" in text
    assert "before scoring, the comparison receiver must carry:" in text
    assert "matches_declared_collection" in text
    assert "source_reads_verified" in text
    assert "declaration match, not acquisition custody" in text
    assert "source-read verification, not a comparison" in text


def test_inventory_keeps_a_day_without_collection_evidence_as_observation_only(tmp_path, capsys, monkeypatch):
    path = tmp_path / "rt.farchive"
    with Farchive(path) as archive:
        archive.store(_P0, _body("chronology-2026-11-03-p0.json"))
        archive.store(_P30, _body("chronology-2026-11-03-p30.json"))
    manifest = {"days": [{"day": "2026-11-03"}]}

    payload = _run(monkeypatch, tmp_path, path, manifest, capsys)

    day = _item(payload, "2026-11-03")
    assert day["disposition"] == "observation_only"
    assert day["evidence"]["accounted_rows"] == day["evidence"]["reported_total"] == 38
    assert day["evidence"]["collection_id"] == "" and day["evidence"]["matches_declared_collection"] is False
    assert day["evidence"]["publication_parts"] == {"RT I": 13, "RT III": 3, "RT IV": 22}
    assert [finding["rule_id"] for finding in day["evidence"]["findings"]] == ["ee_rt_chronology_collection_unbound"]
    assert "collection_unbound" in day["reason"]
    assert payload["summary"] == {"observation_only": 1}


def test_inventory_does_not_verify_equal_totals_from_a_mixed_collection(tmp_path, capsys, monkeypatch):
    path = tmp_path / "rt.farchive"
    a_rows, a_tail = _day_rows(101112026001, 30), _day_rows(101112026031, 8)
    b_rows = _day_rows(201112026001, 30)
    with Farchive(path) as archive:
        archive.store(_P0, _chronology_page(38, a_rows), observed_at=datetime(2026, 12, 1, tzinfo=UTC))
        archive.store(_P30, _chronology_page(38, a_tail), observed_at=datetime(2026, 12, 1, tzinfo=UTC))
        archive.store(_P0, _chronology_page(38, b_rows), observed_at=datetime(2026, 12, 2, tzinfo=UTC))
        b0 = archive.resolve(_P0)
        assert b0 is not None
        declared_b30 = {"offset": 30, "span_id": b0.span_id + 1000, "digest": "b" * 64}
        collection = {
            "id": "collection-b",
            "day": "2026-11-03",
            "pages": [{"offset": 0, "span_id": b0.span_id, "digest": b0.digest}, declared_b30],
        }
    manifest = {"days": [{"day": "2026-11-03", "collection": collection}]}

    payload = _run(monkeypatch, tmp_path, path, manifest, capsys)

    day = _item(payload, "2026-11-03")
    assert day["disposition"] == "inconsistent"
    assert day["evidence"]["accounted_rows"] == day["evidence"]["reported_total"] == 38
    assert day["evidence"]["matches_declared_collection"] is False
    assert day["evidence"]["pages"][0]["digest"] == b0.digest
    assert day["evidence"]["pages"][1]["digest"] != declared_b30["digest"]
    assert day["reason"].startswith("ee_rt_chronology_collection_span_mismatch")


def test_inventory_reports_missing_and_malformed_pages(tmp_path, capsys, monkeypatch):
    missing_path = tmp_path / "missing.farchive"
    with Farchive(missing_path) as archive:
        archive.store(_P0, _body("chronology-2026-11-03-p0.json"))
        p0 = _page(archive, _P0, 0)
    declared_lost = {"offset": 30, "span_id": p0["span_id"] + 1000, "digest": "c" * 64}
    missing_manifest = {
        "days": [{"day": "2026-11-03", "collection": {"id": "short", "day": "2026-11-03", "pages": [p0, declared_lost]}}]
    }
    missing = _item(_run(monkeypatch, tmp_path, missing_path, missing_manifest, capsys), "2026-11-03")
    assert missing["disposition"] == "incomplete"
    assert missing["evidence"]["accounted_rows"] == 30 and missing["evidence"]["unaccounted_rows"] == 8
    assert missing["evidence"]["matches_declared_collection"] is False
    assert missing["evidence"]["pages"][0]["offset"] == 0 and len(missing["evidence"]["pages"]) == 1
    assert missing["reason"].startswith("ee_rt_chronology_page_missing")

    malformed_path = tmp_path / "malformed.farchive"
    with Farchive(malformed_path) as archive:
        archive.store(_P0, _HTML)
        malformed_page = _page(archive, _P0, 0)
    malformed_manifest = {
        "days": [
            {"day": "2026-11-03", "collection": {"id": "html", "day": "2026-11-03", "pages": [malformed_page]}}
        ]
    }
    malformed = _item(_run(monkeypatch, tmp_path, malformed_path, malformed_manifest, capsys), "2026-11-03")
    assert malformed["disposition"] == "malformed"
    assert malformed["reason"].startswith("ee_rt_chronology_page_malformed")


def test_inventory_distinguishes_current_unheld_rejected_unbound_and_wrong_group(tmp_path, capsys, monkeypatch):
    revisions = _revisions()
    path = tmp_path / "rt.farchive"
    with Farchive(path) as archive:
        archive.store(_LIST, _body("redaction-list-1022995.json"))
        archive.store(api_act_locator(revisions[0]), _act_xml(revisions[0], _GROUP))
        archive.store(api_act_locator(revisions[1]), _act_xml(revisions[1], "777"))
        archive.store(api_act_locator(revisions[2]), _act_xml(revisions[2], ""))
        archive.store(api_act_locator(revisions[3]), _HTML)
        archive.store(
            api_act_locator(revisions[4]), _act_xml(revisions[4], _GROUP), observed_at=datetime(2026, 12, 1, tzinfo=UTC)
        )
        archive.store(api_act_locator(revisions[4]), _HTML, observed_at=datetime(2026, 12, 2, tzinfo=UTC))
    manifest = {"groups": [{"group": _GROUP}]}

    payload = _run(monkeypatch, tmp_path, path, manifest, capsys)

    group = _item(payload, _GROUP)
    assert group["disposition"] == "observation_only"
    dispositions = {member["revision"]: member["disposition"] for member in group["evidence"]["members"]}
    assert dispositions[revisions[0]] == "current"
    assert dispositions[revisions[1]] == "wrong_group"
    assert dispositions[revisions[2]] == "unbound"
    assert dispositions[revisions[3]] == "rejected"
    assert dispositions[revisions[4]] == "historical"
    assert set(dispositions.values()) == {"current", "wrong_group", "unbound", "rejected", "historical", "unheld"}
    assert "current=1" in group["reason"] and "unheld=9" in group["reason"]
    rules = [finding["rule_id"] for finding in group["evidence"]["findings"]]
    assert rules == [
        "ee_rt_redaction_list_member_group_mismatch",
        "ee_rt_redaction_list_member_unbound",
        "ee_rt_redaction_list_member_historical",
        "ee_rt_redaction_list_member_rejected",
        "ee_rt_redaction_list_members_unheld",
    ]

    text = _run(monkeypatch, tmp_path, path, manifest, capsys, as_json=False)
    assert f"group {_GROUP}" in text and "observation_only" in text
    assert "current=1" in text and "historical=1" in text
    assert f"redaction_member {revisions[4]}@" in text and "historical" in text


def test_inventory_reports_an_ambiguous_empty_redaction_list(tmp_path, capsys, monkeypatch):
    path = tmp_path / "rt.farchive"
    with Farchive(path) as archive:
        archive.store(_EMPTY_LIST, _body("redaction-list-empty-999999999.json"))
    manifest = {"groups": [{"group": _EMPTY_GROUP}]}

    payload = _run(monkeypatch, tmp_path, path, manifest, capsys)

    group = _item(payload, _EMPTY_GROUP)
    assert group["disposition"] == "ambiguous_empty"
    assert group["reason"].startswith("ee_rt_redaction_list_empty_ambiguous")
    assert group["evidence"]["revisions"] == []


def test_inventory_refuses_a_day_collection_for_another_day(tmp_path, capsys, monkeypatch):
    path = tmp_path / "rt.farchive"
    with Farchive(path) as archive:
        archive.store(_P0, _body("chronology-2026-11-03-p0.json"))
        archive.store(_P30, _body("chronology-2026-11-03-p30.json"))
        pages = [_page(archive, _P0, 0), _page(archive, _P30, 30)]
    manifest = {"days": [{"day": "2026-11-03", "collection": {"id": "wrong-day", "day": "2026-11-04", "pages": pages}}]}

    payload = _run(monkeypatch, tmp_path, path, manifest, capsys)

    day = _item(payload, "2026-11-03")
    assert day["disposition"] == "inconsistent"
    assert day["reason"].startswith("ee_rt_chronology_collection_day_mismatch")
    assert day["evidence"]["accounted_rows"] == 38


def test_inventory_is_read_only(tmp_path, capsys, monkeypatch):
    path = tmp_path / "rt.farchive"
    with Farchive(path) as archive:
        archive.store(_P0, _body("chronology-2026-11-03-p0.json"))
        archive.store(_P30, _body("chronology-2026-11-03-p30.json"))
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    manifest = {"days": [{"day": "2026-11-03"}]}

    _run(monkeypatch, tmp_path, path, manifest, capsys)

    assert hashlib.sha256(path.read_bytes()).hexdigest() == before


def _store_a_day(archive: Farchive, *, observed_at: datetime) -> tuple[_PageEvidence, _PageEvidence]:
    rows, tail = _day_rows(101112026001, 30), _day_rows(101112026031, 8)
    archive.store(_P0, _chronology_page(38, rows), observed_at=observed_at)
    archive.store(_P30, _chronology_page(38, tail), observed_at=observed_at)
    return _page(archive, _P0, 0), _page(archive, _P30, 30)


def _store_b_head(archive: Farchive) -> _PageEvidence:
    rows = _day_rows(201112026001, 30)
    archive.store(_P0, _chronology_page(38, rows), observed_at=datetime(2026, 12, 2, tzinfo=UTC))
    return _page(archive, _P0, 0)


def test_registered_cli_reports_a_day_only_as_matching_its_declared_collection(tmp_path, capsys, monkeypatch):
    coherent = tmp_path / "coherent.farchive"
    with Farchive(coherent) as archive:
        a0, a30 = _store_a_day(archive, observed_at=datetime(2026, 12, 1, tzinfo=UTC))
        original = {"id": "collection-a", "day": "2026-11-03", "pages": [a0, a30]}
    manifest = {"days": [{"day": "2026-11-03", "collection": original}]}

    payload = _run(monkeypatch, tmp_path, coherent, manifest, capsys)
    day = _item(payload, "2026-11-03")
    assert day["disposition"] == "matches_declared_collection"
    assert day["evidence"]["accounted_rows"] == day["evidence"]["reported_total"] == 38
    assert day["evidence"]["unaccounted_rows"] == day["evidence"]["excess_rows"] == 0
    assert day["evidence"]["matches_declared_collection"] is True
    assert payload["summary"] == {"matches_declared_collection": 1}
    text = _run(monkeypatch, tmp_path, coherent, manifest, capsys, as_json=False)
    assert "matches_declared_collection" in text
    assert "declaration match, not acquisition custody" in text
    assert "rows: 38/38 unaccounted=0 excess=0" in text

    mixed = tmp_path / "mixed.farchive"
    with Farchive(mixed) as archive:
        a0, a30 = _store_a_day(archive, observed_at=datetime(2026, 12, 1, tzinfo=UTC))
        b0 = _store_b_head(archive)
        original = {"id": "collection-a", "day": "2026-11-03", "pages": [a0, a30]}
        assembled = {"id": "caller-assembled", "day": "2026-11-03", "pages": [b0, a30]}

    refused = _item(
        _run(monkeypatch, tmp_path, mixed, {"days": [{"day": "2026-11-03", "collection": original}]}, capsys),
        "2026-11-03",
    )
    assert refused["disposition"] == "inconsistent"
    assert refused["reason"].startswith("ee_rt_chronology_collection_span_mismatch")
    assert refused["evidence"]["accounted_rows"] == refused["evidence"]["reported_total"] == 38
    assert refused["evidence"]["unaccounted_rows"] == 0
    assert refused["evidence"]["matches_declared_collection"] is False
    refused_text = _run(
        monkeypatch, tmp_path, mixed, {"days": [{"day": "2026-11-03", "collection": original}]}, capsys, as_json=False
    )
    assert "inconsistent" in refused_text
    assert "rows: 38/38 unaccounted=0 excess=0" in refused_text

    matched = _item(
        _run(monkeypatch, tmp_path, mixed, {"days": [{"day": "2026-11-03", "collection": assembled}]}, capsys),
        "2026-11-03",
    )
    assert matched["disposition"] == "matches_declared_collection"
    assert matched["evidence"]["accounted_rows"] == matched["evidence"]["reported_total"] == 38
    assert matched["evidence"]["matches_declared_collection"] is True
    assert matched["evidence"]["pages"][0]["digest"] == b0["digest"]
    assert matched["evidence"]["pages"][1]["digest"] == a30["digest"]
    matched_text = _run(
        monkeypatch, tmp_path, mixed, {"days": [{"day": "2026-11-03", "collection": assembled}]}, capsys, as_json=False
    )
    assert "matches_declared_collection" in matched_text
    assert "rows: 38/38 unaccounted=0 excess=0" in matched_text


def test_registered_cli_refuses_a_declared_offset_the_read_never_produced(tmp_path, capsys, monkeypatch):
    path = tmp_path / "extra.farchive"
    zero_locator = f"{RT_API}/akt/kronoloogia?date=2026-11-04&searchAfter=0"
    with Farchive(path) as archive:
        a0, a30 = _store_a_day(archive, observed_at=datetime(2026, 12, 1, tzinfo=UTC))
        archive.store(zero_locator, b'{"kokku":0,"tulemused":[]}')
        extra = _page(archive, zero_locator, 38)
        collection = {"id": "extra-offset", "day": "2026-11-03", "pages": [a0, a30, extra]}
    manifest = {"days": [{"day": "2026-11-03", "collection": collection}]}

    payload = _run(monkeypatch, tmp_path, path, manifest, capsys)
    day = _item(payload, "2026-11-03")
    assert day["disposition"] == "inconsistent"
    assert day["evidence"]["accounted_rows"] == day["evidence"]["reported_total"] == 38
    assert day["evidence"]["unaccounted_rows"] == 0
    assert day["evidence"]["matches_declared_collection"] is False
    assert [page["offset"] for page in day["evidence"]["pages"]] == [0, 30]
    unread = next(finding for finding in day["evidence"]["findings"] if finding["rule_id"].endswith("page_unread"))
    assert unread["detail"]["offsets"] == [38]
    assert unread["detail"]["read_offsets"] == [0, 30]
    text = _run(monkeypatch, tmp_path, path, manifest, capsys, as_json=False)
    assert "ee_rt_chronology_collection_page_unread" in text
    assert "rows: 38/38 unaccounted=0 excess=0" in text


def test_registered_cli_refuses_non_finite_json_and_keeps_a_zero_row_day(tmp_path, capsys, monkeypatch):
    cases = tuple(
        (tmp_path / f"non-finite-{index}.farchive", token)
        for index, token in enumerate(("NaN", "Infinity", "-Infinity"))
    )
    for path, token in cases:
        with Farchive(path) as archive:
            archive.store(_P0, f'{{"kokku":0,"tulemused":[],"debug":{token}}}'.encode())
            collection = {"id": "non-finite", "day": "2026-11-03", "pages": [_page(archive, _P0, 0)]}
        payload = _run(
            monkeypatch, tmp_path, path, {"days": [{"day": "2026-11-03", "collection": collection}]}, capsys
        )
        day = _item(payload, "2026-11-03")
        assert day["disposition"] == "malformed"
        assert day["reason"].startswith("ee_rt_chronology_page_malformed")
        finding = day["evidence"]["findings"][0]
        assert finding["detail"]["source_error_kind"] == "non_finite_json_constant"
        assert token in finding["detail"]["source_error"]

    manifest_data = b'{"days": [{"day": "2026-11-03"}], "debug": NaN}'
    with pytest.raises(SystemExit) as excinfo:
        _run_raw_manifest(monkeypatch, tmp_path, cases[0][0], manifest_data)
    assert excinfo.value.code == 2
    assert "non_finite_json_constant" in capsys.readouterr().err

    zero = tmp_path / "zero.farchive"
    zero_locator = f"{RT_API}/akt/kronoloogia?date=2026-11-04&searchAfter=0"
    with Farchive(zero) as archive:
        archive.store(zero_locator, b'{"kokku":0,"tulemused":[]}')
        collection = {"id": "empty-day", "day": "2026-11-04", "pages": [_page(archive, zero_locator, 0)]}
    manifest = {"days": [{"day": "2026-11-04", "collection": collection}]}
    payload = _run(monkeypatch, tmp_path, zero, manifest, capsys)
    day = _item(payload, "2026-11-04")
    assert day["disposition"] == "matches_declared_collection"
    assert day["evidence"]["reported_total"] == day["evidence"]["accounted_rows"] == 0
    assert day["evidence"]["matches_declared_collection"] is True
    text = _run(monkeypatch, tmp_path, zero, manifest, capsys, as_json=False)
    assert "rows: 0/0 unaccounted=0 excess=0" in text


def test_inventory_accounts_an_unadmitted_attachment_without_substituting_legacy_xml(tmp_path, capsys, monkeypatch):
    path = tmp_path / "pair.farchive"
    oracle = _act_xml("103", _GROUP).replace(
        b"<sisu/>", b'<sisu><fail id="file-103" failNimi="appendix.pdf" failVorming="pdf"/></sisu>',
    )
    with Farchive(path) as archive:
        archive.store(api_act_locator("101"), _act_xml("101", _GROUP))
        archive.store(api_act_locator("102"), _act_xml("102", "11"))
        archive.store(api_act_locator("103"), oracle)
        archive.store(
            "https://www.riigiteataja.ee/akt/103.xml",
            _act_xml("103", _GROUP).replace(b"Juurakt", b"maarus_1_10.02.2010"),
        )
        archive.store(f"{RT_API}/akt/aktilisa/103/appendix.pdf", b"%PDF-1.7")
    payload = _run(monkeypatch, tmp_path, path, {
        "pairs": [{"group": _GROUP, "base": "101", "amendments": ["102"], "oracle": "103"}],
    }, capsys)
    pair = payload["items"][0]
    assert pair["disposition"] == "rejected"
    assert pair["evidence"]["comparison_performed"] is False
    base, amendment, rejected = pair["evidence"]["reads"]
    assert base["disposition"] == amendment["disposition"] == "current"
    assert rejected["disposition"] == "rejected" and rejected["current"] is True
    assert rejected["locator"] == api_act_locator("103")
    assert rejected["digest"] == hashlib.sha256(oracle).hexdigest()
    assert "ee_rt_external_attachments_unverified" in rejected["reason"]
    assert "appendix.pdf [id=file-103]" in rejected["reason"]


def test_registered_cli_labels_a_missing_pair_read_as_unheld(tmp_path, capsys, monkeypatch):
    revisions = _revisions()
    path = tmp_path / "pair.farchive"
    with Farchive(path) as archive:
        archive.store(_LIST, _body("redaction-list-1022995.json"))
        archive.store(api_act_locator(revisions[1]), _act_xml(revisions[1], _GROUP))
        archive.store(api_act_locator(revisions[0]), _act_xml(revisions[0], _GROUP))
    manifest = {"pairs": [{"group": _GROUP, "base": revisions[1], "amendments": ["777000000001"], "oracle": revisions[0]}]}

    payload = _run(monkeypatch, tmp_path, path, manifest, capsys)
    pair = payload["items"][0]
    assert pair["disposition"] == "unheld"
    assert pair["evidence"]["comparison_performed"] is False
    assert {read["role"]: read["disposition"] for read in pair["evidence"]["reads"]} == {
        "base": "current",
        "amendment": "unheld",
        "oracle": "current",
    }
    text = _run(monkeypatch, tmp_path, path, manifest, capsys, as_json=False)
    assert "comparison: performed=false (source-read verification only)" in text


def test_registered_cli_help_states_the_narrowed_propositions(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["lawvm", "ee-corpus", "inventory", "--help"])
    with pytest.raises(SystemExit) as excinfo:
        cli_main()
    assert excinfo.value.code == 0
    help_text = " ".join(capsys.readouterr().out.split())
    assert "matches_declared_collection" in help_text
    assert "does not establish that the writer acquired the pages in one attempt" in help_text
    assert "comparison_performed=false" in help_text


def test_registered_cli_names_declared_offsets_a_failed_first_page_never_reached(tmp_path, capsys, monkeypatch):
    path = tmp_path / "empty.farchive"
    with Farchive(path):
        pass
    collection = {
        "id": "declared-before-the-read",
        "day": "2026-11-03",
        "pages": [
            {"offset": 0, "span_id": 4, "digest": "0" * 64},
            {"offset": 30, "span_id": 5, "digest": "1" * 64},
        ],
    }
    manifest = {"days": [{"day": "2026-11-03", "collection": collection}]}

    day = _item(_run(monkeypatch, tmp_path, path, manifest, capsys), "2026-11-03")

    assert day["disposition"] == "missing"
    assert day["evidence"]["reported_total"] is None
    assert day["evidence"]["accounted_rows"] == 0
    assert day["evidence"]["matches_declared_collection"] is False
    findings = {finding["rule_id"]: finding for finding in day["evidence"]["findings"]}
    failed = findings["ee_rt_chronology_page_missing"]
    assert failed["detail"]["offset"] == 0
    assert failed["detail"]["source_error_kind"] == "missing_source"
    unread = findings["ee_rt_chronology_collection_page_unread"]
    assert unread["detail"]["offsets"] == [30]
    assert unread["detail"]["declared_offsets"] == [0, 30]
    assert unread["detail"]["read_offsets"] == []

    text = _run(monkeypatch, tmp_path, path, manifest, capsys, as_json=False)
    assert "rows: 0/? unaccounted=0 excess=0" in text
    assert "matches_declared_collection=false" in text
    assert "ee_rt_chronology_page_missing" in text
    assert "ee_rt_chronology_collection_page_unread" in text


def test_manifest_admission_refuses_ambiguous_declarations():
    with pytest.raises(inventory.EEInventoryManifestError, match="declares no groups"):
        inventory.decode_manifest(b"{}")
    with pytest.raises(inventory.EEInventoryManifestError, match="unknown members"):
        inventory.decode_manifest(b'{"groups": [{"group": "1", "verify": true}]}')
    with pytest.raises(inventory.EEInventoryManifestError, match="duplicate_object_key"):
        inventory.decode_manifest(b'{"groups": [], "groups": []}')
    with pytest.raises(inventory.EEInventoryManifestError, match="same group more than once"):
        inventory.decode_manifest(b'{"groups": [{"group": "1"}, {"group": "1"}]}')
    with pytest.raises(inventory.EEInventoryManifestError, match="at least one amendment"):
        inventory.decode_manifest(
            b'{"pairs": [{"group": "1", "base": "2", "amendments": [], "oracle": "3"}]}'
        )
    with pytest.raises(inventory.EEInventoryManifestError, match="does not start at offset 0"):
        inventory.decode_manifest(
            b'{"days": [{"day": "2026-11-03", "collection": {"id": "c", "day": "2026-11-03", '
            b'"pages": [{"offset": 30, "span_id": 1, "digest": "d"}]}}]}'
        )


def test_inventory_cli_reports_a_manifest_error_without_opening_the_archive(tmp_path, capsys):
    manifest_path = tmp_path / "bad-manifest.json"
    manifest_path.write_text('{"groups": [], "days": [], "pairs": []}', encoding="utf-8")
    args = Namespace(db=str(tmp_path / "missing.farchive"), manifest=str(manifest_path), json=False)
    with pytest.raises(SystemExit) as excinfo:
        ee_corpus.run_inventory(args)
    assert excinfo.value.code == 1
    assert "archive not found" in capsys.readouterr().err

    empty_archive = tmp_path / "rt.farchive"
    with Farchive(empty_archive):
        pass
    args = Namespace(db=str(empty_archive), manifest=str(manifest_path), json=False)
    with pytest.raises(SystemExit) as excinfo:
        ee_corpus.run_inventory(args)
    assert excinfo.value.code == 2
    assert "ee_inventory_manifest" in capsys.readouterr().err
