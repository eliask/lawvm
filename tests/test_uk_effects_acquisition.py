"""Production-path tests for the legacy on-disk UK effects pager."""

from __future__ import annotations

from pathlib import Path
from typing import Any, cast

import pytest

from lawvm.uk_legislation import effects
from lawvm.uk_legislation.effects import (
    UKXmlAcquisitionError,
    UKEffectsFeedAcquisitionError,
    UKEffectsFeedAcquisitionFailure,
    UKSourceTableColumnRecovery,
    fetch_effects_for_statute,
    fetch_metadata_for_statute,
    load_effects_for_statute,
    parse_effects_from_bytes,
)


_LEG_NS = "http://www.legislation.gov.uk/namespaces/legislation"


def _feed(*, total_pages: str, body: str = "") -> bytes:
    return (
        f'<feed xmlns:leg="{_LEG_NS}">'
        f"<leg:totalPages>{total_pages}</leg:totalPages>{body}</feed>"
    ).encode()


def _metadata_xml(*, number_of_provisions: str = "0") -> bytes:
    return (
        "<Legislation NumberOfProvisions=\""
        + number_of_provisions
        + "\"><MetaData><Title>"
        + ("A sufficiently long metadata title for the XML acquisition gate." * 2)
        + "</Title></MetaData></Legislation>"
    ).encode()


def _effect_feed(effect_id: str) -> bytes:
    return (
        '<feed xmlns="http://www.w3.org/2005/Atom" '
        'xmlns:ukm="http://www.legislation.gov.uk/namespaces/metadata">'
        f"<entry><ukm:Effect EffectId=\"{effect_id}\" Type=\"inserted\" "
        'Applied="true"/></entry></feed>'
    ).encode()


def test_source_effect_acquisition_carriers_reject_untyped_positions() -> None:
    with pytest.raises(TypeError, match="source_column must be an integer"):
        UKSourceTableColumnRecovery(source_column=cast(Any, "1"), live_column=1)
    with pytest.raises(TypeError, match="page must be an integer"):
        UKEffectsFeedAcquisitionFailure(
            statute_id="ukpga/2020/17",
            page=cast(Any, "1"),
            url="https://example.test/data.feed",
            rule_id="uk_effect_feed_failure",
            reason_code="malformed",
            source_preview="<feed/>",
        )


