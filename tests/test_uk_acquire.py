"""Tests for lawvm uk-acquire command and the uk_acquire shared library."""

import argparse
import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from lawvm.corpus_store import resolve_farchive_path
from lawvm.uk_legislation.uk_acquire import (
    UKAcquireReport,
    UKAcquirePlan,
    _parse_statute_id,
    _fetch_multiple_choice_candidate_sources,
    _store_if_new,
    assess_uk_dated_version,
    build_acquire_plan,
    acquire_statute,
    normalize_pit_date,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


_UK_ARCHIVE = resolve_farchive_path("uk_legislation.farchive", explicit_env="LAWVM_UK_LEGISLATION_FARCHIVE_DB")[0]


class _FakeArchive:
    """Minimal archive stub for tests — no network, no disk."""

    def __init__(
        self,
        existing: set[str] | None = None,
        history_map: dict[str, list[Any]] | None = None,
    ) -> None:
        self._existing: set[str] = set(existing or [])
        self._data: dict[str, bytes] = {
            locator: b"<Legislation>" + (b"x" * 100) + b"</Legislation>"
            for locator in self._existing
        }
        self._history: dict[str, list[Any]] = dict(history_map or {})
        self.store_calls: list[tuple[str, str]] = []
        self.observe_calls: list[tuple[str, str]] = []

    def has(self, locator: str) -> bool:
        return locator in self._existing

    def get(self, locator: str) -> bytes | None:
        return self._data.get(locator)

    def history(self, locator: str) -> list[Any]:
        return self._history.get(locator, [])

    def store(self, locator: str, data: bytes, storage_class: str = "xml") -> None:
        self.store_calls.append((locator, storage_class))
        self._existing.add(locator)
        self._data[locator] = data

    def observe(self, locator: str, digest: str) -> None:
        self.observe_calls.append((locator, digest))

    def close(self) -> None:
        pass


# ---------------------------------------------------------------------------
# _parse_statute_id
# ---------------------------------------------------------------------------


def test_parse_statute_id_valid() -> None:
    assert _parse_statute_id("ukpga/2020/17") == ("ukpga", "2020", "17")
    assert _parse_statute_id("asp/2010/5") == ("asp", "2010", "5")


def test_parse_statute_id_leading_slash() -> None:
    assert _parse_statute_id("/ukpga/2020/17") == ("ukpga", "2020", "17")


def test_parse_statute_id_invalid_raises() -> None:
    with pytest.raises(ValueError, match="invalid UK statute id"):
        _parse_statute_id("ukpga/2020")
    with pytest.raises(ValueError, match="invalid UK statute id"):
        _parse_statute_id("bad")


# ---------------------------------------------------------------------------
# UKAcquirePlan
# ---------------------------------------------------------------------------


def test_acquire_plan_would_fetch_all_when_nothing_cached() -> None:
    plan = UKAcquirePlan(
        statute_id="ukpga/2020/17",
        enacted_url="https://www.legislation.gov.uk/ukpga/2020/17/enacted/data.xml",
        enacted_already_cached=False,
        current_url="https://www.legislation.gov.uk/ukpga/2020/17/data.xml",
        current_stale=True,
        effects_base_url="https://www.legislation.gov.uk/changes/affected/ukpga/2020/17/data.feed?results-count=50&sort=modified",
        effects_stale=True,
    )
    urls = plan.would_fetch()
    assert len(urls) == 3
    assert plan.enacted_url in urls
    assert plan.current_url in urls
    assert plan.effects_base_url in urls


def test_acquire_plan_would_fetch_nothing_when_all_cached() -> None:
    plan = UKAcquirePlan(
        statute_id="ukpga/2020/17",
        enacted_url="https://www.legislation.gov.uk/ukpga/2020/17/enacted/data.xml",
        enacted_already_cached=True,
        current_url="https://www.legislation.gov.uk/ukpga/2020/17/data.xml",
        current_stale=False,
        effects_base_url="https://www.legislation.gov.uk/changes/affected/ukpga/2020/17/data.feed?results-count=50&sort=modified",
        effects_stale=False,
    )
    assert plan.would_fetch() == []


def test_acquire_plan_to_dict_has_all_keys() -> None:
    plan = UKAcquirePlan(
        statute_id="ukpga/2020/17",
        enacted_url="https://www.legislation.gov.uk/ukpga/2020/17/enacted/data.xml",
        enacted_already_cached=False,
        current_url="https://www.legislation.gov.uk/ukpga/2020/17/data.xml",
        current_stale=True,
        effects_base_url="https://www.legislation.gov.uk/changes/affected/ukpga/2020/17/data.feed?results-count=50&sort=modified",
        effects_stale=True,
    )
    d = plan.to_dict()
    assert d["statute_id"] == "ukpga/2020/17"
    assert d["enacted_already_cached"] is False
    assert d["current_stale"] is True
    assert d["effects_stale"] is True


def test_acquire_plan_rejects_untyped_scalars() -> None:
    plan = UKAcquirePlan(
        statute_id="ukpga/2020/17",
        enacted_url="https://example.test/enacted.xml",
        enacted_already_cached=False,
        current_url="https://example.test/current.xml",
        current_stale=True,
        effects_base_url="https://example.test/effects.feed",
        effects_stale=True,
    )
    with pytest.raises(TypeError, match="enacted_already_cached must be bool"):
        replace(plan, enacted_already_cached=1)
    with pytest.raises(ValueError, match="current_url must be non-empty"):
        replace(plan, current_url="")


# ---------------------------------------------------------------------------
# build_acquire_plan (no network)
# ---------------------------------------------------------------------------


def test_build_acquire_plan_empty_archive() -> None:
    archive = _FakeArchive()
    plan = build_acquire_plan("ukpga/2020/17", archive)
    assert plan.statute_id == "ukpga/2020/17"
    assert plan.enacted_already_cached is False
    assert plan.current_stale is True
    assert plan.effects_stale is True
    assert "ukpga/2020/17/enacted/data.xml" in plan.enacted_url
    assert "ukpga/2020/17/data.xml" in plan.current_url
    assert "changes/affected/ukpga/2020/17" in plan.effects_base_url


def test_build_acquire_plan_enacted_cached() -> None:
    enacted_url = "https://www.legislation.gov.uk/ukpga/2020/17/enacted/data.xml"
    archive = _FakeArchive(existing={enacted_url})
    plan = build_acquire_plan("ukpga/2020/17", archive)
    assert plan.enacted_already_cached is True
    assert plan.current_stale is True  # still stale — no history


def test_build_acquire_plan_wrong_statute_id_raises() -> None:
    archive = _FakeArchive()
    with pytest.raises(ValueError, match="invalid UK statute id"):
        build_acquire_plan("not/valid", archive)


def test_store_if_new_observes_same_digest_without_duplicate_store() -> None:
    import hashlib

    locator = "https://www.legislation.gov.uk/uksi/2015/879/data.xml"
    data = b"<Legislation>same mutable payload</Legislation>"
    digest = hashlib.sha256(data).hexdigest()

    class _Span:
        def __init__(self) -> None:
            self.digest = digest

    archive = _FakeArchive(
        existing={locator},
        history_map={locator: [_Span()]},
    )

    stored = _store_if_new(archive, locator, data, "xml")

    assert stored is False
    assert archive.store_calls == []
    assert archive.observe_calls == [(locator, digest)]


# ---------------------------------------------------------------------------
# acquire_statute dry_run via CLI (no network)
# ---------------------------------------------------------------------------


@pytest.fixture()
def tmp_farchive(tmp_path: Path):
    """Open a real Farchive at a temp path (if farchive available), else skip."""
    pytest.importorskip("farchive")
    from farchive import Farchive

    db = tmp_path / "uk.farchive"
    return Farchive(db)


def _make_args(**kwargs: Any) -> argparse.Namespace:
    defaults = {
        "statute_id": "ukpga/2020/17",
        "db": None,
        "dry_run": True,
        "enacted_only": False,
        "affecting": False,
        "force_refresh": False,
        "pit_date": None,
        "delay": 0.5,
        "verbose": False,
        "json": False,
    }
    defaults.update(kwargs)
    return argparse.Namespace(**defaults)


# ---------------------------------------------------------------------------
# CLI --dry-run (no network, no archive required)
# ---------------------------------------------------------------------------


def test_cli_dry_run_no_archive_prints_plan(tmp_path: Path, capsys) -> None:
    from lawvm.tools.uk_acquire import main as uk_acquire_main

    args = _make_args(statute_id="ukpga/2020/17", db=str(tmp_path / "absent.farchive"))
    uk_acquire_main(args)

    captured = capsys.readouterr()
    assert "DRY-RUN" in captured.out
    assert "ukpga/2020/17" in captured.out
    assert "WOULD FETCH" in captured.out


def test_cli_dry_run_no_archive_json_mode(tmp_path: Path, capsys) -> None:
    from lawvm.tools.uk_acquire import main as uk_acquire_main

    args = _make_args(
        statute_id="ukpga/2020/17",
        db=str(tmp_path / "absent.farchive"),
        json=True,
    )
    uk_acquire_main(args)

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert payload["report_kind"] == "uk_acquire_plan_report"
    assert payload["schema"] == "lawvm.uk_acquire_plan_report.v1"
    assert payload["truth_claim"] == "uk_acquisition_plan_source_cache_evidence_only"
    assert payload["replay_claims"] is False
    assert payload["canonical_effect_claims"] is False
    assert payload["candidate_effect_claims"] is False
    assert payload["dry_run_claims"] is False
    assert payload["agreement_claims"] is False
    assert payload["statute_id"] == "ukpga/2020/17"
    assert payload["enacted_already_cached"] is False
    assert payload["current_stale"] is True
    assert payload["effects_stale"] is True
    assert payload["summary"]["dry_run"] is True
    assert payload["summary"]["would_fetch_count"] == 3
    assert payload["rows"] == []
    assert payload["forbidden_shortcuts"] == [
        "cache_presence_as_source_semantics",
        "acquisition_plan_as_replay_authorization",
        "would_fetch_as_source_completeness_proof",
    ]


def test_cli_dry_run_enacted_only_shows_only_enacted(tmp_path: Path, capsys) -> None:
    """enacted_only flag still uses dry-run path — no network expected."""
    from lawvm.tools.uk_acquire import main as uk_acquire_main

    args = _make_args(
        statute_id="ukpga/2020/17",
        db=str(tmp_path / "absent.farchive"),
        enacted_only=True,
        json=True,
    )
    uk_acquire_main(args)

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    # Plan still shows all resource states; caller decides what to do.
    assert payload["report_kind"] == "uk_acquire_plan_report"
    assert "enacted_url" in payload
    assert "enacted/data.xml" in payload["enacted_url"]


def test_uk_acquire_report_jsonable_wraps_live_report() -> None:
    from lawvm.tools.uk_acquire import uk_acquire_report_jsonable

    report = UKAcquireReport(
        statute_id="ukpga/2020/17",
        enacted_fetched=True,
        current_already_cached=True,
        effects_pages_fetched=2,
        affecting_fetched=1,
        affecting_cached=3,
        affecting_errors=1,
        affecting_events=[
            {
                "rule_id": "uk_prefetch_http_error",
                "owner_phase": "acquisition",
                "blocking": True,
            }
        ],
    )

    payload = uk_acquire_report_jsonable(
        report=report,
        db_path=Path("/tmp/uk.farchive"),
        enacted_only=False,
        affecting=True,
        force_refresh=False,
    )

    assert payload["report_kind"] == "uk_acquire_report"
    assert payload["schema"] == "lawvm.uk_acquire_report.v1"
    assert payload["truth_claim"] == (
        "uk_acquisition_materialization_report_not_replay_authority"
    )
    assert payload["replay_claims"] is False
    assert payload["canonical_effect_claims"] is False
    assert payload["candidate_effect_claims"] is False
    assert payload["dry_run_claims"] is False
    assert payload["agreement_claims"] is False
    assert payload["statute_id"] == "ukpga/2020/17"
    assert payload["archive_path"] == "/tmp/uk.farchive"
    assert payload["affecting_events"] == report.affecting_events
    assert payload["rows"] == report.affecting_events
    assert payload["summary"]["has_errors"] is True
    assert payload["summary"]["error_count"] == 1
    assert payload["summary"]["affecting_event_count"] == 1
    assert payload["filtered_summary"] == payload["summary"]
    assert payload["forbidden_shortcuts"] == [
        "fetched_source_as_parsed_source_semantics",
        "cached_source_as_current_legal_truth",
        "acquisition_success_as_replay_authorization",
    ]


def test_acquire_report_rejects_untyped_event_and_count_lanes() -> None:
    report = UKAcquireReport(statute_id="ukpga/2020/17")
    with pytest.raises(TypeError, match="affecting_events must be a list"):
        replace(report, affecting_events=())
    with pytest.raises(ValueError, match="effects_pages_fetched must be non-negative"):
        replace(report, effects_pages_fetched=-1)


# ---------------------------------------------------------------------------
# acquire_statute unit tests (network patched out)
# ---------------------------------------------------------------------------


def _fake_http_get_success(url: str, delay: float = 0.5, last_time: list[float] | None = None) -> tuple[bytes, int]:
    # Return minimal valid XML-like blob larger than 50 bytes.
    data = b"<Legislation>" + (b"x" * 100) + b"</Legislation>"
    return data, 200


def _fake_http_get_404(url: str, delay: float = 0.5, last_time: list[float] | None = None) -> tuple[None, int]:
    return None, 404


def test_acquire_statute_fetches_enacted_when_absent(monkeypatch) -> None:
    archive = _FakeArchive()
    monkeypatch.setattr(
        "lawvm.uk_legislation.uk_acquire._http_get",
        _fake_http_get_success,
    )

    report = acquire_statute("ukpga/2020/17", archive, enacted_only=True)

    assert report.enacted_fetched is True
    assert report.enacted_already_cached is False
    assert report.enacted_error is None
    assert len(archive.store_calls) == 1
    locator, sc = archive.store_calls[0]
    assert "enacted/data.xml" in locator
    assert sc == "xml"


def test_acquire_statute_skips_enacted_when_cached(monkeypatch) -> None:
    enacted_url = "https://www.legislation.gov.uk/ukpga/2020/17/enacted/data.xml"
    archive = _FakeArchive(existing={enacted_url})
    network_calls: list[str] = []

    def fail_network(url: str, **_kwargs: object) -> tuple[None, None]:
        network_calls.append(url)
        raise AssertionError(f"should not fetch {url}")

    monkeypatch.setattr("lawvm.uk_legislation.uk_acquire._http_get", fail_network)

    report = acquire_statute("ukpga/2020/17", archive, enacted_only=True)

    assert report.enacted_already_cached is True
    assert report.enacted_fetched is False
    assert network_calls == []


def test_acquire_statute_records_enacted_error(monkeypatch) -> None:
    archive = _FakeArchive()
    monkeypatch.setattr(
        "lawvm.uk_legislation.uk_acquire._http_get",
        _fake_http_get_404,
    )

    report = acquire_statute("ukpga/2020/17", archive, enacted_only=True)

    assert report.enacted_fetched is False
    assert report.enacted_error == "http_404"
    assert report.has_errors is True
    assert archive.store_calls == []


def test_acquire_statute_rejects_multiple_choices_as_source_ambiguity(monkeypatch) -> None:
    archive = _FakeArchive()

    def fake_get(
        url: str,
        delay: float = 0.5,
        last_time: list[float] | None = None,
    ) -> tuple[bytes, int]:
        return b"HTTP 300 Multiple Choices", 300

    monkeypatch.setattr("lawvm.uk_legislation.uk_acquire._http_get", fake_get)

    report = acquire_statute("ukpga/1955/18", archive, enacted_only=True)

    assert report.enacted_fetched is False
    assert report.enacted_error == "multiple_choices"
    assert report.has_errors is True
    assert archive.store_calls == []


def test_acquire_statute_rejects_html_as_non_xml_source(monkeypatch) -> None:
    archive = _FakeArchive()

    def fake_get(
        url: str,
        delay: float = 0.5,
        last_time: list[float] | None = None,
    ) -> tuple[bytes, int]:
        return b"<!DOCTYPE html><html><body>" + (b"not legislation XML " * 10) + b"</body></html>", 200

    monkeypatch.setattr("lawvm.uk_legislation.uk_acquire._http_get", fake_get)

    report = acquire_statute("ukpga/1955/18", archive, enacted_only=True)

    assert report.enacted_fetched is False
    assert report.enacted_error == "non_xml"
    assert archive.store_calls == []


def test_acquire_statute_rejects_malformed_xml_source(monkeypatch) -> None:
    archive = _FakeArchive()
    malformed = b"<Legislation>" + (b"truncated" * 20)

    def fake_get(
        url: str,
        delay: float = 0.5,
        last_time: list[float] | None = None,
    ) -> tuple[bytes, int]:
        del url, delay, last_time
        return malformed, 200

    monkeypatch.setattr("lawvm.uk_legislation.uk_acquire._http_get", fake_get)

    report = acquire_statute("ukpga/1955/18", archive, enacted_only=True)

    assert report.enacted_fetched is False
    assert report.enacted_error == "xml_parse_error"
    assert archive.store_calls == []


def test_acquire_statute_reacquires_malformed_cached_enacted_xml(monkeypatch) -> None:
    statute_id = "ukpga/2020/17"
    enacted_url = f"https://www.legislation.gov.uk/{statute_id}/enacted/data.xml"
    malformed = b"<Legislation>" + (b"truncated" * 20)
    valid = b"<Legislation>" + (b"recovered" * 20) + b"</Legislation>"
    archive = _FakeArchive(existing={enacted_url})
    archive._data[enacted_url] = malformed
    calls: list[str] = []

    def fake_get(
        url: str,
        delay: float = 0.5,
        last_time: list[float] | None = None,
    ) -> tuple[bytes, int]:
        del delay, last_time
        calls.append(url)
        return valid, 200

    monkeypatch.setattr("lawvm.uk_legislation.uk_acquire._http_get", fake_get)

    report = acquire_statute(statute_id, archive, enacted_only=True)

    assert report.enacted_fetched is True
    assert report.enacted_already_cached is False
    assert calls == [enacted_url]
    assert archive._data[enacted_url] == valid


def test_acquire_statute_fetches_multiple_choices_leaf_candidates(monkeypatch) -> None:
    archive = _FakeArchive()
    ambiguity_blob = b"""<div id="content">
    <h1>Multiple Choices</h1>
    <p>The link that you've followed could mean either of the following:</p>
    <a href="/ukpga/Eliz2/3-4/18/enacted">Army Act 1955 (repealed)</a>
    <a href="/ukpga/Eliz2/4-5/18/enacted">Aliens' Employment Act 1955</a>
    </div>"""
    leaf_xml = b"<Legislation>" + (b"leaf" * 40) + b"</Legislation>"

    def fake_get(
        url: str,
        delay: float = 0.5,
        last_time: list[float] | None = None,
    ) -> tuple[bytes, int]:
        if url == "https://www.legislation.gov.uk/ukpga/1955/18/enacted/data.xml":
            return ambiguity_blob, 300
        return leaf_xml, 200

    monkeypatch.setattr("lawvm.uk_legislation.uk_acquire._http_get", fake_get)

    report = acquire_statute("ukpga/1955/18", archive, enacted_only=True)

    assert report.enacted_error == "multiple_choices"
    assert report.multiple_choice_candidate_sources_fetched == 2
    assert archive.store_calls == [
        ("https://www.legislation.gov.uk/ukpga/Eliz2/3-4/18/enacted/data.xml", "xml"),
        ("https://www.legislation.gov.uk/ukpga/Eliz2/4-5/18/enacted/data.xml", "xml"),
    ]


def test_acquire_multiple_choices_candidate_fetch_recurses_past_self_link(
    monkeypatch,
) -> None:
    archive = _FakeArchive()
    current_url = "https://www.legislation.gov.uk/ukpga/Geo5Sess2/13/4/data.xml"
    self_enacted_url = (
        "https://www.legislation.gov.uk/ukpga/Geo5Sess2/13/4/enacted/data.xml"
    )
    leaf_urls = [
        "https://www.legislation.gov.uk/ukpga/Geo5/13/4/data.xml",
        "https://www.legislation.gov.uk/ukpga/Geo5/13/4/enacted/data.xml",
    ]
    ambiguity_blob = b"""<div id="content">
    <h1>Multiple Choices</h1>
    <p>The link that you've followed could mean either of the following:</p>
    <a href="/ukpga/Geo5Sess2/13/4">Trade Facilities and Loans Guarantee Act 1922</a>
    <a href="/ukpga/Geo5/13/4">Trade Facilities and Loans Guarantee Act 1922</a>
    </div>"""
    leaf_xml = b"<Legislation>" + (b"leaf" * 40) + b"</Legislation>"
    calls: list[str] = []

    def fake_get(
        url: str,
        delay: float = 0.5,
        last_time: list[float] | None = None,
    ) -> tuple[bytes, int]:
        calls.append(url)
        if url == self_enacted_url:
            return ambiguity_blob, 300
        if url in leaf_urls:
            return leaf_xml, 200
        raise AssertionError(f"unexpected fetch {url}")

    monkeypatch.setattr("lawvm.uk_legislation.uk_acquire._http_get", fake_get)

    fetched = _fetch_multiple_choice_candidate_sources(
        archive,
        ambiguity_blob,
        include_current=True,
        include_enacted=True,
        delay=0,
        timer=[0.0],
        source_url=current_url,
    )

    assert fetched == 2
    assert calls == [self_enacted_url, *leaf_urls]
    assert archive.store_calls == [(url, "xml") for url in leaf_urls]


def test_acquire_statute_full_fetches_all_three(monkeypatch) -> None:
    """enacted + current + effects all fetched when archive is empty."""
    archive = _FakeArchive()
    fetch_calls: list[str] = []

    def fake_get(url: str, delay: float = 0.5, last_time: list[float] | None = None) -> tuple[bytes, int]:
        fetch_calls.append(url)
        if "data.feed" in url:
            # Minimal Atom feed, no totalPages -> 1 page
            data = b"<feed><title>effects</title></feed>"
            return data, 200
        return b"<Legislation>" + (b"x" * 100) + b"</Legislation>", 200

    monkeypatch.setattr("lawvm.uk_legislation.uk_acquire._http_get", fake_get)

    report = acquire_statute("ukpga/2020/17", archive)

    assert report.enacted_fetched is True
    assert report.current_fetched is True
    assert report.effects_pages_fetched == 1
    assert report.has_errors is False
    # Three store calls: enacted, current, effects p1
    assert len(archive.store_calls) == 3


def test_acquire_statute_rejects_malformed_effects_feed_without_caching(monkeypatch) -> None:
    archive = _FakeArchive()

    def fake_get(
        url: str,
        delay: float = 0.5,
        last_time: list[float] | None = None,
    ) -> tuple[bytes, int]:
        del delay, last_time
        if "data.feed" in url:
            return b"<feed><entry>", 200
        return b"<Legislation>" + (b"x" * 100) + b"</Legislation>", 200

    monkeypatch.setattr("lawvm.uk_legislation.uk_acquire._http_get", fake_get)

    report = acquire_statute("ukpga/2020/17", archive)

    assert report.effects_pages_fetched == 0
    assert report.effects_already_cached is False
    assert report.effects_error == "malformed_effects_feed"
    assert not any("data.feed" in locator for locator, _storage_class in archive.store_calls)


def test_acquire_statute_rejects_html_effects_feed_without_caching(monkeypatch) -> None:
    archive = _FakeArchive()

    def fake_get(
        url: str,
        delay: float = 0.5,
        last_time: list[float] | None = None,
    ) -> tuple[bytes, int]:
        del delay, last_time
        if "data.feed" in url:
            return b"<html><body>temporary error</body></html>", 200
        return b"<Legislation>" + (b"x" * 100) + b"</Legislation>", 200

    monkeypatch.setattr("lawvm.uk_legislation.uk_acquire._http_get", fake_get)

    report = acquire_statute("ukpga/2020/17", archive)

    assert report.effects_error == "unexpected_effects_feed_root"
    assert not any("data.feed" in locator for locator, _storage_class in archive.store_calls)


def test_acquire_statute_rejects_unavailable_effects_page(monkeypatch) -> None:
    archive = _FakeArchive()

    def fake_get(
        url: str,
        delay: float = 0.5,
        last_time: list[float] | None = None,
    ) -> tuple[bytes | None, int | None]:
        del delay, last_time
        if "data.feed" in url:
            if "page=2" in url:
                return b"<html><body>temporary error</body></html>", 200
            return (
                b"<feed><totalPages xmlns=\"http://www.legislation.gov.uk/namespaces/legislation\">2</totalPages></feed>",
                200,
            )
        return b"<Legislation>" + (b"x" * 100) + b"</Legislation>", 200

    monkeypatch.setattr("lawvm.uk_legislation.uk_acquire._http_get", fake_get)

    report = acquire_statute("ukpga/2020/17", archive)

    assert report.effects_pages_fetched == 0
    assert report.effects_error == "unexpected_effects_feed_root"
    assert any("data.feed?results-count=50" in locator for locator, _ in archive.store_calls)
    assert not any("page=2" in locator for locator, _ in archive.store_calls)


@pytest.mark.parametrize("page_count", ["not-a-number", "-1"])
def test_acquire_statute_rejects_invalid_effects_page_count(
    monkeypatch,
    page_count: str,
) -> None:
    archive = _FakeArchive()

    def fake_get(
        url: str,
        delay: float = 0.5,
        last_time: list[float] | None = None,
    ) -> tuple[bytes, int]:
        del delay, last_time
        if "data.feed" in url:
            return (
                (
                    "<feed><totalPages xmlns=\"http://www.legislation.gov.uk/"
                    f'namespaces/legislation\">{page_count}</totalPages></feed>'
                ).encode(),
                200,
            )
        return b"<Legislation>" + (b"x" * 100) + b"</Legislation>", 200

    monkeypatch.setattr("lawvm.uk_legislation.uk_acquire._http_get", fake_get)

    report = acquire_statute("ukpga/2020/17", archive)

    assert report.effects_error == "invalid_effects_page_count"
    assert report.effects_pages_fetched == 0
    assert not any("data.feed" in locator for locator, _ in archive.store_calls)


def test_acquire_statute_no_errors_when_all_cached(monkeypatch) -> None:
    import datetime

    enacted_url = "https://www.legislation.gov.uk/ukpga/2020/17/enacted/data.xml"
    current_url = "https://www.legislation.gov.uk/ukpga/2020/17/data.xml"

    class _FreshSpan:
        def __init__(self) -> None:
            self.last_confirmed_at = datetime.datetime.now(tz=datetime.timezone.utc)
            self.digest = "abc"

    effects_p1 = "https://www.legislation.gov.uk/changes/affected/ukpga/2020/17/data.feed?results-count=50&sort=modified"
    archive = _FakeArchive(
        existing={enacted_url, current_url, effects_p1},
        history_map={
            current_url: [_FreshSpan()],
            effects_p1: [_FreshSpan()],
        },
    )

    def fail_network(url: str, **_kwargs: object) -> tuple[None, None]:
        raise AssertionError(f"should not fetch {url}")

    monkeypatch.setattr("lawvm.uk_legislation.uk_acquire._http_get", fail_network)

    report = acquire_statute("ukpga/2020/17", archive)

    assert report.enacted_already_cached is True
    assert report.current_already_cached is True
    assert report.effects_already_cached is True
    assert report.has_errors is False


# ---------------------------------------------------------------------------
# CLI live path (archive exists, network patched)
# ---------------------------------------------------------------------------


def test_cli_live_path_with_real_farchive(tmp_path: Path, monkeypatch, capsys) -> None:
    """Integration: CLI live path with a real Farchive and patched network."""
    farchive = pytest.importorskip("farchive")
    from farchive import Farchive
    from lawvm.tools.uk_acquire import main as uk_acquire_main

    db = tmp_path / "uk.farchive"
    # Initialize so it exists.
    archive = Farchive(db)
    archive.close()

    fetch_calls: list[str] = []

    def fake_get(url: str, delay: float = 0.5, last_time: list[float] | None = None) -> tuple[bytes, int]:
        fetch_calls.append(url)
        if "data.feed" in url:
            return b"<feed><title>effects</title></feed>", 200
        return b"<Legislation>" + (b"x" * 100) + b"</Legislation>", 200

    monkeypatch.setattr("lawvm.uk_legislation.uk_acquire._http_get", fake_get)

    args = _make_args(
        statute_id="ukpga/2020/17",
        db=str(db),
        dry_run=False,
        verbose=True,
    )
    uk_acquire_main(args)

    captured = capsys.readouterr()
    assert "enacted" in captured.out
    # Three URLs fetched: enacted, current, effects p1
    assert len(fetch_calls) == 3


# ---------------------------------------------------------------------------
# Test that shard auto-pickup works: test file matches test_uk_*.py pattern
# (this is a meta-assertion that the naming is correct)
# ---------------------------------------------------------------------------


def test_file_matches_uk_shard_pattern() -> None:
    """This file is named test_uk_acquire.py so it matches test_uk_*.py in the uk shard."""
    import fnmatch

    assert fnmatch.fnmatchcase("test_uk_acquire.py", "test_uk_*.py")


# ---------------------------------------------------------------------------
# Real farchive integration gate: skip if archive absent
# ---------------------------------------------------------------------------


def test_dry_run_with_real_archive_if_present(capsys) -> None:
    """If data/uk_legislation.farchive exists, build a real plan for a known statute."""
    archive_path = _UK_ARCHIVE
    if not archive_path.exists():
        pytest.skip("data/uk_legislation.farchive not present — skipping real-archive gate")

    from lawvm.tools.uk_acquire import main as uk_acquire_main

    args = _make_args(
        statute_id="ukpga/2020/17",
        db=str(archive_path),
        dry_run=True,
        json=True,
    )
    uk_acquire_main(args)

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert payload["statute_id"] == "ukpga/2020/17"
    assert "enacted_url" in payload
    assert "current_url" in payload
    assert "effects_base_url" in payload


# ---------------------------------------------------------------------------
# Dated rendition acquisition (--pit-date): fake publisher, temp farchive
# ---------------------------------------------------------------------------


_DATED_UK_LOCATOR = "https://www.legislation.gov.uk/ukpga/2023/55/2026-06-01/data.xml"
_UNDATED_UK_LOCATOR = "https://www.legislation.gov.uk/ukpga/2023/55/data.xml"


def _dated_uk_xml(
    *,
    start: str | None,
    end: str | None = None,
    valid: str | None = None,
    modified: str | None = None,
) -> bytes:
    """Return one publisher-shaped rendition with an explicit version window."""

    attributes = ""
    if start is not None:
        attributes += f' RestrictStartDate="{start}"'
    if end is not None:
        attributes += f' RestrictEndDate="{end}"'
    metadata_children = ""
    if modified is not None:
        metadata_children += f"<dc:modified>{modified}</dc:modified>"
    if valid is not None:
        metadata_children += f"<dcterms:valid>{valid}</dcterms:valid>"
    metadata = ""
    if metadata_children:
        metadata = (
            '<Metadata xmlns:dc="http://purl.org/dc/elements/1.1/"'
            ' xmlns:dcterms="http://purl.org/dc/terms/">'
            f"{metadata_children}</Metadata>"
        )
    return (
        '<?xml version="1.0"?>\n'
        '<Legislation xmlns="http://www.legislation.gov.uk/namespaces/legislation"'
        f"{attributes}>{metadata}"
        '<Body><P1 id="section-1"><Pnumber>1</Pnumber>'
        "<P1para>Dated source text.</P1para></P1></Body>"
        "</Legislation>"
    ).encode()


def test_acquire_statute_dated_rendition_stores_exact_replay_locator(
    tmp_path: Path, monkeypatch
) -> None:
    """The dated key uk-replay reads returns the stored dated response bytes."""

    pytest.importorskip("farchive")
    from farchive import Farchive

    from lawvm.uk_legislation.archive_urls import archive_url_for_statute

    dated_xml = _dated_uk_xml(
        start="2026-04-29",
        end="2026-06-18",
        valid="2026-04-29",
        modified="2026-11-17",
    )
    fetch_calls: list[str] = []

    def fake_get(
        url: str, delay: float = 0.5, last_time: list[float] | None = None
    ) -> tuple[bytes, int]:
        del delay, last_time
        fetch_calls.append(url)
        return dated_xml, 200

    monkeypatch.setattr("lawvm.uk_legislation.uk_acquire._http_get", fake_get)

    db = tmp_path / "uk.farchive"
    archive = Farchive(db)
    try:
        report = acquire_statute("ukpga/2023/55", archive, pit_date="2026-06-01")
    finally:
        archive.close()

    assert fetch_calls == [_DATED_UK_LOCATOR]
    assert report.dated_url == _DATED_UK_LOCATOR
    assert report.dated_fetched is True
    assert report.dated_already_cached is False
    assert report.dated_error is None
    assert report.enacted_fetched is False
    assert report.current_fetched is False
    assert report.effects_pages_fetched == 0
    assert report.has_errors is False
    assert report.dated_version is not None
    assert report.dated_version.declared_start_date == "2026-04-29"
    assert report.dated_version.declared_end_date == "2026-06-18"
    assert report.dated_version.valid_from == "2026-04-29"
    assert report.dated_version.publisher_modified == "2026-11-17"

    replay_locator = archive_url_for_statute(
        "ukpga/2023/55", pit_date="2026-06-01", enacted=False
    )
    assert replay_locator == _DATED_UK_LOCATOR

    reader = Farchive(db, readonly=True)
    try:
        assert reader.get(replay_locator) == dated_xml
        # Nothing was written under the undated locator.
        assert reader.get(_UNDATED_UK_LOCATOR) is None
        assert reader.has(_UNDATED_UK_LOCATOR) is False
    finally:
        reader.close()


def test_acquire_statute_dated_rendition_refuses_older_window_without_write(
    tmp_path: Path, monkeypatch
) -> None:
    """A rendition whose declared window ended before the request is refused."""

    pytest.importorskip("farchive")
    from farchive import Farchive

    older_xml = _dated_uk_xml(start="2026-03-03", end="2026-04-13")

    def fake_get(
        url: str, delay: float = 0.5, last_time: list[float] | None = None
    ) -> tuple[bytes, int]:
        del delay, last_time
        assert url == _DATED_UK_LOCATOR
        return older_xml, 200

    monkeypatch.setattr("lawvm.uk_legislation.uk_acquire._http_get", fake_get)

    db = tmp_path / "uk.farchive"
    archive = Farchive(db)
    try:
        report = acquire_statute("ukpga/2023/55", archive, pit_date="2026-06-01")
    finally:
        archive.close()

    assert report.dated_fetched is False
    assert report.dated_error == "dated_version_ends_at_or_before_requested_date"
    assert report.has_errors is True
    # The refused response is still reported as evidence of what was served.
    assert report.dated_version is not None
    assert report.dated_version.declared_start_date == "2026-03-03"
    assert report.dated_version.declared_end_date == "2026-04-13"

    reader = Farchive(db, readonly=True)
    try:
        assert reader.has(_DATED_UK_LOCATOR) is False
        assert reader.get(_DATED_UK_LOCATOR) is None
    finally:
        reader.close()


def test_acquire_statute_dated_refuses_open_ended_superseded_rendition(
    tmp_path: Path, monkeypatch
) -> None:
    """A superseded capture with no declared end must not take the dated key."""

    pytest.importorskip("farchive")
    from farchive import Farchive

    # Shape observed in the superseded 2026-04-14 capture of ukpga/2023/55:
    # RestrictStartDate and dcterms:valid both 2026-04-14, no RestrictEndDate.
    superseded_xml = _dated_uk_xml(start="2026-04-14", valid="2026-04-14")
    fetch_calls: list[str] = []

    def fake_get(
        url: str, delay: float = 0.5, last_time: list[float] | None = None
    ) -> tuple[bytes, int]:
        del delay, last_time
        fetch_calls.append(url)
        return superseded_xml, 200

    monkeypatch.setattr("lawvm.uk_legislation.uk_acquire._http_get", fake_get)

    db = tmp_path / "uk.farchive"
    archive = Farchive(db)
    try:
        report = acquire_statute("ukpga/2023/55", archive, pit_date="2026-06-01")
    finally:
        archive.close()

    assert fetch_calls == [_DATED_UK_LOCATOR]
    assert report.dated_fetched is False
    assert report.dated_error == "dated_version_end_date_missing"
    assert report.has_errors is True
    # The refused response is still reported as evidence of what was served.
    assert report.dated_version is not None
    assert report.dated_version.declared_start_date == "2026-04-14"
    assert report.dated_version.declared_end_date is None
    assert report.dated_version.valid_from == "2026-04-14"

    reader = Farchive(db, readonly=True)
    try:
        assert reader.has(_DATED_UK_LOCATOR) is False
        assert reader.get(_DATED_UK_LOCATOR) is None
        assert reader.get(_UNDATED_UK_LOCATOR) is None
    finally:
        reader.close()


def test_acquire_statute_dated_refused_refresh_keeps_admitted_rendition(
    tmp_path: Path, monkeypatch
) -> None:
    """A refused re-observation does not replace an admitted dated entry."""

    pytest.importorskip("farchive")
    from farchive import Farchive

    admitted_xml = _dated_uk_xml(
        start="2026-04-29",
        end="2026-06-18",
        valid="2026-04-29",
        modified="2026-11-17",
    )
    superseded_xml = _dated_uk_xml(start="2026-04-14", valid="2026-04-14")
    served = [admitted_xml]

    def fake_get(
        url: str, delay: float = 0.5, last_time: list[float] | None = None
    ) -> tuple[bytes, int]:
        del delay, last_time
        assert url == _DATED_UK_LOCATOR
        return served[-1], 200

    monkeypatch.setattr("lawvm.uk_legislation.uk_acquire._http_get", fake_get)

    db = tmp_path / "uk.farchive"
    archive = Farchive(db)
    try:
        first = acquire_statute("ukpga/2023/55", archive, pit_date="2026-06-01")
        served.append(superseded_xml)
        refreshed = acquire_statute(
            "ukpga/2023/55", archive, pit_date="2026-06-01", force_refresh=True
        )
    finally:
        archive.close()

    assert first.dated_fetched is True
    assert first.dated_error is None
    assert refreshed.dated_fetched is False
    assert refreshed.dated_already_cached is False
    assert refreshed.dated_error == "dated_version_end_date_missing"

    reader = Farchive(db, readonly=True)
    try:
        assert reader.get(_DATED_UK_LOCATOR) == admitted_xml
        assert len(reader.history(_DATED_UK_LOCATOR)) == 1
    finally:
        reader.close()


def test_cli_dated_refusal_exits_nonzero_without_dated_write(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    """Known-violating dated response reaches the CLI and fails without a write."""

    pytest.importorskip("farchive")
    from farchive import Farchive

    from lawvm.tools.uk_acquire import main as uk_acquire_main

    db = tmp_path / "uk.farchive"
    archive = Farchive(db)
    archive.close()

    def fake_get(
        url: str, delay: float = 0.5, last_time: list[float] | None = None
    ) -> tuple[bytes, int]:
        del delay, last_time
        return _dated_uk_xml(start="2026-06-18", end=None), 200

    monkeypatch.setattr("lawvm.uk_legislation.uk_acquire._http_get", fake_get)

    args = _make_args(
        statute_id="ukpga/2023/55",
        db=str(db),
        dry_run=False,
        pit_date="2026-06-01",
        json=True,
    )
    with pytest.raises(SystemExit) as exit_info:
        uk_acquire_main(args)

    assert exit_info.value.code == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["summary"]["has_errors"] is True
    assert payload["summary"]["error_count"] == 1
    assert payload["dated_error"] == "dated_version_starts_after_requested_date"

    reader = Farchive(db, readonly=True)
    try:
        assert reader.has(_DATED_UK_LOCATOR) is False
    finally:
        reader.close()


def test_acquire_statute_dated_rendition_never_substitutes_undated_xml(
    tmp_path: Path, monkeypatch
) -> None:
    """A missing dated locator does not fall back to the undated rendition."""

    pytest.importorskip("farchive")
    from farchive import Farchive

    fetch_calls: list[str] = []

    def fake_get(
        url: str, delay: float = 0.5, last_time: list[float] | None = None
    ) -> tuple[bytes | None, int | None]:
        del delay, last_time
        fetch_calls.append(url)
        if url == _DATED_UK_LOCATOR:
            return None, 404
        return _dated_uk_xml(start="2026-04-14"), 200

    monkeypatch.setattr("lawvm.uk_legislation.uk_acquire._http_get", fake_get)

    db = tmp_path / "uk.farchive"
    archive = Farchive(db)
    try:
        report = acquire_statute("ukpga/2023/55", archive, pit_date="2026-06-01")
    finally:
        archive.close()

    assert fetch_calls == [_DATED_UK_LOCATOR]
    assert report.dated_fetched is False
    assert report.dated_error == "http_404"
    assert report.has_errors is True

    reader = Farchive(db, readonly=True)
    try:
        assert reader.has(_DATED_UK_LOCATOR) is False
        assert reader.get(_UNDATED_UK_LOCATOR) is None
    finally:
        reader.close()


def test_acquire_statute_default_path_is_unchanged(
    tmp_path: Path, monkeypatch
) -> None:
    """Without --pit-date the enacted/current/effects lanes still run."""

    pytest.importorskip("farchive")
    from farchive import Farchive

    fetch_calls: list[str] = []
    current_xml = b"<Legislation>" + (b"x" * 100) + b"</Legislation>"

    def fake_get(
        url: str, delay: float = 0.5, last_time: list[float] | None = None
    ) -> tuple[bytes, int]:
        del delay, last_time
        fetch_calls.append(url)
        if "data.feed" in url:
            return b"<feed><title>effects</title></feed>", 200
        return current_xml, 200

    monkeypatch.setattr("lawvm.uk_legislation.uk_acquire._http_get", fake_get)

    db = tmp_path / "uk.farchive"
    archive = Farchive(db)
    try:
        report = acquire_statute("ukpga/2020/17", archive)
    finally:
        archive.close()

    assert report.dated_url is None
    assert report.enacted_fetched is True
    assert report.current_fetched is True
    assert report.effects_pages_fetched == 1
    assert len(fetch_calls) == 3
    assert not any("/2026-06-01/" in url for url in fetch_calls)

    reader = Farchive(db, readonly=True)
    try:
        assert reader.get("https://www.legislation.gov.uk/ukpga/2020/17/data.xml") == current_xml
    finally:
        reader.close()


def test_cli_dry_run_pit_date_shows_only_the_dated_locator(
    tmp_path: Path, capsys
) -> None:
    from lawvm.tools.uk_acquire import main as uk_acquire_main

    args = _make_args(
        statute_id="ukpga/2023/55",
        db=str(tmp_path / "absent.farchive"),
        pit_date="2026-06-01",
    )
    uk_acquire_main(args)

    captured = capsys.readouterr()
    assert "would_fetch=1" in captured.out
    assert f"WOULD FETCH: {_DATED_UK_LOCATOR}" in captured.out


@pytest.mark.parametrize(
    ("start", "end", "expected"),
    [
        ("2026-04-29", "2026-06-18", None),
        ("2026-04-14", None, "dated_version_end_date_missing"),
        ("2026-06-01", None, "dated_version_end_date_missing"),
        ("2026-06-18", None, "dated_version_starts_after_requested_date"),
        ("2026-03-03", "2026-05-31", "dated_version_ends_at_or_before_requested_date"),
        ("2026-03-03", "2026-06-01", "dated_version_ends_at_or_before_requested_date"),
    ],
)
def test_assess_uk_dated_version_window_boundaries(
    start: str, end: str | None, expected: str | None
) -> None:
    assessment = assess_uk_dated_version(
        _dated_uk_xml(start=start, end=end), requested_date="2026-06-01"
    )

    assert assessment.error_code == expected
    assert assessment.metadata is not None


def test_assess_uk_dated_version_refuses_missing_start_date() -> None:
    assessment = assess_uk_dated_version(
        _dated_uk_xml(start=None), requested_date="2026-06-01"
    )

    assert assessment.accepted is False
    assert assessment.error_code == "dated_version_start_date_missing"
    assert assessment.metadata is None


def test_assess_uk_dated_version_refuses_missing_end_date() -> None:
    assessment = assess_uk_dated_version(
        _dated_uk_xml(start="2026-04-14", valid="2026-04-14"),
        requested_date="2026-06-01",
    )

    assert assessment.accepted is False
    assert assessment.error_code == "dated_version_end_date_missing"
    assert assessment.metadata is not None
    assert assessment.metadata.declared_start_date == "2026-04-14"
    assert assessment.metadata.declared_end_date is None


def test_assess_uk_dated_version_refuses_later_valid_from() -> None:
    assessment = assess_uk_dated_version(
        _dated_uk_xml(
            start="2026-04-29", end="2026-06-18", valid="2026-07-01"
        ),
        requested_date="2026-06-01",
    )

    assert assessment.error_code == "dated_version_valid_from_after_requested_date"


def test_normalize_pit_date_rejects_non_canonical_text() -> None:
    assert normalize_pit_date("2026-06-01") == "2026-06-01"
    for value in ("20260601", "2026-6-1", "2026-02-30", ""):
        with pytest.raises(ValueError, match="pit_date must be YYYY-MM-DD"):
            normalize_pit_date(value)


def test_acquire_statute_rejects_pit_date_with_targeted_flags() -> None:
    archive = _FakeArchive()

    with pytest.raises(ValueError, match="cannot be combined"):
        acquire_statute("ukpga/2023/55", archive, pit_date="2026-06-01", enacted_only=True)
    with pytest.raises(ValueError, match="cannot be combined"):
        acquire_statute("ukpga/2023/55", archive, pit_date="2026-06-01", affecting=True)
