"""Pure-logic tests for the scanned historical statute-volume acquisition tool (#55) — NO network.

Covers the census-honesty core: the fetch SEAM injected with a FAKE (zero real network), the typed
per-artifact outcomes (acquired / already_present / empty_ok / not_found / fetch_error) summing to the
universe, empty ``.txt`` as a VALID ``empty_ok`` outcome, the STOP-and-surface page-count guard, the
self-describing locator scheme round-trip, magic validation, and retry-only-on-transient. The live
network path is exercised out-of-band (it is not a CI dependency).
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from farchive import Farchive
from lawvm.tools import fi_statute_historical_acquire as acq

_JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01" + b"\x00" * 64
_ALTO = b'<?xml version="1.0"?><alto xmlns="x"><Layout/></alto>'
_METS = b'<?xml version="1.0"?><mets xmlns="x"/>'
_TXT = "Asetus N:o 1.\nAnnettu Helsingissa.".encode("utf-8")

_HOST = "https://digi.example.test"
_BID = "999"
_BASE = f"/aikakausi/binding/{_BID}"


def _info_bytes(*, n_pages: int = 2, available: bool = True, base: str = _BASE) -> bytes:
    return json.dumps(
        {
            "isAvailable": available,
            "bindingInformation": {
                "baseUrl": base,
                "title": "Suomen asetuskokoelma Vuodelta 1917 (test)",
                "downloadable": True,
                "restrictedMaterial": True,
                "pages": [{"number": i + 1, "imageUri": f"{base}/image/{i + 1}"} for i in range(n_pages)],
            },
        }
    ).encode("utf-8")


class _FakeFetch:
    """A URL-keyed fake transport. Records calls; returns ``(status, bytes, content_type)``."""

    def __init__(self, table: dict[str, tuple[int | None, bytes, str | None]]) -> None:
        self.table = table
        self.calls: list[str] = []

    def __call__(self, url: str) -> tuple[int | None, bytes, str | None]:
        self.calls.append(url)
        return self.table.get(url, (404, b"", None))


def _happy_table() -> dict[str, tuple[int | None, bytes, str | None]]:
    # page 1: full; page 2: image ok, ALTO 404, txt empty (blank page) -> empty_ok
    return {
        f"{_HOST}/rest/binding?id={_BID}": (200, _info_bytes(n_pages=2), "application/json"),
        f"{_HOST}{_BASE}/mets.xml?removeTechDetails=true&workingUrls=true": (200, _METS, "application/xml"),
        f"{_HOST}{_BASE}/image/1": (200, _JPEG, "image/jpeg"),
        f"{_HOST}{_BASE}/page-1.xml": (200, _ALTO, "application/xml"),
        f"{_HOST}{_BASE}/page-1.txt": (200, _TXT, "text/plain"),
        f"{_HOST}{_BASE}/image/2": (200, _JPEG, "image/jpeg"),
        f"{_HOST}{_BASE}/page-2.xml": (404, b"", None),
        f"{_HOST}{_BASE}/page-2.txt": (200, b"", "text/plain"),  # empty body on a blank page
    }


def _fetched_at() -> datetime:
    return datetime(2026, 7, 15, 12, 0, 0, tzinfo=timezone.utc)


def test_happy_path_typed_outcomes_and_locator_roundtrip(tmp_path) -> None:
    dest = tmp_path / "hist.farchive"
    fake = _FakeFetch(_happy_table())
    m = acq.run_acquisition(
        farchive_path=str(dest), bindings={_BID: 2}, fetched_at=_fetched_at(),
        host=_HOST, fetch=fake, delay=0.0,
    )
    br = m.bindings[0]
    c = br.counts()
    # info + mets + (image,alto,txt) x2 = 8 artifacts, every one typed, none dropped.
    assert sum(c.values()) == len(br.items) == 8
    assert c[acq.OUTCOME_ACQUIRED] == 6           # info, mets, img1, alto1, txt1, img2
    assert c[acq.OUTCOME_EMPTY_OK] == 1           # txt2 (blank page, 0 bytes)
    assert c[acq.OUTCOME_NOT_FOUND] == 1          # alto2 404
    assert c[acq.OUTCOME_ALREADY_PRESENT] == 0
    assert c[acq.OUTCOME_ERROR] == 0
    assert br.title.startswith("Suomen asetuskokoelma")
    assert br.downloadable is True and br.restricted_material is True and br.is_available is True

    # Locator scheme round-trips: each stored artifact is readable back byte-for-byte.
    fa = Farchive(str(dest))
    try:
        assert fa.get(acq.info_locator(_BID)) == _info_bytes(n_pages=2)
        assert fa.get(acq.mets_locator(_BID)) == _METS
        assert fa.get(acq.page_locator(_BID, 1, acq.KIND_IMAGE)) == _JPEG
        assert fa.get(acq.page_locator(_BID, 1, acq.KIND_ALTO)) == _ALTO
        assert fa.get(acq.page_locator(_BID, 1, acq.KIND_TEXT)) == _TXT
        assert fa.get(acq.page_locator(_BID, 2, acq.KIND_IMAGE)) == _JPEG
        assert fa.get(acq.page_locator(_BID, 2, acq.KIND_TEXT)) == b""  # empty stored verbatim
        assert not fa.has(acq.page_locator(_BID, 2, acq.KIND_ALTO))     # 404 -> never stored
    finally:
        fa.close()


def test_idempotent_rerun_yields_already_present(tmp_path) -> None:
    dest = tmp_path / "hist.farchive"
    first = _FakeFetch(_happy_table())
    acq.run_acquisition(
        farchive_path=str(dest), bindings={_BID: 2}, fetched_at=_fetched_at(),
        host=_HOST, fetch=first, delay=0.0,
    )
    # Second run: a fake that would 404 EVERY page fetch — if the tool re-fetched, outcomes would flip.
    # Only the binding-info + the still-missing 404'd alto2 should hit the network.
    second_table: dict[str, tuple[int | None, bytes, str | None]] = {
        f"{_HOST}/rest/binding?id={_BID}": (200, _info_bytes(n_pages=2), "application/json")
    }
    second = _FakeFetch(second_table)
    m2 = acq.run_acquisition(
        farchive_path=str(dest), bindings={_BID: 2}, fetched_at=_fetched_at(),
        host=_HOST, fetch=second, delay=0.0,
    )
    c = m2.bindings[0].counts()
    # 7 already-present (info, mets, img1, alto1, txt1, img2, txt2 — the empty txt idempotency-checks
    # BEFORE emptiness, so it re-reports already_present not empty_ok) + 1 still-missing alto2 (404).
    assert c[acq.OUTCOME_ALREADY_PRESENT] == 7
    assert c[acq.OUTCOME_EMPTY_OK] == 0
    assert c[acq.OUTCOME_NOT_FOUND] == 1          # alto2 still missing -> re-attempted, still 404
    assert c[acq.OUTCOME_ACQUIRED] == 0           # nothing NEW acquired
    assert sum(c.values()) == 8
    # The only page URLs the second run touched are the binding-info and the missing alto2.
    assert f"{_HOST}{_BASE}/image/1" not in second.calls
    assert f"{_HOST}{_BASE}/page-2.xml" in second.calls


def test_page_count_mismatch_stops(tmp_path) -> None:
    dest = tmp_path / "hist.farchive"
    fake = _FakeFetch(_happy_table())  # info says 2 pages
    with pytest.raises(acq.AcquisitionStop) as ei:
        acq.run_acquisition(
            farchive_path=str(dest), bindings={_BID: 1138}, fetched_at=_fetched_at(),
            host=_HOST, fetch=fake, delay=0.0,
        )
    assert "disagrees with expected" in str(ei.value)


def test_not_available_stops(tmp_path) -> None:
    dest = tmp_path / "hist.farchive"
    table: dict[str, tuple[int | None, bytes, str | None]] = {
        f"{_HOST}/rest/binding?id={_BID}": (200, _info_bytes(available=False), "application/json")
    }
    fake = _FakeFetch(table)
    with pytest.raises(acq.AcquisitionStop) as ei:
        acq.run_acquisition(
            farchive_path=str(dest), bindings={_BID: 2}, fetched_at=_fetched_at(),
            host=_HOST, fetch=fake, delay=0.0,
        )
    assert "isAvailable is false" in str(ei.value)


def test_empty_pages_array_stops(tmp_path) -> None:
    dest = tmp_path / "hist.farchive"
    body = json.dumps({"isAvailable": True, "bindingInformation": {"baseUrl": _BASE, "pages": []}}).encode()
    fake = _FakeFetch({f"{_HOST}/rest/binding?id={_BID}": (200, body, "application/json")})
    with pytest.raises(acq.AcquisitionStop) as ei:
        acq.run_acquisition(
            farchive_path=str(dest), bindings={_BID: None}, fetched_at=_fetched_at(),
            host=_HOST, fetch=fake, delay=0.0,
        )
    assert "'pages' array is empty" in str(ei.value)


def test_limit_pages_smoke_caps_page_count(tmp_path) -> None:
    dest = tmp_path / "hist.farchive"
    table = _happy_table()
    fake = _FakeFetch(table)
    m = acq.run_acquisition(
        farchive_path=str(dest), bindings={_BID: 2}, fetched_at=_fetched_at(),
        host=_HOST, fetch=fake, delay=0.0, limit_pages=1,
    )
    br = m.bindings[0]
    # info + mets + (image,alto,txt) x1 = 5 artifacts; page 2 never touched.
    assert len(br.items) == 5
    assert f"{_HOST}{_BASE}/image/2" not in fake.calls
    assert br.page_count == 2  # authoritative count preserved even though only 1 page fetched


def test_magic_validation_rejects_wrong_body_as_fetch_error(tmp_path) -> None:
    dest = tmp_path / "hist.farchive"
    table = _happy_table()
    table[f"{_HOST}{_BASE}/image/1"] = (200, b"<html>error</html>", "text/html")  # not a JPEG
    fake = _FakeFetch(table)
    m = acq.run_acquisition(
        farchive_path=str(dest), bindings={_BID: 2}, fetched_at=_fetched_at(),
        host=_HOST, fetch=fake, delay=0.0, limit_pages=1,
    )
    imgs = [it for it in m.bindings[0].items if it.kind == acq.KIND_IMAGE]
    assert len(imgs) == 1 and imgs[0].outcome == acq.OUTCOME_ERROR and imgs[0].detail == "not_a_jpeg"
    fa = Farchive(str(dest))
    try:
        assert not fa.has(acq.page_locator(_BID, 1, acq.KIND_IMAGE))  # bad body never stored
    finally:
        fa.close()


def test_retry_only_on_transient_not_on_404() -> None:
    calls = {"n": 0}

    def fake_404(url):
        calls["n"] += 1
        return 404, b"", None

    import time as _t
    orig_sleep = _t.sleep
    _t.sleep = lambda *_a, **_k: None  # ty: ignore[invalid-assignment]  # test-only monkeypatch
    try:
        status, data, _c = acq._fetch_with_retry("u", fetch=fake_404, delay=0.0, timer=[0.0], max_retries=3)
        assert status == 404 and calls["n"] == 1  # 404 terminal, no retry

        calls["n"] = 0

        def fake_503(url):
            calls["n"] += 1
            return 503, b"", None

        status, data, _c = acq._fetch_with_retry("u", fetch=fake_503, delay=0.0, timer=[0.0], max_retries=3)
        assert status == 503 and calls["n"] == 1 + 3  # initial + 3 retries on transient 5xx
    finally:
        _t.sleep = orig_sleep


def test_manifest_carries_no_body_text(tmp_path) -> None:
    dest = tmp_path / "hist.farchive"
    fake = _FakeFetch(_happy_table())
    m = acq.run_acquisition(
        farchive_path=str(dest), bindings={_BID: 2}, fetched_at=_fetched_at(),
        host=_HOST, fetch=fake, delay=0.0,
    )
    d = m.to_dict()
    assert d["counts"] == m.counts()
    assert sum(d["counts"].values()) == 8
    assert d["fetched_at"] == "2026-07-15T12:00:00+00:00"  # caller-supplied, not now()
    blob = json.dumps(d)
    # loci + counts + hashes only — no OCR text / image bytes leaked into the manifest.
    assert _TXT.decode("utf-8") not in blob
    for item in d["bindings"][0]["items"]:
        assert set(item) <= {
            "binding_id", "kind", "page", "locator", "outcome", "http_status",
            "sha256", "n_bytes", "detail",
        }
        assert not any(k in item for k in ("payload", "body", "text", "image"))


def test_magic_helpers() -> None:
    assert acq._looks_like_jpeg(b"\xff\xd8\xff\xe0rest")
    assert not acq._looks_like_jpeg(b"<html>")
    assert acq._looks_like_xml(b'<?xml version="1.0"?><alto/>')
    assert acq._looks_like_xml(b"<alto>no decl</alto>")
    assert not acq._looks_like_xml(b"not xml")
    assert acq._looks_like_json(b'  {"a":1}')
    assert not acq._looks_like_json(b"nope")
    # text: empty is valid, no magic
    assert acq._validate_body(acq.KIND_TEXT, b"") is None
    assert acq._validate_body(acq.KIND_IMAGE, b"\xff\xd8x") is None
    assert acq._validate_body(acq.KIND_IMAGE, b"x") == "not_a_jpeg"
