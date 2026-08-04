"""Production-path tests for the legacy on-disk UK effects pager."""

from __future__ import annotations

from pathlib import Path

import pytest

from lawvm.uk_legislation import effects
from lawvm.uk_legislation.effects import (
    UKEffectsFeedAcquisitionError,
    fetch_effects_for_statute,
)


_LEG_NS = "http://www.legislation.gov.uk/namespaces/legislation"


def _feed(*, total_pages: str, body: str = "") -> bytes:
    return (
        f'<feed xmlns:leg="{_LEG_NS}">'
        f"<leg:totalPages>{total_pages}</leg:totalPages>{body}</feed>"
    ).encode()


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
    assert (dest_dir / "data.feed").read_bytes() == first_payload
    assert not (dest_dir / "pages" / "page-2.feed").exists()
