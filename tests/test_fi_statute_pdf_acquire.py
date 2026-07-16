"""Pure-logic tests for the statute-PDF acquisition tool (#51) — NO network, NO farchive required.

Covers the denominator-defining, anti-benchmaxxing core: seed-frozen reproducible sampling over the
FULL universe (no yield bias), the locator == fetch-URL identity (so acquired PDFs land under the exact
census locator), the ``%PDF`` magic guard, retry-only-on-transient policy, and the manifest counting /
per-decade breakdown. The live network path is exercised out-of-band (it is not a CI dependency).
"""
from __future__ import annotations

from lawvm.finland import statute_seqA_slice as slice_mod
from lawvm.tools import fi_statute_pdf_acquire as acq


def _universe() -> tuple[tuple[int, int], ...]:
    # A synthetic multi-era universe (no farchive needed): decades 1930..2020.
    return tuple(sorted((y, n) for y in range(1930, 2027, 3) for n in (1, 17, 250)))


def test_draw_sample_is_seed_frozen_and_reproducible() -> None:
    u = _universe()
    a = acq.draw_sample(u, seed=acq.DEFAULT_SEED, n_candidates=20)
    b = acq.draw_sample(u, seed=acq.DEFAULT_SEED, n_candidates=20)
    assert a == b  # a pure function of (universe, seed, n)
    assert len(a) == 20
    assert list(a) == sorted(a)  # returned sorted (stable manifest)
    assert set(a).issubset(set(u))
    # A different seed draws a different sample (not a degenerate constant).
    assert acq.draw_sample(u, seed=acq.DEFAULT_SEED + 1, n_candidates=20) != a


def test_draw_sample_spans_the_full_universe_no_recency_bias() -> None:
    u = _universe()
    # A large sample over the full universe must include OLD-era statutes, not just recent ones —
    # the sample must not be biased toward PDF-having (recent) years.
    s = acq.draw_sample(u, seed=acq.DEFAULT_SEED, n_candidates=len(u) // 2)
    years = {y for (y, _n) in s}
    assert min(years) < 1970  # reaches the pre-opendata era
    assert max(years) >= 2020


def test_draw_sample_caps_at_universe_size() -> None:
    u = _universe()
    s = acq.draw_sample(u, seed=1, n_candidates=10 * len(u))
    assert set(s) == set(u)  # asking for more than exists yields the whole universe, once


def test_fetch_url_is_exactly_the_census_pdf_locator() -> None:
    # The acquired PDF must be stored under the EXACT locator the census enumerates, and that IS the
    # opendata fetch URL — so acquisition grows the census with zero pairing change.
    for year, number in ((2018, 1121), (2011, 1481), (2026, 74)):
        loc = slice_mod.pdf_locator(year, number)
        assert loc.startswith(acq.slice_mod._PDF_PREFIX)
        assert loc.endswith(f"/{year}/{number}/{slice_mod.SLICE_LANG}@/main.pdf")


def test_looks_like_pdf_guards_against_error_blobs() -> None:
    assert acq._looks_like_pdf(b"%PDF-1.6\n...")
    assert acq._looks_like_pdf(b"\xef\xbb\xbf%PDF-1.4")  # BOM lead-in tolerated
    assert not acq._looks_like_pdf(b"<html>No entry found in given path</html>")
    assert not acq._looks_like_pdf(b"No entry found in given path")


def test_retry_only_on_transient_not_on_404(monkeypatch) -> None:
    # 404 is a TERMINAL availability answer — never retried; 5xx/transient is retried then surfaced.
    calls = {"n": 0}

    def fake_get(url, *, delay, last_time, timeout):
        calls["n"] += 1
        return None, 404

    monkeypatch.setattr(acq, "_http_get", fake_get)
    monkeypatch.setattr(acq.time, "sleep", lambda *_a, **_k: None)
    data, status = acq._http_get_with_retry(
        "u", delay=0.0, last_time=[0.0], timeout=1.0, max_retries=3
    )
    assert (data, status) == (None, 404)
    assert calls["n"] == 1  # no retry on 404

    calls["n"] = 0

    def fake_500(url, *, delay, last_time, timeout):
        calls["n"] += 1
        return None, 503

    monkeypatch.setattr(acq, "_http_get", fake_500)
    data, status = acq._http_get_with_retry(
        "u", delay=0.0, last_time=[0.0], timeout=1.0, max_retries=3
    )
    assert (data, status) == (None, 503)
    assert calls["n"] == 1 + 3  # initial + 3 retries on transient 5xx


def test_manifest_counts_and_decade_breakdown_are_total() -> None:
    m = acq.AcquisitionManifest(
        seed=1, n_candidates=3, universe_size=100,
        finlex_farchive="f", acquired_farchive="a", opendata_base="b",
        sample=((1995, 1), (2015, 2), (2021, 3)),
    )
    m.items = [
        acq.ItemOutcome(1995, 1, "1/1995", "p", "x", acq.OUTCOME_UNAVAILABLE, http_status=404),
        acq.ItemOutcome(2015, 2, "2/2015", "p", "x", acq.OUTCOME_ACQUIRED, http_status=200,
                        pdf_sha256="d", pdf_bytes=10, xml_sha256="e"),
        acq.ItemOutcome(2021, 3, "3/2021", "p", "x", acq.OUTCOME_ERROR, http_status=500,
                        detail="http_500"),
    ]
    assert m.counts() == {
        acq.OUTCOME_ACQUIRED: 1, acq.OUTCOME_UNAVAILABLE: 1, acq.OUTCOME_ERROR: 1
    }
    assert sum(m.counts().values()) == len(m.items)  # TOTAL — every item typed, none dropped
    by = m.availability_by_decade()
    assert by["1990s"][acq.OUTCOME_UNAVAILABLE] == 1
    assert by["2010s"][acq.OUTCOME_ACQUIRED] == 1
    assert by["2020s"][acq.OUTCOME_ERROR] == 1
    # The manifest carries loci + counts + hashes only — never a payload/body text field.
    item0 = m.items[1].to_dict()
    assert set(item0) <= {
        "year", "number", "statute_id", "pdf_locator", "xml_locator", "outcome",
        "http_status", "already_present", "pdf_sha256", "pdf_bytes", "xml_sha256", "detail",
    }
    assert not any(k in item0 for k in ("payload", "body", "text", "reading_text"))
