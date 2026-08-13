from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
import hashlib
import io
import json
import os
from pathlib import Path
import tarfile
from typing import cast

import zstandard as zstd
from farchive import BatchItem

import lawvm.korea.stream_mirror as mirror_module
from lawvm.korea.acquisition import KoreanHttpResponse
from lawvm.korea.stream_mirror import (
    MirrorOptions,
    MirrorRetryPolicy,
    _check_free_space,
    _monotone_observed_at,
    mirror_once,
)
from lawvm.tools.cli import _build_parser


@dataclass(frozen=True)
class _State:
    digest: str
    last_confirmed_at: datetime = datetime.min.replace(tzinfo=UTC)


class _Archive:
    def __init__(self) -> None:
        self.values: dict[str, bytes] = {}
        self.states: dict[str, _State] = {}
        self.observations: list[tuple[str, datetime | None]] = []

    def get(self, locator: str, *, at: datetime | None = None) -> bytes | None:
        del at
        return self.values.get(locator)

    def resolve(self, locator: str, *, at: datetime | None = None) -> _State | None:
        del at
        return self.states.get(locator)

    def observe(
        self,
        locator: str,
        digest: str,
        *,
        observed_at: datetime | None = None,
        series_key: str | None = None,
        metadata: dict[str, object] | None = None,
    ) -> _State:
        del series_key, metadata
        self.observations.append((locator, observed_at))
        state = _State(digest, observed_at or datetime.now(UTC))
        self.states[locator] = state
        return state

    def store(
        self,
        locator: str,
        data: bytes,
        *,
        observed_at: datetime | None = None,
        storage_class: str | None = None,
        series_key: str | None = None,
        metadata: dict[str, object] | None = None,
    ) -> str:
        del storage_class, series_key, metadata
        digest = hashlib.sha256(data).hexdigest()
        self.values[locator] = data
        self.states[locator] = _State(digest, observed_at or datetime.now(UTC))
        self.observations.append((locator, observed_at))
        return digest

    def store_batch(self, items: list[tuple[str, bytes] | BatchItem]) -> object:
        for item in items:
            if isinstance(item, tuple):
                locator, data = item
                self.store(locator, data)
                continue
            self.store(
                item.locator,
                item.data,
                observed_at=item.observed_at,
                storage_class=item.storage_class,
                series_key=item.series_key,
                metadata=item.metadata,
            )
        return object()