def test_fetch_metadata_for_statute_writes_only_gate_admitted_xml(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    payload = _metadata_xml()
    monkeypatch.setattr(effects, "_download_bytes", lambda _url: payload)
    dest = tmp_path / "nested" / "metadata.xml"

    fetch_metadata_for_statute("ukpga/2020/17", dest)

    assert dest.read_bytes() == payload


@pytest.mark.parametrize(
    ("payload", "status"),
    [
        (b"<html><body>" + (b"temporary error " * 12) + b"</body></html>", "non_xml"),
        (b"<Legislation>" + (b"truncated " * 20), "xml_parse_error"),
        (b"<Legislation/>", "too_small"),
    ],
)
def test_fetch_metadata_for_statute_rejects_unadmitted_xml_without_overwriting(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    payload: bytes,
    status: str,
) -> None:
    dest = tmp_path / "metadata.xml"
    prior = _metadata_xml(number_of_provisions="4")
    dest.write_bytes(prior)
    monkeypatch.setattr(effects, "_download_bytes", lambda _url: payload)

    with pytest.raises(UKXmlAcquisitionError) as caught:
        fetch_metadata_for_statute("ukpga/2020/17", dest)

    error = caught.value
    assert error.state.error_code == status
    assert error.url.endswith("/ukpga/2020/17/data.xml")
    assert dest.read_bytes() == prior


def test_fetch_effects_for_statute_validates_each_page_before_writing(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    first_url = (
        "https://www.legislation.gov.uk/changes/affected/ukpga/2020/17/"
        "data.feed?results-count=50&sort=modified"
    )
    second_url = f"{first_url}&page=2"
    payloads = {
        first_url: _feed(total_pages="2", body="<entry id='first'/>"),
        second_url: _feed(total_pages="2", body="<entry id='second'/>"),
    }
    calls: list[str] = []

    def fake_download(url: str) -> bytes:
        calls.append(url)
        return payloads[url]

    monkeypatch.setattr(effects, "_download_bytes", fake_download)

    dest_dir = tmp_path / "effects" / "ukpga" / "2020" / "17"
    assert fetch_effects_for_statute("ukpga/2020/17", dest_dir) == 2

    assert calls == [first_url, second_url]
    assert (dest_dir / "data.feed").read_bytes() == payloads[first_url]
    assert (dest_dir / "pages" / "page-2.feed").read_bytes() == payloads[second_url]


def test_fetch_effects_for_statute_publishes_source_proved_empty_feed(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    payload = _feed(
        total_pages="0",
        body=(
            '<openSearch:totalResults xmlns:openSearch="'
            'http://a9.com/-/spec/opensearch/1.1/">0</openSearch:totalResults>'
        ),
    )
    dest_dir = tmp_path / "effects"
    pages_dir = dest_dir / "pages"
    pages_dir.mkdir(parents=True)
    (pages_dir / "page-2.feed").write_bytes(b"old numbered page")
    (pages_dir / "notes.feed").write_bytes(b"keep auxiliary artifact")

    monkeypatch.setattr(effects, "_download_bytes", lambda _url: payload)

    assert fetch_effects_for_statute("ukpga/2020/17", dest_dir) == 0
    assert (dest_dir / "data.feed").read_bytes() == payload
    assert not (pages_dir / "page-2.feed").exists()
    assert (pages_dir / "notes.feed").read_bytes() == b"keep auxiliary artifact"


@pytest.mark.parametrize(
    ("body", "reason_code"),
    [
        ("<entry/>", "zero_page_count_with_entries"),
        (
            '<openSearch:totalResults xmlns:openSearch="'
            'http://a9.com/-/spec/opensearch/1.1/">2</openSearch:totalResults>',
            "zero_page_count_with_results",
        ),
    ],
)
def test_fetch_effects_for_statute_rejects_contradictory_empty_feed(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    body: str,
    reason_code: str,
) -> None:
    payload = _feed(total_pages="0", body=body)
    dest_dir = tmp_path / "effects"
    dest_dir.mkdir()
    prior = _feed(total_pages="1")
    (dest_dir / "data.feed").write_bytes(prior)

    monkeypatch.setattr(effects, "_download_bytes", lambda _url: payload)

    with pytest.raises(UKEffectsFeedAcquisitionError) as caught:
        fetch_effects_for_statute("ukpga/2020/17", dest_dir)

    failure = caught.value.failure
    assert failure.rule_id == "uk_legacy_effects_feed_page_count_rejected"
    assert failure.reason_code == reason_code
    assert failure.source_preview == payload.decode()
    assert (dest_dir / "data.feed").read_bytes() == prior


def test_fetch_effects_for_statute_removes_only_superseded_numbered_pages(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    dest_dir = tmp_path / "effects"
    pages_dir = dest_dir / "pages"
    pages_dir.mkdir(parents=True)
    (pages_dir / "page-2.feed").write_bytes(b"old page 2")
    (pages_dir / "page-9.feed").write_bytes(b"old page 9")
    (pages_dir / "notes.feed").write_bytes(b"keep auxiliary artifact")

    monkeypatch.setattr(
        effects,
        "_download_bytes",
        lambda _url: _feed(total_pages="1"),
    )

    assert fetch_effects_for_statute("ukpga/2020/17", dest_dir) == 1

    assert not (pages_dir / "page-2.feed").exists()
    assert not (pages_dir / "page-9.feed").exists()
    assert (pages_dir / "notes.feed").read_bytes() == b"keep auxiliary artifact"


def test_load_effects_for_statute_orders_numbered_pages_numerically(
    tmp_path: Path,
) -> None:
    stat_dir = tmp_path / "ukpga/2020/17"
    pages_dir = stat_dir / "pages"
    pages_dir.mkdir(parents=True)
    (pages_dir / "page-10.feed").write_bytes(_effect_feed("page-10"))
    (pages_dir / "page-2.feed").write_bytes(_effect_feed("page-2"))
    (stat_dir / "data.feed").write_bytes(_effect_feed("page-1"))

    effects_loaded = load_effects_for_statute("ukpga/2020/17", tmp_path)

    assert [effect.effect_id for effect in effects_loaded] == [
        "page-1",
        "page-2",
        "page-10",
    ]


def test_parse_effects_from_bytes_rejects_well_formed_non_feed_root() -> None:
    parse_rejections: list[dict[str, object]] = []

    records = parse_effects_from_bytes(
        [b"<html><body>temporary error</body></html>"],
        parse_rejections_out=parse_rejections,
        feed_locators=["https://example.test/effects/data.feed"],
    )

    assert records == []
    assert parse_rejections == [
        {
            "rule_id": "uk_effect_feed_unexpected_root_rejected",
            "family": "source_pathology",
            "phase": "parse",
            "feed_index": 0,
            "root_name": "html",
            "source_preview": "<html><body>temporary error</body></html>",
            "feed_locator": "https://example.test/effects/data.feed",
            "reason": (
                "UK effect feed payload was well-formed XML but its root was not Atom feed."
            ),
            "blocking": True,
            "strict_disposition": "block",
            "quirks_disposition": "record",
        }
    ]


@pytest.mark.parametrize(
    ("payload", "reason_code"),
    [
        (b"<feed><entry>", "malformed_effects_feed"),
        (b"<html><body>temporary error</body></html>", "unexpected_effects_feed_root"),
    ],
)
def test_fetch_effects_for_statute_rejects_first_page_without_persisting(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    payload: bytes,
    reason_code: str,
) -> None:
    monkeypatch.setattr(effects, "_download_bytes", lambda _url: payload)
    dest_dir = tmp_path / "effects"

    with pytest.raises(UKEffectsFeedAcquisitionError) as caught:
        fetch_effects_for_statute("ukpga/2020/17", dest_dir)

    failure = caught.value.failure
    assert failure.statute_id == "ukpga/2020/17"
    assert failure.page == 1
    assert failure.reason_code == reason_code
    assert failure.rule_id == "uk_legacy_effects_feed_payload_rejected"
    assert failure.source_preview
    assert not (dest_dir / "data.feed").exists()


@pytest.mark.parametrize("page_count", ["not-a-number", "-1"])
def test_fetch_effects_for_statute_rejects_invalid_page_count_without_persisting(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    page_count: str,
) -> None:
    payload = _feed(total_pages=page_count)
    calls: list[str] = []

    def fake_download(url: str) -> bytes:
        calls.append(url)
        return payload

    monkeypatch.setattr(effects, "_download_bytes", fake_download)
    dest_dir = tmp_path / "effects"

    with pytest.raises(UKEffectsFeedAcquisitionError) as caught:
        fetch_effects_for_statute("ukpga/2020/17", dest_dir)

    failure = caught.value.failure
    assert failure.page == 1
    assert failure.reason_code == "invalid_effects_page_count"
    assert failure.rule_id == "uk_legacy_effects_feed_page_count_rejected"
    assert calls and len(calls) == 1
    assert not (dest_dir / "data.feed").exists()


def test_fetch_effects_for_statute_rejects_missing_page_count_without_persisting(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    payload = b'<feed xmlns:leg="' + _LEG_NS.encode() + b'"><entry/></feed>'
    monkeypatch.setattr(effects, "_download_bytes", lambda _url: payload)
    dest_dir = tmp_path / "effects"

    with pytest.raises(UKEffectsFeedAcquisitionError) as caught:
        fetch_effects_for_statute("ukpga/2020/17", dest_dir)

    failure = caught.value.failure
    assert failure.page == 1
    assert failure.reason_code == "missing_effects_page_count"
    assert failure.rule_id == "uk_legacy_effects_feed_page_count_rejected"
    assert failure.source_preview == payload.decode()
    assert not (dest_dir / "data.feed").exists()


def test_fetch_effects_for_statute_rejects_later_page_without_persisting_it(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    first_payload = _feed(total_pages="2")
    payloads = [first_payload, b"<html><body>temporary error</body></html>"]

    def fake_download(_url: str) -> bytes:
        return payloads.pop(0)

    monkeypatch.setattr(effects, "_download_bytes", fake_download)
    dest_dir = tmp_path / "effects"

    with pytest.raises(UKEffectsFeedAcquisitionError) as caught:
        fetch_effects_for_statute("ukpga/2020/17", dest_dir)

    failure = caught.value.failure
    assert failure.page == 2
    assert failure.reason_code == "unexpected_effects_feed_root"
    assert not (dest_dir / "data.feed").exists()
    assert not (dest_dir / "pages" / "page-2.feed").exists()


def test_fetch_effects_for_statute_preserves_prior_generation_on_later_failure(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    dest_dir = tmp_path / "effects"
    pages_dir = dest_dir / "pages"
    pages_dir.mkdir(parents=True)
    prior_page_one = _feed(total_pages="1", body="<entry id='prior' />")
    prior_page_two = _feed(total_pages="2", body="<entry id='prior-two' />")
    (dest_dir / "data.feed").write_bytes(prior_page_one)
    (pages_dir / "page-2.feed").write_bytes(prior_page_two)

    payloads = [
        _feed(total_pages="2", body="<entry id='new' />"),
        b"<html><body>temporary error</body></html>",
    ]

    def fake_download(_url: str) -> bytes:
        return payloads.pop(0)

    monkeypatch.setattr(effects, "_download_bytes", fake_download)

    with pytest.raises(UKEffectsFeedAcquisitionError):
        fetch_effects_for_statute("ukpga/2020/17", dest_dir)

    assert (dest_dir / "data.feed").read_bytes() == prior_page_one
    assert (pages_dir / "page-2.feed").read_bytes() == prior_page_two
