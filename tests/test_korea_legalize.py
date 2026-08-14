from __future__ import annotations

import json
import hashlib
from dataclasses import dataclass

from lawvm.korea.acquisition import KoreanHttpResponse
from lawvm.korea.legalize_snapshot_adapter import (
    LegalizeTerminalStatus,
    acquire_legalize_snapshot,
    legalize_path,
)


@dataclass
class _Archive:
    values: dict[str, bytes]
    metadata: dict[str, dict[str, object]]

    def __init__(self) -> None:
        self.values = {}
        self.metadata = {}

    def get(self, locator: str, *, at=None) -> bytes | None:
        del at
        return self.values.get(locator)

    def store(self, locator: str, data: bytes, *, observed_at=None, storage_class=None, series_key=None, metadata=None) -> str:
        del observed_at, storage_class, series_key
        self.values[locator] = data
        self.metadata[locator] = dict(metadata or {})
        return f"sha256:{len(data)}"


def _markdown(mst: str, promulgation_date: str, number: str) -> bytes:
    return (
        f"---\n"
        f"제목: 외무공무원법\n"
        f"법령MST: {mst}\n"
        f"법령ID: '000008'\n"
        f"법령구분: 법률\n"
        f"공포일자: {promulgation_date}\n"
        f"공포번호: '{number}'\n"
        f"시행일자: {promulgation_date}\n"
        f"상태: 시행\n"
        f"출처: https://www.law.go.kr/법령/외무공무원법\n"
        f"---\n\n# 외무공무원법\n\n본문 {mst}\n"
    ).encode()


class _LegalizeTransport:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.commits = (
            ("a" * 40, "2026-08-11T03:00:00Z", "법률: 외무공무원법 (일부개정)"),
            ("b" * 40, "2026-03-10T03:00:00Z", "법률: 외무공무원법 (일부개정)"),
            ("c" * 40, "2024-01-09T03:00:00Z", "법률: 외무공무원법 (일부개정)"),
        )

    def get(self, url: str, *, timeout_seconds: float) -> KoreanHttpResponse:
        del timeout_seconds
        self.calls.append(url)
        if "/releases/tags/" in url:
            manifest = (
                "# cache\n\n_Generated at 2026-08-08T21:19:59Z_\n\n"
                "| Filename | Bytes | sha256 |\n"
                "|---|---:|---|\n"
                "| `cache.part` | 10 | `sha256:" + "1" * 64 + "` |\n"
            ).encode()
            digest = hashlib.sha256(manifest).hexdigest()
            body = {
                "published_at": "2026-08-08T22:57:19Z",
                "assets": [
                    {
                        "name": "manifest.md",
                        "digest": "sha256:" + digest,
                        "browser_download_url": "https://assets.example/legalize/manifest.md",
                    }
                ],
            }
            return KoreanHttpResponse(200, json.dumps(body).encode(), {}, "application/json")
        if "assets.example/legalize/manifest.md" in url:
            return KoreanHttpResponse(
                200,
                (
                    "# cache\n\n_Generated at 2026-08-08T21:19:59Z_\n\n"
                    "| Filename | Bytes | sha256 |\n"
                    "|---|---:|---|\n"
                    "| `cache.part` | 10 | `sha256:" + "1" * 64 + "` |\n"
                ).encode(),
                {},
                "text/markdown",
            )
        if "/commits?" in url:
            body = [
                {
                    "sha": sha,
                    "commit": {"author": {"date": date}, "message": message + "\n\nbody"},
                }
                for sha, date, message in self.commits
            ]
            return KoreanHttpResponse(200, json.dumps(body, ensure_ascii=False).encode(), {}, "application/json")
        if "/main/" in url:
            return KoreanHttpResponse(200, _markdown("288687", "2026-08-11", "21869"), {}, "text/markdown")
        if "/" + ("a" * 40) + "/" in url:
            return KoreanHttpResponse(200, _markdown("288687", "2026-08-11", "21869"), {}, "text/markdown")
        if "/" + ("b" * 40) + "/" in url:
            return KoreanHttpResponse(200, _markdown("280000", "2026-03-10", "21500"), {}, "text/markdown")
        return KoreanHttpResponse(200, _markdown("270000", "2024-01-09", "20100"), {}, "text/markdown")


def test_legalize_bounded_history_is_typed_and_hash_pinned() -> None:
    archive = _Archive()
    transport = _LegalizeTransport()
    result = acquire_legalize_snapshot(
        archive,
        law_name="외무공무원법",
        history_limit=3,
        transport=transport,
        run_id="kr-test-legalize",
    )

    assert not result.blocking
    assert result.path == "kr/외무공무원법/법률.md"
    assert result.requests == 5
    assert len(result.commits) == 3
    assert len(result.snapshots) == 4
    assert result.snapshots[0].identity.mst == "288687"
    assert {snapshot.identity.mst for snapshot in result.snapshots} == {"288687", "280000", "270000"}
    assert all(len(snapshot.raw_sha256) == 64 for snapshot in result.snapshots)
    assert all(snapshot.retrieval_ref != snapshot.identity.mst for snapshot in result.snapshots)
    assert any(metadata.get("source_role") == "kr.legalize.markdown_projection" for metadata in archive.metadata.values())
    assert all("api_key" not in json.dumps(metadata, ensure_ascii=False) for metadata in archive.metadata.values())

    second = acquire_legalize_snapshot(
        archive,
        law_name="외무공무원법",
        history_limit=3,
        transport=transport,
        run_id="kr-test-legalize-cache",
    )
    assert second.requests == 0
    assert second.cached == 5
    assert len(transport.calls) == 5


def test_legalize_path_uses_documented_space_normalization() -> None:
    assert legalize_path("국가 공무원법", "법률") == "kr/국가공무원법/법률.md"


def test_legalize_rate_limit_is_blocking_and_retained() -> None:
    archive = _Archive()

    class _RateLimited:
        def get(self, url: str, *, timeout_seconds: float) -> KoreanHttpResponse:
            del url, timeout_seconds
            return KoreanHttpResponse(403, b"rate limit", {"X-RateLimit-Remaining": "0"}, "text/plain")

    result = acquire_legalize_snapshot(
        archive,
        law_name="외무공무원법",
        history_limit=1,
        transport=_RateLimited(),
        run_id="kr-test-legalize-rate-limit",
    )

    assert result.blocking
    assert result.receipts[0].status is LegalizeTerminalStatus.RATE_LIMITED
    assert result.receipts[0].status_code == 403
    assert any("/error/403" in locator for locator in archive.values)


def test_legalize_pins_small_cache_release_manifest_without_parts() -> None:
    archive = _Archive()
    result = acquire_legalize_snapshot(
        archive,
        law_name="외무공무원법",
        history_limit=1,
        cache_release_tag="cache-20260808",
        transport=_LegalizeTransport(),
        run_id="kr-test-legalize-release",
    )

    assert not result.blocking
    assert result.release_manifest is not None
    assert result.release_manifest.release_tag == "cache-20260808"
    assert result.release_manifest.manifest_sha256
    assert result.release_manifest.assets[0].name == "cache.part"
    assert any(
        metadata.get("source_role") == "kr.legalize.cache_release_manifest"
        for metadata in archive.metadata.values()
    )
