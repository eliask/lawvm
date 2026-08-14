from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from lawvm.uk_legislation import bootstrap
from lawvm.uk_legislation.bootstrap import (
    _openapi_server_urls,
    _parse_effect_entries,
    build_effects_graph,
    fetch_effects_pages,
    fetch_manifest,
)


def test_openapi_server_urls_extracts_server_url_metadata() -> None:
    urls = _openapi_server_urls(
        [{"url": "https://www.legislation.gov.uk"}, {"description": "missing url"}],
        source=Path("jurisdictions/uk/openapi/spec.yaml"),
    )

    assert urls == ["https://www.legislation.gov.uk", ""]


def test_openapi_server_urls_rejects_non_object_entries() -> None:
    with pytest.raises(ValueError, match="non-object entries at indexes: 1, 2"):
        _openapi_server_urls(
            [{"url": "https://www.legislation.gov.uk"}, "silently-dropped-before", 42],
            source=Path("jurisdictions/uk/openapi/spec.yaml"),
        )


def test_openapi_server_urls_rejects_non_array_servers_field() -> None:
    with pytest.raises(ValueError, match="servers field did not decode to a JSON array"):
        _openapi_server_urls({"url": "https://www.legislation.gov.uk"}, source=Path("jurisdictions/uk/openapi/spec.yaml"))