def _release_fixture() -> tuple[dict[str, bytes], bytes, dict[str, object]]:
    tar_buffer = io.BytesIO()
    with tarfile.open(fileobj=tar_buffer, mode="w") as tar:
        for name, data in {
            "detail/a.xml": b"<law id='a' />",
            "history/a.json": b'{"mst":"a"}',
        }.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    compressed = zstd.ZstdCompressor().compress(tar_buffer.getvalue())
    cuts = (len(compressed) // 3, 2 * len(compressed) // 3)
    part_bytes = (compressed[: cuts[0]], compressed[cuts[0] : cuts[1]], compressed[cuts[1] :])
    parts = [
        {
            "filename": f"cache-20260718.tar.zst.part{index:03d}",
            "sha256": hashlib.sha256(data).hexdigest(),
            "bytes": len(data),
        }
        for index, data in enumerate(part_bytes)
    ]
    files = [
        {"path": name, "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
        for name, data in {"detail/a.xml": b"<law id='a' />", "history/a.json": b'{"mst":"a"}'}.items()
    ]
    manifest = json.dumps(
        {
            "schema_version": 1,
            "created_at_utc": "2026-07-18T20:00:00Z",
            "parts": parts,
            "files": files,
            "totals": {"bytes": sum(row["bytes"] for row in files)},
        },
        ensure_ascii=False,
    ).encode()
    manifest_asset = {"name": "manifest.json", "bytes": len(manifest), "sha256": hashlib.sha256(manifest).hexdigest()}
    assets = [
        {"name": manifest_asset["name"], "size": manifest_asset["bytes"], "digest": f"sha256:{manifest_asset['sha256']}", "browser_download_url": "https://example.test/manifest.json"},
    ]
    payload_parts: dict[str, bytes] = {}
    for index, (part, row) in enumerate(zip(part_bytes, parts, strict=True)):
        assets.append({"name": row["filename"], "size": row["bytes"], "digest": f"sha256:{row['sha256']}", "browser_download_url": f"https://example.test/{row['filename']}"})
        payload_parts[f"https://example.test/{row['filename']}"] = part
    payload_parts["https://example.test/manifest.json"] = manifest
    release = {
        "tag_name": "cache-20260718",
        "published_at": "2026-07-18T21:03:25Z",
        "assets": assets,
    }
    return payload_parts, manifest, cast(dict[str, object], release)


class _Transport:
    def __init__(self, release: dict[str, object], payloads: dict[str, bytes]) -> None:
        self.release = release
        self.payloads = payloads
        self.calls: list[str] = []
        self.proxy_search_calls = 0

    def get(self, url: str, *, timeout_seconds: float) -> KoreanHttpResponse:
        del timeout_seconds
        self.calls.append(url)
        if url.startswith("https://api.github.com/repos/"):
            return KoreanHttpResponse(200, json.dumps([self.release]).encode(), {}, "application/json")
        if "/v1/korean-law/search" in url:
            self.proxy_search_calls += 1
            if self.proxy_search_calls == 1:
                return KoreanHttpResponse(429, b'{"retry_in_ms":1}', {"Content-Type": "application/json"}, "application/json")
            return KoreanHttpResponse(200, b'{"items":[{"MST":"123"}]}', {}, "application/json")
        if "/v1/korean-law/detail" in url:
            return KoreanHttpResponse(200, b'{"detail":"ok"}', {}, "application/json")
        return KoreanHttpResponse(200, self.payloads[url], {}, "application/json")

    def open(
        self,
        url: str,
        *,
        timeout_seconds: float,
        start_byte: int = 0,
        end_byte: int | None = None,
    ) -> io.BytesIO:
        del timeout_seconds
        stop = None if end_byte is None else end_byte + 1
        return io.BytesIO(self.payloads[url][start_byte:stop])


def test_stream_mirror_decompresses_split_tar_into_individual_members(tmp_path: Path) -> None:
    payloads, _manifest, release = _release_fixture()
    archive = _Archive()
    transport = _Transport(release, payloads)
    stats = mirror_once(
        archive,
        options=MirrorOptions(
            db_path=tmp_path / "korea.farchive",
            retry=MirrorRetryPolicy(attempts=2, max_sleep_seconds=1, timeout_seconds=1),
            min_free_bytes=0,
            receipt_flush_every=2,
            sleep_fn=lambda _seconds: None,
        ),
        transport=transport,
    )

    assert stats.releases_completed == 1
    assert stats.members_stored == 2
    assert stats.blocking == 0
    assert archive.values["kr://legalize/cache/detail/a.xml"] == b"<law id='a' />"
    assert archive.values["kr://legalize/cache/history/a.json"] == b'{"mst":"a"}'
    assert any("kr://runs/" in locator for locator, _ in archive.observations)


def test_stream_mirror_resumes_a_truncated_part_with_range_offset(tmp_path: Path) -> None:
    payloads, _manifest, release = _release_fixture()

    class _Interrupted(io.BytesIO):
        def __init__(self, data: bytes, *, fail_after: int) -> None:
            super().__init__(data)
            self._fail_after = fail_after
            self._failed = False

        def read(self, size: int | None = -1) -> bytes:
            if not self._failed:
                remaining = self._fail_after - self.tell()
                if remaining <= 0:
                    self._failed = True
                    raise OSError("simulated connection reset")
                if size is None or size < 0 or size > remaining:
                    size = remaining
            return super().read(size)

    class _ResumingTransport(_Transport):
        def __init__(self, release: dict[str, object], payloads: dict[str, bytes]) -> None:
            super().__init__(release, payloads)
            self.range_starts: list[int] = []
            self._interrupted = False

        def open(
            self,
            url: str,
            *,
            timeout_seconds: float,
            start_byte: int = 0,
            end_byte: int | None = None,
        ) -> io.BytesIO:
            del timeout_seconds, end_byte
            self.range_starts.append(start_byte)
            data = self.payloads[url][start_byte:]
            if start_byte == 0 and not self._interrupted:
                self._interrupted = True
                return _Interrupted(data, fail_after=min(3, len(data)))
            return io.BytesIO(data)

    archive = _Archive()
    transport = _ResumingTransport(release, payloads)
    stats = mirror_once(
        archive,
        options=MirrorOptions(
            db_path=tmp_path / "korea.farchive",
            retry=MirrorRetryPolicy(attempts=3, max_sleep_seconds=1, timeout_seconds=1),
            min_free_bytes=0,
            sleep_fn=lambda _seconds: None,
        ),
        transport=transport,
    )

    assert stats.releases_completed == 1
    assert stats.blocking == 0
    assert stats.retries >= 1
    assert any(start > 0 for start in transport.range_starts)


def test_stream_mirror_uses_bounded_http_windows(tmp_path: Path, monkeypatch) -> None:
    payloads, _manifest, release = _release_fixture()

    class _WindowTransport(_Transport):
        def __init__(self, release: dict[str, object], payloads: dict[str, bytes]) -> None:
            super().__init__(release, payloads)
            self.ranges: list[tuple[int, int | None]] = []

        def open(
            self,
            url: str,
            *,
            timeout_seconds: float,
            start_byte: int = 0,
            end_byte: int | None = None,
        ) -> io.BytesIO:
            self.ranges.append((start_byte, end_byte))
            return super().open(
                url,
                timeout_seconds=timeout_seconds,
                start_byte=start_byte,
                end_byte=end_byte,
            )

    monkeypatch.setattr(mirror_module, "_PART_WINDOW_BYTES", 2)
    archive = _Archive()
    transport = _WindowTransport(release, payloads)
    stats = mirror_once(
        archive,
        options=MirrorOptions(
            db_path=tmp_path / "korea.farchive",
            retry=MirrorRetryPolicy(attempts=2, max_sleep_seconds=1, timeout_seconds=1),
            min_free_bytes=0,
            sleep_fn=lambda _seconds: None,
        ),
        transport=transport,
    )

    assert stats.releases_completed == 1
    assert stats.blocking == 0
    assert len(transport.ranges) > 3
    assert all(end is not None and end - start + 1 <= 2 for start, end in transport.ranges)


def test_proxy_retry_uses_retry_in_ms_and_retains_detail(tmp_path: Path) -> None:
    payloads, _manifest, release = _release_fixture()
    archive = _Archive()
    transport = _Transport(release, payloads)
    stats = mirror_once(
        archive,
        options=MirrorOptions(
            db_path=tmp_path / "korea.farchive",
            all_releases=False,
            proxy_queries=("외무공무원법",),
            retry=MirrorRetryPolicy(attempts=3, max_sleep_seconds=1, timeout_seconds=1),
            min_free_bytes=0,
            sleep_fn=lambda _seconds: None,
        ),
        transport=transport,
    )

    assert stats.retries == 1
    assert stats.blocking == 0
    assert any(locator.startswith("kr://k-skill/search/") for locator in archive.values)
    assert any(locator.startswith("kr://k-skill/detail/123/") for locator in archive.values)


def test_incomplete_release_status_includes_terminal_receipt_blocking(tmp_path: Path) -> None:
    payloads, _manifest, release = _release_fixture()
    first_part = "https://example.test/cache-20260718.tar.zst.part000"
    payloads[first_part] = payloads[first_part][:-1] + bytes((payloads[first_part][-1] ^ 0x01,))
    archive = _Archive()
    stats = mirror_once(
        archive,
        options=MirrorOptions(
            db_path=tmp_path / "korea.farchive",
            retry=MirrorRetryPolicy(attempts=5, max_sleep_seconds=1, timeout_seconds=1),
            min_free_bytes=0,
            sleep_fn=lambda _seconds: None,
        ),
        transport=_Transport(release, payloads),
    )

    status = json.loads(
        archive.values[
            "kr://runs/kr-legalize-mirror/releases/cache-20260718/status.json"
        ]
    )
    assert stats.blocking > 0
    assert stats.retries == 3
    assert status["status"] == "incomplete"
    assert status["summary"]["blocking"] == stats.blocking


def test_member_size_cap_keeps_release_incomplete(tmp_path: Path) -> None:
    payloads, _manifest, release = _release_fixture()
    archive = _Archive()
    stats = mirror_once(
        archive,
        options=MirrorOptions(
            db_path=tmp_path / "korea.farchive",
            max_member_bytes=1,
            retry=MirrorRetryPolicy(attempts=3, max_sleep_seconds=1, timeout_seconds=1),
            min_free_bytes=0,
            sleep_fn=lambda _seconds: None,
        ),
        transport=_Transport(release, payloads),
    )

    status = json.loads(
        archive.values[
            "kr://runs/kr-legalize-mirror/releases/cache-20260718/status.json"
        ]
    )
    assert stats.releases_completed == 0
    assert stats.retries == 0
    assert stats.blocking == 2
    assert status["status"] == "incomplete"
    assert "member_size_cap" in status["reason"]


def test_member_size_cap_default_covers_published_large_index(tmp_path: Path) -> None:
    assert MirrorOptions(db_path=tmp_path / "korea.farchive").max_member_bytes == 512 * 1024 * 1024


def test_kr_mirror_cli_default_matches_stream_cap() -> None:
    args = _build_parser().parse_args(["kr-mirror", "--db", "data/korea.farchive"])
    assert args.max_member_bytes == 512 * 1024 * 1024


def test_disk_guard_probes_resolved_archive_target(tmp_path: Path, monkeypatch) -> None:
    target = tmp_path / "target-volume"
    target.mkdir()
    archive_path = target / "korea.farchive"
    archive_path.touch()
    link = tmp_path / "data" / "korea.farchive"
    link.parent.mkdir()
    link.symlink_to(archive_path)
    seen: list[Path] = []
    original_statvfs = os.statvfs

    def fake_statvfs(path: os.PathLike[str]) -> os.statvfs_result:
        seen.append(Path(path))
        return original_statvfs(".")

    monkeypatch.setattr(os, "statvfs", fake_statvfs)
    _check_free_space(link, required_bytes=0)

    assert seen == [archive_path.resolve()]


def test_monotone_observation_advances_past_later_existing_confirmation() -> None:
    archive = _Archive()
    locator = "kr://legalize/cache/detail/a.xml"
    later = datetime(2026, 8, 12, 12, 0, tzinfo=UTC)
    archive.states[locator] = _State("existing", later)

    observed = _monotone_observed_at(
        archive,
        locator,
        datetime(2026, 7, 18, 20, 0, tzinfo=UTC),
    )

    assert observed > later