def test_fetch_manifest_writes_sha256_metadata(monkeypatch, tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "sources": [
                    {
                        "label": "pilot",
                        "artifacts": [
                            {
                                "url": "https://example.test/source.xml",
                                "path": "uk/pilot/source.xml",
                            }
                        ],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    monkeypatch.setattr(bootstrap, "_repo_root", lambda: repo)
    monkeypatch.setattr(
        bootstrap,
        "_download",
        lambda url: bootstrap._UKDownloadResult(b"<xml>source</xml>", f"{url}?final=1"),
    )

    assert fetch_manifest(manifest) == 0

    meta = json.loads((repo / "uk/pilot/source.xml.meta.json").read_text(encoding="utf-8"))
    assert meta == {
        "requested_url": "https://example.test/source.xml",
        "final_url": "https://example.test/source.xml?final=1",
        "bytes": len(b"<xml>source</xml>"),
        "sha256": hashlib.sha256(b"<xml>source</xml>").hexdigest(),
    }


def test_fetch_manifest_accounts_malformed_rows_and_keeps_valid_artifacts(
    monkeypatch,
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "sources": [
                    "not-an-object",
                    {"label": "bad-artifacts", "artifacts": "not-a-list"},
                    {"label": "missing-artifacts"},
                    {
                        "label": "mixed",
                        "artifacts": [
                            17,
                            {"path": "uk/missing-url.xml"},
                            {"url": "https://example.test/missing-path.xml"},
                            {"url": "https://example.test/escape.xml", "path": "../escape.xml"},
                            {
                                "url": "https://example.test/valid.xml",
                                "path": "uk/valid.xml",
                            },
                        ],
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(bootstrap, "_repo_root", lambda: repo)
    monkeypatch.setattr(
        bootstrap,
        "_download",
        lambda url: bootstrap._UKDownloadResult(b"<xml>valid</xml>", url),
    )
    diagnostics: list[dict[str, object]] = []

    assert fetch_manifest(manifest, diagnostics_out=diagnostics) == 7

    assert (repo / "uk/valid.xml").read_bytes() == b"<xml>valid</xml>"
    assert [row["rule_id"] for row in diagnostics] == [
        "uk_manifest_source_rejected",
        "uk_manifest_artifacts_rejected",
        "uk_manifest_artifacts_missing",
        "uk_manifest_artifact_rejected",
        "uk_manifest_artifact_url_rejected",
        "uk_manifest_artifact_path_rejected",
        "uk_manifest_artifact_path_rejected",
    ]
    assert diagnostics[-1]["detail"] == {
        "source_index": 3,
        "artifact_index": 3,
        "raw_value": "../escape.xml",
        "error": "Manifest path escapes repo root: ../escape.xml",
    }


@pytest.mark.parametrize(
    ("manifest_payload", "message"),
    [
        ([], "uk_manifest_root_rejected"),
        ({}, "uk_manifest_sources_missing"),
        ({"sources": {}}, "uk_manifest_sources_rejected"),
    ],
)
def test_fetch_manifest_rejects_malformed_root_shapes(
    manifest_payload: object,
    message: str,
    tmp_path: Path,
) -> None:
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps(manifest_payload), encoding="utf-8")

    with pytest.raises(ValueError, match=message):
        fetch_manifest(manifest)


def test_fetch_manifest_records_download_failure(
    monkeypatch,
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "sources": [
                    {
                        "label": "network-failure",
                        "artifacts": [
                            {
                                "url": "https://example.test/fails.xml",
                                "path": "uk/fails.xml",
                            }
                        ],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(bootstrap, "_repo_root", lambda: repo)

    def fail_download(_url: str) -> bootstrap._UKDownloadResult:
        raise bootstrap.URLError("offline")

    monkeypatch.setattr(bootstrap, "_download", fail_download)
    diagnostics: list[dict[str, object]] = []

    assert fetch_manifest(manifest, diagnostics_out=diagnostics) == 1
    assert diagnostics[0]["rule_id"] == "uk_manifest_download_failed"
    assert diagnostics[0]["detail"] == {
        "source_index": 0,
        "artifact_index": 0,
        "url": "https://example.test/fails.xml",
        "exception_type": "URLError",
        "error": "<urlopen error offline>",
    }
    assert not (repo / "uk/fails.xml").exists()


def test_fetch_effects_pages_writes_sha256_metadata(monkeypatch, tmp_path: Path) -> None:
    feed = tmp_path / "seed.feed"
    feed.write_text(
        """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom"
      xmlns:leg="http://www.legislation.gov.uk/namespaces/legislation">
  <leg:totalPages>2</leg:totalPages>
  <link rel="self" href="https://example.test/effects?page=1"/>
</feed>
""",
        encoding="utf-8",
    )
    out_dir = tmp_path / "pages"
    monkeypatch.setattr(
        bootstrap,
        "_download",
        lambda url: bootstrap._UKDownloadResult(b"<feed>page 2</feed>", f"{url}&resolved=1"),
    )

    assert fetch_effects_pages(feed, out_dir) == 0

    meta = json.loads((out_dir / "page-2.feed.meta.json").read_text(encoding="utf-8"))
    assert meta == {
        "requested_url": "https://example.test/effects?page=2",
        "final_url": "https://example.test/effects?page=2&resolved=1",
        "bytes": len(b"<feed>page 2</feed>"),
        "sha256": hashlib.sha256(b"<feed>page 2</feed>").hexdigest(),
    }


def test_fetch_effects_pages_rejects_non_feed_download_without_writing(
    monkeypatch,
    tmp_path: Path,
) -> None:
    feed = tmp_path / "seed.feed"
    feed.write_text(
        """<feed xmlns=\"http://www.w3.org/2005/Atom\"
                  xmlns:leg=\"http://www.legislation.gov.uk/namespaces/legislation\">
          <leg:totalPages>2</leg:totalPages>
          <link rel=\"self\" href=\"https://example.test/effects?page=1\"/>
        </feed>""",
        encoding="utf-8",
    )
    out_dir = tmp_path / "pages"
    monkeypatch.setattr(
        bootstrap,
        "_download",
        lambda _url: bootstrap._UKDownloadResult(
            b"<html><body>temporary error</body></html>",
            "https://example.test/effects?page=2",
        ),
    )

    assert fetch_effects_pages(feed, out_dir) == 1
    assert not (out_dir / "page-2.feed").exists()
    assert not (out_dir / "page-2.feed.meta.json").exists()


@pytest.mark.parametrize(
    ("field", "value", "summary_key", "minimum", "reason_code", "rule_id"),
    [
        ("page", "not-a-number", "page", 1, "not_integer", "uk_effect_feed_numeric_metadata_rejected"),
        ("totalPages", "", "total_pages", 0, "missing_or_empty", "uk_effect_feed_numeric_metadata_missing"),
        ("totalPages", "-1", "total_pages", 0, "below_minimum", "uk_effect_feed_numeric_metadata_rejected"),
        ("totalResults", "NaN", "total_results", 0, "not_integer", "uk_effect_feed_numeric_metadata_rejected"),
    ],
)
def test_parse_effect_entries_retains_numeric_metadata_residual(
    field: str,
    value: str,
    summary_key: str,
    minimum: int,
    reason_code: str,
    rule_id: str,
    tmp_path: Path,
) -> None:
    values = {"page": "1", "totalPages": "1", "totalResults": "0"}
    values[field] = value
    feed = tmp_path / "effects.feed"
    feed.write_text(
        f"""<feed xmlns="http://www.w3.org/2005/Atom"
                  xmlns:leg="http://www.legislation.gov.uk/namespaces/legislation"
                  xmlns:openSearch="http://a9.com/-/spec/opensearch/1.1/">
          <leg:page>{values['page']}</leg:page>
          <leg:totalPages>{values['totalPages']}</leg:totalPages>
          <openSearch:totalResults>{values['totalResults']}</openSearch:totalResults>
        </feed>""",
        encoding="utf-8",
    )
    diagnostics: list[dict[str, object]] = []

    summary = _parse_effect_entries(feed, diagnostics_out=diagnostics)

    assert summary[summary_key] is None
    assert summary["metadata_diagnostics"] == diagnostics
    assert len(diagnostics) == 1
    diagnostic = diagnostics[0]
    assert diagnostic["rule_id"] == rule_id
    assert diagnostic["blocking"] is True
    assert diagnostic["detail"] == {
        "field": field,
        "raw_value": value,
        "reason_code": reason_code,
        "minimum": minimum,
    }


def test_build_effects_graph_marks_invalid_metadata_partial(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    current_xml = tmp_path / "current.xml"
    current_xml.write_text(
        """<feed xmlns="http://www.w3.org/2005/Atom">
          <link rel="http://purl.org/dc/terms/hasVersion" title="2024-01-01"/>
        </feed>""",
        encoding="utf-8",
    )
    feed = tmp_path / "effects.feed"
    feed.write_text(
        """<feed xmlns="http://www.w3.org/2005/Atom"
                  xmlns:leg="http://www.legislation.gov.uk/namespaces/legislation"
                  xmlns:openSearch="http://a9.com/-/spec/opensearch/1.1/">
          <leg:page>1</leg:page>
          <leg:totalPages>not-a-number</leg:totalPages>
          <openSearch:totalResults>0</openSearch:totalResults>
        </feed>""",
        encoding="utf-8",
    )

    assert build_effects_graph(current_xml, [feed]) == 0

    graph = json.loads(capsys.readouterr().out)
    assert graph["coverage"]["metadata_error_count"] == 1
    assert graph["coverage"]["partial_feed"] is True
    assert graph["source_diagnostics"][0]["rule_id"] == (
        "uk_effect_feed_numeric_metadata_rejected"
    )


def test_fetch_effects_pages_rejects_invalid_total_pages_without_fetching(
    monkeypatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    feed = tmp_path / "seed.feed"
    feed.write_text(
        """<feed xmlns="http://www.w3.org/2005/Atom"
                  xmlns:leg="http://www.legislation.gov.uk/namespaces/legislation">
          <leg:totalPages>not-a-number</leg:totalPages>
          <link rel="self" href="https://example.test/effects?page=1"/>
        </feed>""",
        encoding="utf-8",
    )
    out_dir = tmp_path / "pages"

    def unexpected_download(_url: str) -> bootstrap._UKDownloadResult:
        raise AssertionError("invalid metadata must be rejected before fetching")

    monkeypatch.setattr(bootstrap, "_download", unexpected_download)

    assert fetch_effects_pages(feed, out_dir) == 1
    assert not out_dir.exists()
    assert "uk_effect_feed_numeric_metadata_rejected" in capsys.readouterr().err


def test_fetch_effects_pages_rejects_missing_total_pages_without_fetching(
    monkeypatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    feed = tmp_path / "seed.feed"
    feed.write_text(
        """<feed xmlns="http://www.w3.org/2005/Atom">
          <link rel="self" href="https://example.test/effects?page=1"/>
        </feed>""",
        encoding="utf-8",
    )
    out_dir = tmp_path / "pages"

    def unexpected_download(_url: str) -> bootstrap._UKDownloadResult:
        raise AssertionError("missing metadata must be rejected before fetching")

    monkeypatch.setattr(bootstrap, "_download", unexpected_download)

    assert fetch_effects_pages(feed, out_dir) == 1
    assert not out_dir.exists()
    assert "uk_effect_feed_numeric_metadata_missing" in capsys.readouterr().err


def test_fetch_effects_pages_accepts_zero_total_pages(
    monkeypatch,
    tmp_path: Path,
) -> None:
    feed = tmp_path / "seed.feed"
    feed.write_text(
        """<feed xmlns="http://www.w3.org/2005/Atom"
                  xmlns:leg="http://www.legislation.gov.uk/namespaces/legislation">
          <leg:totalPages>0</leg:totalPages>
          <link rel="self" href="https://example.test/effects?page=1"/>
        </feed>""",
        encoding="utf-8",
    )
    out_dir = tmp_path / "pages"

    def unexpected_download(_url: str) -> bootstrap._UKDownloadResult:
        raise AssertionError("an empty feed has no remaining pages")

    monkeypatch.setattr(bootstrap, "_download", unexpected_download)

    assert fetch_effects_pages(feed, out_dir) == 0
    assert out_dir.is_dir()
    assert list(out_dir.iterdir()) == []


def test_parse_effect_entries_records_entry_without_effect(tmp_path: Path) -> None:
    feed = tmp_path / "effects.feed"
    feed.write_text(
        """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom"
      xmlns:leg="http://www.legislation.gov.uk/namespaces/legislation"
      xmlns:openSearch="http://a9.com/-/spec/opensearch/1.1/"
      xmlns:ukm="http://www.legislation.gov.uk/namespaces/metadata">
  <leg:page>1</leg:page>
  <leg:totalPages>1</leg:totalPages>
  <openSearch:totalResults>1</openSearch:totalResults>
  <entry>
    <id>missing-effect-entry</id>
    <title>Editorial feed item without effect metadata</title>
  </entry>
</feed>
""",
        encoding="utf-8",
    )
    diagnostics: list[dict[str, object]] = []

    summary = _parse_effect_entries(feed, diagnostics_out=diagnostics)

    assert summary["effects"] == []
    assert diagnostics == [
        {
            "rule_id": "uk_effect_feed_entry_without_effect_skipped",
            "kind": "uk_effect_feed_entry_without_effect_skipped",
            "family": "source_pathology",
            "phase": "acquisition",
            "source": str(feed),
            "reason": "UK affected-statute feed entry was skipped because it did not contain a metadata Effect element",
            "blocking": True,
            "strict_disposition": "block",
            "quirks_disposition": "record",
            "detail": {
                "entry_index": 0,
                "entry_id": "missing-effect-entry",
                "entry_title": "Editorial feed item without effect metadata",
            },
        }
    ]


def test_build_effects_graph_threads_effect_feed_source_diagnostics(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    current_xml = tmp_path / "current.xml"
    current_xml.write_text(
        """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <link rel="http://purl.org/dc/terms/hasVersion" title="2024-01-01" href="/id/version/2024-01-01"/>
</feed>
""",
        encoding="utf-8",
    )
    feed = tmp_path / "effects.feed"
    feed.write_text(
        """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom"
      xmlns:leg="http://www.legislation.gov.uk/namespaces/legislation"
      xmlns:openSearch="http://a9.com/-/spec/opensearch/1.1/"
      xmlns:ukm="http://www.legislation.gov.uk/namespaces/metadata">
  <leg:page>1</leg:page>
  <leg:totalPages>1</leg:totalPages>
  <openSearch:totalResults>1</openSearch:totalResults>
  <entry>
    <id>missing-effect-entry</id>
    <title>Editorial feed item without effect metadata</title>
  </entry>
</feed>
""",
        encoding="utf-8",
    )

    assert build_effects_graph(current_xml, [feed]) == 0

    graph = json.loads(capsys.readouterr().out)
    assert graph["source_diagnostics"][0]["rule_id"] == "uk_effect_feed_entry_without_effect_skipped"
    assert graph["source_diagnostics"][0]["strict_disposition"] == "block"
