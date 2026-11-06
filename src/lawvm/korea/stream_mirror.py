"""Streaming public Korean source acquisition into one farchive.

This module owns acquisition only.  Legalize-KR cache releases are split
Zstandard streams containing a tar archive.  The importer concatenates the
parts over HTTP, feeds the non-seekable stream to ``tarfile`` in ``r|`` mode,
and stores each regular member independently in farchive.  No extracted cache
tree is materialized on disk and no cache member is replay authority.

The same bounded retry policy is used for the documented hosted proxy.  A
``429`` response is retried using ``retry_in_ms``/``retry_after_ms`` JSON
fields, ``Retry-After``, or a bounded exponential fallback.  Every terminal
unit and every skipped or malformed member is retained as a typed receipt.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import tarfile
import time
import uuid
from typing import BinaryIO, Protocol, cast
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

import zstandard as zstd
from farchive import BatchItem

from lawvm.core.frozen_values import freeze_mapping
from lawvm.korea.archive_protocol import KoreanArchive, KoreanHttpResponse

_GITHUB_RELEASES = "https://api.github.com/repos/legalize-kr/legalize-pipeline/releases"
_KSKILL_PROXY = "https://k-skill-proxy.nomadamas.org"
_USER_AGENT = "LawVM/0.1 (Korean source mirror; source-only acquisition)"
_READ_CHUNK = 1024 * 1024
# The public manifests contain one known 440 MB JSON index member.  Keep a
# bounded per-member ceiling that admits that witnessed source unit while
# still refusing an unbounded decompression bomb.  The farchive writer only
# accepts bytes, so one member is necessarily buffered at a time.
_DEFAULT_MAX_MEMBER_BYTES = 512 * 1024 * 1024
# The public release CDN routinely resets multi-gigabyte responses before the
# advertised EOF.  Keep each HTTP window bounded while preserving one logical
# non-seekable byte stream for zstd/tar; the window boundary is not a temp-file
# seam and is invisible to the decompressor.
_PART_WINDOW_BYTES = 128 * 1024 * 1024
_GIB = 1024**3
_MAX_ASSET_INTEGRITY_ATTEMPTS = 3
_RETRYABLE_STATUS = frozenset({408, 425, 429, 500, 502, 503, 504})
_PART_RE = re.compile(r"\.tar\.zst\.part(\d+)$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


class MirrorTerminalStatus(StrEnum):
    STORED = "stored"
    CACHED = "cached"
    RETRIED = "retried"
    RATE_LIMITED = "rate_limited"
    HTTP_ERROR = "http_error"
    TRANSPORT_ERROR = "transport_error"
    INTEGRITY_ERROR = "integrity_error"
    UNEXPECTED_MEMBER = "unexpected_member"
    MEMBER_TOO_LARGE = "member_too_large"
    INCOMPLETE = "incomplete"
    COMPLETE = "complete"
    SKIPPED = "skipped"


class MirrorSourceRole(StrEnum):
    RELEASE_CATALOG = "kr.legalize.release_catalog"
    RELEASE_MANIFEST = "kr.legalize.cache_release_manifest"
    CACHE_MEMBER = "kr.legalize.cache_member"
    CACHE_MEMBER_ERROR = "kr.legalize.cache_member_error"
    PROXY_SEARCH = "kr.k_skill.proxy_search"
    PROXY_DETAIL = "kr.k_skill.proxy_detail"


class MirrorArchiveState(Protocol):
    @property
    def digest(self) -> str: ...
    @property
    def last_confirmed_at(self) -> datetime: ...


class MirrorArchive(KoreanArchive, Protocol):
    def store_batch(self, items: list[tuple[str, bytes] | BatchItem]) -> object: ...

    def resolve(self, locator: str, *, at: datetime | None = None) -> MirrorArchiveState | None: ...

    def observe(
        self,
        locator: str,
        digest: str,
        *,
        observed_at: datetime | None = None,
        series_key: str | None = None,
        metadata: dict[str, object] | None = None,
    ) -> MirrorArchiveState: ...


class MirrorStreamTransport(Protocol):
    def get(self, url: str, *, timeout_seconds: float) -> KoreanHttpResponse: ...

    def open(
        self,
        url: str,
        *,
        timeout_seconds: float,
        start_byte: int = 0,
        end_byte: int | None = None,
    ) -> BinaryIO: ...


class MirrorTransportError(RuntimeError):
    """A request failed after its bounded retry policy was exhausted."""

    def __init__(
        self,
        *,
        url: str,
        status_code: int | None,
        attempts: int,
        reason: str,
        response_body: bytes = b"",
    ) -> None:
        self.url = url
        self.status_code = status_code
        self.attempts = attempts
        self.reason = reason
        self.response_body = response_body
        super().__init__(reason)


class MirrorAssetIntegrityError(RuntimeError):
    """A streamed release part did not match its published digest/size."""

    def __init__(self, *, name: str, expected_bytes: int, actual_bytes: int, expected_sha256: str, actual_sha256: str) -> None:
        self.name = name
        self.expected_bytes = expected_bytes
        self.actual_bytes = actual_bytes
        self.expected_sha256 = expected_sha256
        self.actual_sha256 = actual_sha256
        super().__init__(
            f"release part {name} integrity mismatch: "
            f"bytes {actual_bytes} != {expected_bytes} or sha256 differs"
        )


class MirrorMemberTooLargeError(RuntimeError):
    """A manifest member was observed but could not be admitted under the cap."""

    def __init__(self, *, release_tag: str, paths: Sequence[str], max_member_bytes: int) -> None:
        self.release_tag = release_tag
        self.paths = tuple(paths)
        self.max_member_bytes = max_member_bytes
        super().__init__(
            f"release {release_tag} has {len(self.paths)} member(s) above "
            f"max_member_bytes={max_member_bytes}: {self.paths[:8]}"
        )


@dataclass(frozen=True, slots=True)
class MirrorRetryPolicy:
    attempts: int = 30
    max_sleep_seconds: float = 900.0
    timeout_seconds: float = 120.0

    def __post_init__(self) -> None:
        if self.attempts < 1:
            raise ValueError("retry attempts must be positive")
        if self.max_sleep_seconds < 0 or self.timeout_seconds <= 0:
            raise ValueError("retry sleep/timeout values are invalid")


@dataclass(frozen=True, slots=True)
class MirrorReleaseAsset:
    name: str
    url: str
    bytes_count: int
    sha256: str

    def __post_init__(self) -> None:
        if not self.name or not self.url or self.bytes_count < 0 or not _SHA256_RE.fullmatch(self.sha256):
            raise ValueError("MirrorReleaseAsset fields are invalid")


@dataclass(frozen=True, slots=True)
class MirrorRelease:
    tag: str
    published_at: str
    api_url: str
    assets: tuple[MirrorReleaseAsset, ...]

    def asset(self, name: str) -> MirrorReleaseAsset | None:
        return next((asset for asset in self.assets if asset.name == name), None)

    def parts(self) -> tuple[MirrorReleaseAsset, ...]:
        parts = [asset for asset in self.assets if _PART_RE.search(asset.name)]
        return tuple(sorted(parts, key=lambda asset: _part_number(asset.name)))


@dataclass(frozen=True, slots=True)
class MirrorExpectedFile:
    path: str
    bytes_count: int
    sha256: str

    def __post_init__(self) -> None:
        if not self.path or self.bytes_count < 0 or not _SHA256_RE.fullmatch(self.sha256):
            raise ValueError("MirrorExpectedFile fields are invalid")


@dataclass(frozen=True, slots=True)
class MirrorReleaseManifest:
    release_tag: str
    generated_at: datetime
    sha256: str
    files: Mapping[str, MirrorExpectedFile]
    parts: tuple[MirrorExpectedFile, ...]
    total_bytes: int

    def __post_init__(self) -> None:
        if not self.release_tag or not _SHA256_RE.fullmatch(self.sha256) or self.total_bytes < 0:
            raise ValueError("MirrorReleaseManifest fields are invalid")
        object.__setattr__(self, "files", freeze_mapping(self.files))


@dataclass(frozen=True, slots=True)
class MirrorReceipt:
    run_id: str
    unit: str
    locator: str
    status: MirrorTerminalStatus
    bytes_count: int
    blocking: bool
    release_tag: str = ""
    url: str = ""
    status_code: int | None = None
    detail: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.run_id or not self.unit or not self.locator or self.bytes_count < 0:
            raise ValueError("MirrorReceipt identity/size fields are invalid")
        object.__setattr__(self, "detail", freeze_mapping(self.detail))

    def to_jsonable(self) -> dict[str, object]:
        return {
            "run_id": self.run_id,
            "unit": self.unit,
            "locator": self.locator,
            "status": self.status.value,
            "bytes": self.bytes_count,
            "blocking": self.blocking,
            "release_tag": self.release_tag,
            "url": self.url,
            "status_code": self.status_code,
            "detail": dict(self.detail),
        }


@dataclass
class MirrorStats:
    run_id: str
    releases_seen: int = 0
    releases_completed: int = 0
    releases_skipped: int = 0
    members_seen: int = 0
    members_stored: int = 0
    members_cached: int = 0
    members_skipped: int = 0
    bytes_stored: int = 0
    requests: int = 0
    retries: int = 0
    receipts: int = 0
    blocking: int = 0
    diagnostics: int = 0
    last_release: str = ""
    stopped_reason: str = ""

    def as_summary(self) -> dict[str, object]:
        return {
            "run_id": self.run_id,
            "releases_seen": self.releases_seen,
            "releases_completed": self.releases_completed,
            "releases_skipped": self.releases_skipped,
            "members_seen": self.members_seen,
            "members_stored": self.members_stored,
            "members_cached": self.members_cached,
            "members_skipped": self.members_skipped,
            "bytes_stored": self.bytes_stored,
            "requests": self.requests,
            "retries": self.retries,
            "receipts": self.receipts,
            "blocking": self.blocking,
            "diagnostics": self.diagnostics,
            "last_release": self.last_release,
            "stopped_reason": self.stopped_reason,
        }


@dataclass(frozen=True, slots=True)
class MirrorOptions:
    db_path: Path
    release_tags: tuple[str, ...] = ()
    all_releases: bool = True
    max_release_pages: int = 10
    retry: MirrorRetryPolicy = field(default_factory=MirrorRetryPolicy)
    max_member_bytes: int = _DEFAULT_MAX_MEMBER_BYTES
    min_free_bytes: int = 200 * _GIB
    page_size: int = 100
    proxy_queries: tuple[str, ...] = ()
    proxy_base_url: str = _KSKILL_PROXY
    proxy_max_details: int = 20
    receipt_flush_every: int = 1000
    batch_size: int = 512
    compression_level: int = 1
    run_id: str = ""
    progress: bool = True
    sleep_fn: Callable[[float], None] = time.sleep

    def __post_init__(self) -> None:
        if self.max_release_pages < 1 or self.page_size < 1:
            raise ValueError("release pagination values must be positive")
        if self.max_member_bytes < 1 or self.min_free_bytes < 0:
            raise ValueError("member/free-space limits are invalid")
        if self.proxy_max_details < 0 or self.receipt_flush_every < 1 or self.batch_size < 1 or not 1 <= self.compression_level <= 19:
            raise ValueError("proxy/receipt limits are invalid")
        if not self.proxy_base_url.startswith("https://"):
            raise ValueError("proxy base URL must be HTTPS")
        object.__setattr__(self, "release_tags", tuple(dict.fromkeys(self.release_tags)))
        object.__setattr__(self, "proxy_queries", tuple(query for query in self.proxy_queries if query))


def _json_bytes(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _parse_iso_timestamp(value: object, *, field_name: str) -> datetime:
    if not isinstance(value, str) or not value:
        raise ValueError(f"{field_name}_missing")
    normalized = value.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise ValueError(f"{field_name}_invalid:{value[:80]}") from exc
    if parsed.tzinfo is None:
        raise ValueError(f"{field_name}_timezone_missing:{value[:80]}")
    return parsed.astimezone(UTC)


def _sha256_field(value: object, *, field_name: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field_name}_missing")
    digest = value.removeprefix("sha256:")
    if not _SHA256_RE.fullmatch(digest):
        raise ValueError(f"{field_name}_invalid")
    return digest


def _part_number(name: str) -> int:
    match = _PART_RE.search(name)
    if match is None:
        raise ValueError(f"release_part_name_invalid:{name[:120]}")
    return int(match.group(1))


def _safe_member_path(raw: object) -> str:
    if not isinstance(raw, str) or not raw:
        raise ValueError("member_path_missing")
    path = PurePosixPath(raw)
    if path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
        raise ValueError(f"member_path_unsafe:{raw[:300]}")
    return "/".join(path.parts)


def _parse_release(data: bytes, *, api_url: str) -> tuple[MirrorRelease, ...]:
    try:
        payload = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("release_catalog_invalid_json") from exc
    if not isinstance(payload, list):
        raise ValueError("release_catalog_not_list")
    releases: list[MirrorRelease] = []
    for row in payload:
        if not isinstance(row, dict):
            raise ValueError("release_catalog_entry_not_object")
        tag = row.get("tag_name")
        published = row.get("published_at")
        assets_raw = row.get("assets")
        if not isinstance(tag, str) or not tag.startswith("cache-") or not isinstance(published, str) or not isinstance(assets_raw, list):
            continue
        assets: list[MirrorReleaseAsset] = []
        for asset in assets_raw:
            if not isinstance(asset, dict):
                raise ValueError(f"release_asset_not_object:{tag}")
            name = asset.get("name")
            url = asset.get("browser_download_url")
            size = asset.get("size")
            if not isinstance(name, str) or not isinstance(url, str) or not isinstance(size, int):
                raise ValueError(f"release_asset_fields_missing:{tag}")
            digest = _sha256_field(asset.get("digest"), field_name=f"{tag}.{name}.digest")
            assets.append(MirrorReleaseAsset(name=name, url=url, bytes_count=size, sha256=digest))
        releases.append(MirrorRelease(tag=tag, published_at=published, api_url=api_url, assets=tuple(assets)))
    return tuple(sorted(releases, key=lambda release: (release.published_at, release.tag)))


def _parse_release_manifest(data: bytes, *, release: MirrorRelease) -> MirrorReleaseManifest:
    digest = hashlib.sha256(data).hexdigest()
    manifest_asset = release.asset("manifest.json")
    if manifest_asset is not None and digest != manifest_asset.sha256:
        raise ValueError("release_manifest_asset_digest_mismatch")
    try:
        payload = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("release_manifest_invalid_json") from exc
    if not isinstance(payload, dict):
        raise ValueError("release_manifest_not_object")
    generated_at = _parse_iso_timestamp(payload.get("created_at_utc"), field_name="created_at_utc")
    files_raw = payload.get("files")
    parts_raw = payload.get("parts")
    totals_raw = payload.get("totals")
    if not isinstance(files_raw, list) or not isinstance(parts_raw, list) or not isinstance(totals_raw, dict):
        raise ValueError("release_manifest_shape_invalid")
    files: dict[str, MirrorExpectedFile] = {}
    for row in files_raw:
        if not isinstance(row, dict):
            raise ValueError("release_manifest_file_not_object")
        path = _safe_member_path(row.get("path"))
        raw_bytes = row.get("bytes")
        if not isinstance(raw_bytes, int):
            raise ValueError(f"release_manifest_file_bytes_missing:{path}")
        files[path] = MirrorExpectedFile(path=path, bytes_count=raw_bytes, sha256=_sha256_field(row.get("sha256"), field_name=f"{path}.sha256"))
    parts: list[MirrorExpectedFile] = []
    for row in parts_raw:
        if not isinstance(row, dict):
            raise ValueError("release_manifest_part_not_object")
        filename = row.get("filename")
        raw_bytes = row.get("bytes")
        if not isinstance(filename, str) or not isinstance(raw_bytes, int):
            raise ValueError("release_manifest_part_fields_missing")
        parts.append(MirrorExpectedFile(path=filename, bytes_count=raw_bytes, sha256=_sha256_field(row.get("sha256"), field_name=f"{filename}.sha256")))
    total_bytes = totals_raw.get("bytes")
    if not isinstance(total_bytes, int):
        raise ValueError("release_manifest_total_bytes_missing")
    return MirrorReleaseManifest(
        release_tag=release.tag,
        generated_at=generated_at,
        sha256=digest,
        files=files,
        parts=tuple(parts),
        total_bytes=total_bytes,
    )


def _retry_delay_seconds(response: KoreanHttpResponse | None, *, attempt: int, policy: MirrorRetryPolicy) -> float:
    """Extract the provider's retry timer before using exponential fallback."""

    if response is not None:
        for key, value in response.headers.items():
            if key.lower() in {"retry-after", "retry-in-ms", "retry-after-ms"}:
                try:
                    numeric = float(value)
                except ValueError:
                    continue
                seconds = numeric / 1000.0 if key.lower().endswith("-ms") or key.lower() == "retry-in-ms" else numeric
                return min(max(seconds, 0.0), policy.max_sleep_seconds)
        try:
            payload = json.loads(response.body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            payload = None
        if isinstance(payload, dict):
            for key in ("retry_in_ms", "retry_after_ms", "retry_after"):
                value = payload.get(key)
                if isinstance(value, (int, float)):
                    seconds = float(value) / 1000.0 if key.endswith("_ms") else float(value)
                    return min(max(seconds, 0.0), policy.max_sleep_seconds)
    return min(float(2**min(attempt, 10)), policy.max_sleep_seconds)


def _retryable(status_code: int | None) -> bool:
    return status_code is None or status_code in _RETRYABLE_STATUS


def _response_snippet(body: bytes) -> str:
    return body[:400].decode("utf-8", "replace")


class UrllibMirrorTransport:
    """Small production transport; stream responses remain unbuffered."""

    def __init__(self, *, user_agent: str = _USER_AGENT) -> None:
        self._user_agent = user_agent

    def get(self, url: str, *, timeout_seconds: float) -> KoreanHttpResponse:
        request = Request(url, headers={"User-Agent": self._user_agent, "Accept": "application/json, text/plain, */*"})
        try:
            with urlopen(request, timeout=timeout_seconds) as response:  # noqa: S310 (fixed HTTPS/API URLs)
                return KoreanHttpResponse(response.getcode(), response.read(), dict(response.headers.items()), response.headers.get("Content-Type", ""))
        except HTTPError as exc:
            return KoreanHttpResponse(exc.code, exc.read(), dict(exc.headers.items()), exc.headers.get("Content-Type", ""))
        except (URLError, TimeoutError, OSError) as exc:
            return KoreanHttpResponse(0, str(getattr(exc, "reason", exc)).encode("utf-8", "replace"), {}, "text/plain")

    def open(
        self,
        url: str,
        *,
        timeout_seconds: float,
        start_byte: int = 0,
        end_byte: int | None = None,
    ) -> BinaryIO:
        headers = {
            "User-Agent": self._user_agent,
            "Accept": "application/octet-stream, */*",
        }
        if start_byte < 0:
            raise ValueError("start_byte must be non-negative")
        if end_byte is not None and end_byte < start_byte:
            raise ValueError("end_byte must be >= start_byte")
        if start_byte:
            range_start = start_byte
        else:
            range_start = 0
        if end_byte is None:
            headers["Range"] = f"bytes={range_start}-"
        else:
            headers["Range"] = f"bytes={range_start}-{end_byte}"
        request = Request(url, headers=headers)
        return cast(BinaryIO, urlopen(request, timeout=timeout_seconds))  # noqa: S310 (fixed HTTPS/CDN URLs)


def _request_bytes(
    transport: MirrorStreamTransport,
    url: str,
    *,
    policy: MirrorRetryPolicy,
    stats: MirrorStats,
    sleep_fn: Callable[[float], None],
) -> bytes:
    last_response: KoreanHttpResponse | None = None
    last_reason = ""
    for attempt in range(policy.attempts):
        stats.requests += 1
        try:
            response = transport.get(url, timeout_seconds=policy.timeout_seconds)
        except (HTTPError, URLError, TimeoutError, OSError) as exc:
            response = KoreanHttpResponse(0, str(exc).encode("utf-8", "replace"), {}, "text/plain")
        last_response = response
        if 200 <= response.status_code < 300 and response.body:
            return response.body
        last_reason = f"HTTP {response.status_code}" if response.status_code else _response_snippet(response.body)
        if not _retryable(response.status_code) or attempt + 1 >= policy.attempts:
            break
        stats.retries += 1
        sleep_fn(_retry_delay_seconds(response, attempt=attempt, policy=policy))
    raise MirrorTransportError(
        url=url,
        status_code=last_response.status_code if last_response else None,
        attempts=policy.attempts,
        reason=last_reason or "request_failed",
        response_body=last_response.body if last_response else b"",
    )


class _ConcatenatedPartStream:
    """A non-seekable reader over the split bytes of one release stream."""

    def __init__(
        self,
        transport: MirrorStreamTransport,
        parts: tuple[MirrorReleaseAsset, ...],
        *,
        policy: MirrorRetryPolicy,
        stats: MirrorStats,
        sleep_fn: Callable[[float], None],
    ) -> None:
        self._transport = transport
        self._parts = parts
        self._policy = policy
        self._stats = stats
        self._sleep_fn = sleep_fn
        self._index = 0
        self._response: BinaryIO | None = None
        self._part_bytes = 0
        self._part_hash = hashlib.sha256()
        self._part_resume_attempts = 0
        self._response_end_byte: int | None = None
        self._closed = False

    def __enter__(self) -> "_ConcatenatedPartStream":
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> bool:
        self.close()
        return False

    def readable(self) -> bool:
        return True

    def close(self) -> None:
        self._closed = True
        if self._response is not None:
            self._response.close()
            self._response = None

    def _open_part(self, asset: MirrorReleaseAsset, *, start_byte: int) -> None:
        end_byte = min(asset.bytes_count - 1, start_byte + _PART_WINDOW_BYTES - 1)
        last_response: KoreanHttpResponse | None = None
        last_reason = ""
        for attempt in range(self._policy.attempts):
            self._stats.requests += 1
            try:
                response = self._transport.open(
                    asset.url,
                    timeout_seconds=self._policy.timeout_seconds,
                    start_byte=start_byte,
                    end_byte=end_byte,
                )
            except HTTPError as exc:
                body = exc.read()
                last_response = KoreanHttpResponse(exc.code, body, dict(exc.headers.items()), exc.headers.get("Content-Type", ""))
                response = None
            except (URLError, TimeoutError, OSError) as exc:
                last_response = KoreanHttpResponse(0, str(exc).encode("utf-8", "replace"), {}, "text/plain")
                response = None
            if response is not None:
                self._response = response
                self._response_end_byte = end_byte
                return
            last_reason = f"HTTP {last_response.status_code}" if last_response and last_response.status_code else _response_snippet(last_response.body if last_response else b"")
            if not _retryable(last_response.status_code if last_response else None) or attempt + 1 >= self._policy.attempts:
                break
            self._stats.retries += 1
            self._sleep_fn(_retry_delay_seconds(last_response, attempt=attempt, policy=self._policy))
        raise MirrorTransportError(
            url=asset.url,
            status_code=last_response.status_code if last_response else None,
            attempts=self._policy.attempts,
            reason=last_reason or "part_open_failed",
            response_body=last_response.body if last_response else b"",
        )

    def _open_next(self) -> None:
        if self._index >= len(self._parts):
            return
        asset = self._parts[self._index]
        self._part_bytes = 0
        self._part_hash = hashlib.sha256()
        self._part_resume_attempts = 0
        self._open_part(asset, start_byte=0)
        self._index += 1

    def _resume_part(self, asset: MirrorReleaseAsset, *, reason: str) -> None:
        """Reopen a truncated part from the byte already authenticated.

        The decompressor sees the exact same compressed byte stream: the hash
        and byte count are retained, while the HTTP request carries a Range
        offset.  A bounded resume counter prevents a server that repeatedly
        returns an empty body from turning one release into an unbounded loop.
        """

        if self._part_resume_attempts >= self._policy.attempts:
            raise MirrorTransportError(
                url=asset.url,
                status_code=None,
                attempts=self._part_resume_attempts,
                reason=f"part_stream_resume_exhausted:{reason}",
            )
        self._part_resume_attempts += 1
        self._stats.retries += 1
        if self._response is not None:
            self._response.close()
            self._response = None
        self._response_end_byte = None
        self._open_part(asset, start_byte=self._part_bytes)

    def _advance_part_window(self, asset: MirrorReleaseAsset) -> None:
        """Move to the next bounded range without spending a retry attempt."""

        if self._response is not None:
            self._response.close()
            self._response = None
        self._response_end_byte = None
        self._open_part(asset, start_byte=self._part_bytes)

    def _finish_part(self, asset: MirrorReleaseAsset) -> None:
        actual = self._part_hash.hexdigest()
        if self._part_bytes != asset.bytes_count or actual != asset.sha256:
            raise MirrorAssetIntegrityError(
                name=asset.name,
                expected_bytes=asset.bytes_count,
                actual_bytes=self._part_bytes,
                expected_sha256=asset.sha256,
                actual_sha256=actual,
            )
        if self._response is not None:
            self._response.close()
        self._response = None
        self._response_end_byte = None

    def _read_one(self, size: int) -> bytes:
        if self._response is None:
            self._open_next()
        if self._response is None:
            return b""
        asset = self._parts[self._index - 1]
        asset_remaining = asset.bytes_count - self._part_bytes
        if asset_remaining <= 0:
            self._finish_part(asset)
            return self._read_one(size)
        window_remaining = asset_remaining
        if self._response_end_byte is not None:
            window_remaining = min(
                window_remaining,
                self._response_end_byte - self._part_bytes + 1,
            )
        if window_remaining <= 0:
            self._advance_part_window(asset)
            return self._read_one(size)
        try:
            chunk = self._response.read(min(size, window_remaining))
        except (URLError, TimeoutError, OSError) as exc:
            self._resume_part(asset, reason=f"read_failed:{exc}")
            return self._read_one(size)
        if not chunk:
            self._resume_part(asset, reason="eof_before_expected_bytes")
            return self._read_one(size)
        self._part_bytes += len(chunk)
        self._part_hash.update(chunk)
        return chunk

    def read(self, size: int = -1) -> bytes:
        if self._closed:
            return b""
        if size == 0:
            return b""
        if size < 0:
            chunks: list[bytes] = []
            while self._index < len(self._parts) or self._response is not None:
                chunks.append(self._read_one(_READ_CHUNK))
                if self._response is None and self._index >= len(self._parts):
                    break
            return b"".join(chunks)
        chunks = []
        remaining = size
        while remaining > 0:
            if self._index >= len(self._parts) and self._response is None:
                break
            chunk = self._read_one(remaining)
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
            if self._response is None and self._index >= len(self._parts):
                break
        return b"".join(chunks)

    def readinto(self, buffer: bytearray) -> int:
        data = self.read(len(buffer))
        buffer[: len(data)] = data
        return len(data)


class _ReceiptLedger:
    def __init__(self, archive: MirrorArchive, *, run_id: str, flush_every: int) -> None:
        self._archive = archive
        self._run_id = run_id
        self._flush_every = flush_every
        self._pending: list[bytes] = []
        self._chunk = 0

    def add(self, receipt: MirrorReceipt) -> None:
        self._pending.append(_json_bytes(receipt.to_jsonable()) + b"\n")
        if len(self._pending) >= self._flush_every:
            self.flush()

    def flush(self) -> None:
        if not self._pending:
            return
        locator = f"kr://runs/{self._run_id}/receipts/{self._chunk:08d}.jsonl"
        payload = b"".join(self._pending)
        self._archive.store(
            locator,
            payload,
            observed_at=datetime.now(UTC),
            storage_class="jsonl",
            series_key=f"kr://runs/{self._run_id}/receipts",
            metadata={"schema": "lawvm.kr.mirror_receipt_chunk.v1", "run_id": self._run_id, "chunk": self._chunk, "source_role": "kr.acquisition.receipts"},
        )
        self._pending.clear()
        self._chunk += 1


class _MemberBatchWriter:
    """Bounded farchive bulk writer; each BatchItem retains its own metadata."""

    def __init__(self, archive: MirrorArchive, *, batch_size: int) -> None:
        self._archive = archive
        self._batch_size = batch_size
        self._items: list[BatchItem] = []

    def add(
        self,
        locator: str,
        data: bytes,
        *,
        observed_at: datetime,
        storage_class: str,
        series_key: str,
        metadata: dict[str, object],
    ) -> None:
        self._items.append(
            BatchItem(
                locator=locator,
                data=data,
                observed_at=observed_at,
                storage_class=storage_class,
                series_key=series_key,
                metadata=metadata,
            )
        )
        if len(self._items) >= self._batch_size:
            self.flush()

    def flush(self) -> None:
        if not self._items:
            return
        self._archive.store_batch(cast(list[tuple[str, bytes] | BatchItem], self._items))
        self._items.clear()


def _store_receipt(stats: MirrorStats, ledger: _ReceiptLedger, receipt: MirrorReceipt) -> None:
    stats.receipts += 1
    if receipt.blocking:
        stats.blocking += 1
    ledger.add(receipt)


def _store_error_response(
    archive: MirrorArchive,
    *,
    locator: str,
    response_body: bytes,
    status_code: int | None,
    url: str,
    release_tag: str = "",
) -> str:
    error_locator = f"{locator}/error/{status_code or 'transport'}"
    if archive.get(error_locator) is None and response_body:
        archive.store(
            error_locator,
            response_body,
            observed_at=datetime.now(UTC),
            storage_class="json" if response_body.lstrip().startswith((b"{", b"[")) else "text",
            series_key="kr://runs/errors",
            metadata={
                "schema": "lawvm.kr.mirror_error_response.v1",
                "requested_locator": locator,
                "source_url": url,
                "status_code": status_code,
                "release_tag": release_tag,
                "source_role": "kr.acquisition.error_response",
                "replay_authorized": False,
            },
        )
    return error_locator


def _monotone_observed_at(
    archive: MirrorArchive,
    locator: str,
    source_timestamp: datetime,
) -> datetime:
    """Choose an farchive-safe ingest timestamp for a source observation.

    Legalize publishes immutable cache snapshots with their own historical
    timestamp, but a resumed mirror may encounter an older release after a
    newer release has already confirmed the same locator. Farchive requires
    per-locator observations to be nondecreasing; retain the source timestamp
    in metadata while advancing the observation clock for the persisted span.
    """

    observed_at = max(source_timestamp, datetime.now(UTC))
    state = archive.resolve(locator)
    if state is not None and observed_at <= state.last_confirmed_at:
        observed_at = state.last_confirmed_at + timedelta(milliseconds=1)
    return observed_at


def _storage_class(path: str) -> str:
    suffix = Path(path).suffix.lower()
    return {".xml": "xml", ".json": "json", ".md": "text", ".txt": "text", ".pdf": "pdf", ".png": "png", ".jpg": "jpeg"}.get(suffix, "binary")


def _member_locator(path: str) -> str:
    return f"kr://legalize/cache/{path}"


def _release_status_locator(tag: str) -> str:
    return f"kr://runs/kr-legalize-mirror/releases/{quote(tag, safe='')}/status.json"


def _release_complete(archive: MirrorArchive, release: MirrorRelease, manifest_sha256: str) -> bool:
    raw = archive.get(_release_status_locator(release.tag))
    if raw is None:
        return False
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return False
    return isinstance(payload, dict) and payload.get("status") == MirrorTerminalStatus.COMPLETE.value and payload.get("manifest_sha256") == manifest_sha256


def _store_status(archive: MirrorArchive, *, release: MirrorRelease, manifest: MirrorReleaseManifest, status: MirrorTerminalStatus, stats: MirrorStats, reason: str = "") -> None:
    payload = {
        "schema": "lawvm.kr.legalize_release_status.v1",
        "status": status.value,
        "release_tag": release.tag,
        "manifest_sha256": manifest.sha256,
        "generated_at": manifest.generated_at.isoformat(),
        "last_run_id": stats.run_id,
        "reason": reason,
        "summary": stats.as_summary(),
    }
    status_locator = _release_status_locator(release.tag)
    archive.store(
        status_locator,
        _json_bytes(payload),
        # Status is a mutable run ledger.  Its observation time must advance
        # even when the upstream manifest's publication timestamp is reused
        # across retries; otherwise farchive correctly rejects a same-time
        # digest transition as an impossible history.
        observed_at=_monotone_observed_at(archive, status_locator, datetime.now(UTC)),
        storage_class="json",
        series_key="kr://runs/kr-legalize-mirror/release-status",
        metadata={"schema": "lawvm.kr.legalize_release_status.v1", "release_tag": release.tag, "source_role": MirrorSourceRole.RELEASE_CATALOG.value, "replay_authorized": False},
    )


def _check_free_space(path: Path, *, required_bytes: int) -> None:
    # The canonical Korea archive is intentionally a repository-relative
    # symlink into the large data volume.  Probe the resolved archive target,
    # not the worktree's ``data/`` directory, otherwise a nearly-full root
    # filesystem can incorrectly halt a crawl that still has ample capacity
    # on the canonical volume.
    resolved = path.resolve()
    probe = resolved if resolved.exists() else resolved.parent
    usage = os.statvfs(probe)
    free_bytes = usage.f_bavail * usage.f_frsize
    if free_bytes < required_bytes:
        raise RuntimeError(
            f"kr_mirror_disk_guard: free={free_bytes} required={required_bytes} path={probe}"
        )


def _consume_member(
    archive: MirrorArchive,
    ledger: _ReceiptLedger,
    stats: MirrorStats,
    *,
    release: MirrorRelease,
    manifest: MirrorReleaseManifest,
    member: tarfile.TarInfo,
    extracted: BinaryIO | None,
    max_member_bytes: int,
    seen_paths: set[str],
    blocked_paths: list[str],
    batch_writer: _MemberBatchWriter,
) -> None:
    stats.members_seen += 1
    raw_path = member.name
    try:
        path = _safe_member_path(raw_path)
    except ValueError as exc:
        locator = f"kr://runs/{stats.run_id}/member-error/{hashlib.sha256(raw_path.encode('utf-8', 'replace')).hexdigest()}"
        ledger.add(MirrorReceipt(stats.run_id, "tar_member", locator, MirrorTerminalStatus.UNEXPECTED_MEMBER, member.size, True, release.tag, detail={"reason": str(exc), "member_name": raw_path}))
        stats.receipts += 1
        stats.blocking += 1
        if extracted is not None:
            while extracted.read(_READ_CHUNK):
                pass
        return
    seen_paths.add(path)
    expected = manifest.files.get(path)
    if extracted is None:
        locator = _member_locator(path)
        ledger.add(MirrorReceipt(stats.run_id, "tar_member", locator, MirrorTerminalStatus.INCOMPLETE, member.size, True, release.tag, detail={"reason": "tar_member_has_no_file_body", "path": path}))
        stats.receipts += 1
        stats.blocking += 1
        return
    sink = bytearray() if member.size <= max_member_bytes else None
    hasher = hashlib.sha256()
    total = 0
    while True:
        chunk = extracted.read(_READ_CHUNK)
        if not chunk:
            break
        total += len(chunk)
        hasher.update(chunk)
        if sink is not None:
            sink.extend(chunk)
    actual = hasher.hexdigest()
    locator = _member_locator(path)
    if member.size > max_member_bytes:
        stats.members_skipped += 1
        blocked_paths.append(path)
        _store_receipt(stats, ledger, MirrorReceipt(stats.run_id, "tar_member", locator, MirrorTerminalStatus.MEMBER_TOO_LARGE, total, True, release.tag, detail={"path": path, "max_member_bytes": max_member_bytes, "expected_bytes": expected.bytes_count if expected else None, "actual_sha256": actual}))
        return
    data = bytes(sink or b"")
    if expected is None:
        error_locator = f"kr://legalize/cache/unexpected/{quote(release.tag, safe='')}/{hashlib.sha256(path.encode('utf-8')).hexdigest()}"
        batch_writer.add(error_locator, data, observed_at=_monotone_observed_at(archive, error_locator, manifest.generated_at), storage_class=_storage_class(path), series_key="kr://legalize/cache/errors", metadata={"schema": "lawvm.kr.legalize.cache_member_error.v1", "release_tag": release.tag, "path": path, "source_role": MirrorSourceRole.CACHE_MEMBER_ERROR.value, "replay_authorized": False, "actual_sha256": actual, "bytes": total})
        stats.members_stored += 1
        stats.bytes_stored += total
        _store_receipt(stats, ledger, MirrorReceipt(stats.run_id, "tar_member", error_locator, MirrorTerminalStatus.UNEXPECTED_MEMBER, total, False, release.tag, detail={"path": path, "actual_sha256": actual}))
        return
    if expected.bytes_count != total or expected.sha256 != actual:
        error_locator = f"kr://legalize/cache/error/{quote(release.tag, safe='')}/{hashlib.sha256(path.encode('utf-8')).hexdigest()}"
        batch_writer.add(error_locator, data, observed_at=_monotone_observed_at(archive, error_locator, manifest.generated_at), storage_class=_storage_class(path), series_key="kr://legalize/cache/errors", metadata={"schema": "lawvm.kr.legalize.cache_member_error.v1", "release_tag": release.tag, "path": path, "source_role": MirrorSourceRole.CACHE_MEMBER_ERROR.value, "replay_authorized": False, "expected_sha256": expected.sha256, "actual_sha256": actual, "expected_bytes": expected.bytes_count, "actual_bytes": total})
        stats.members_stored += 1
        stats.bytes_stored += total
        _store_receipt(stats, ledger, MirrorReceipt(stats.run_id, "tar_member", error_locator, MirrorTerminalStatus.INTEGRITY_ERROR, total, True, release.tag, detail={"path": path, "expected_sha256": expected.sha256, "actual_sha256": actual, "expected_bytes": expected.bytes_count, "actual_bytes": total}))
        return
    metadata: dict[str, object] = {"schema": "lawvm.kr.legalize.cache_member.v1", "release_tag": release.tag, "release_published_at": release.published_at, "manifest_sha256": manifest.sha256, "path": path, "expected_sha256": expected.sha256, "raw_sha256": actual, "bytes": total, "source_role": MirrorSourceRole.CACHE_MEMBER.value, "authority": "source_only", "replay_authorized": False, "retrieved_at": datetime.now(UTC).isoformat()}
    state = archive.resolve(locator)
    observed_at = _monotone_observed_at(archive, locator, manifest.generated_at)
    if state is not None and state.digest == actual:
        archive.observe(locator, actual, observed_at=observed_at, series_key="kr://legalize/cache", metadata=metadata)
        stats.members_cached += 1
        status = MirrorTerminalStatus.CACHED
    else:
        batch_writer.add(locator, data, observed_at=observed_at, storage_class=_storage_class(path), series_key="kr://legalize/cache", metadata=metadata)
        stats.members_stored += 1
        stats.bytes_stored += total
        status = MirrorTerminalStatus.STORED
    _store_receipt(stats, ledger, MirrorReceipt(stats.run_id, "tar_member", locator, status, total, False, release.tag, detail={"path": path, "raw_sha256": actual}))


def _stream_tar_release(
    archive: MirrorArchive,
    ledger: _ReceiptLedger,
    stats: MirrorStats,
    *,
    release: MirrorRelease,
    manifest: MirrorReleaseManifest,
    transport: MirrorStreamTransport,
    policy: MirrorRetryPolicy,
    max_member_bytes: int,
    sleep_fn: Callable[[float], None],
    batch_writer: _MemberBatchWriter,
) -> None:
    expected_paths: set[str] = set(manifest.files)
    seen_paths: set[str] = set()
    blocked_paths: list[str] = []
    parts = release.parts()
    if len(parts) != len(manifest.parts):
        raise ValueError(f"release_part_count_mismatch:{release.tag}")
    for actual, expected in zip(parts, manifest.parts, strict=True):
        if actual.name != expected.path or actual.bytes_count != expected.bytes_count or actual.sha256 != expected.sha256:
            raise ValueError(f"release_part_metadata_mismatch:{release.tag}:{actual.name}")
    with _ConcatenatedPartStream(transport, parts, policy=policy, stats=stats, sleep_fn=sleep_fn) as compressed:
        with zstd.ZstdDecompressor().stream_reader(cast(BinaryIO, compressed), read_size=_READ_CHUNK) as decompressed:
            with tarfile.open(fileobj=decompressed, mode="r|") as tar:
                while True:
                    member = tar.next()
                    if member is None:
                        break
                    if member.isdir():
                        continue
                    if member.issym() or member.islnk():
                        extracted = cast(BinaryIO | None, tar.extractfile(member))
                        _consume_member(archive, ledger, stats, release=release, manifest=manifest, member=member, extracted=extracted, max_member_bytes=max_member_bytes, seen_paths=seen_paths, blocked_paths=blocked_paths, batch_writer=batch_writer)
                        continue
                    extracted = cast(BinaryIO | None, tar.extractfile(member))
                    _consume_member(archive, ledger, stats, release=release, manifest=manifest, member=member, extracted=extracted, max_member_bytes=max_member_bytes, seen_paths=seen_paths, blocked_paths=blocked_paths, batch_writer=batch_writer)
    # The manifest is the source census.  A clean tar stream must account for
    # every manifest path; only a bounded witness list is needed for triage.
    if seen_paths != expected_paths:
        missing = sorted(expected_paths - seen_paths)
        raise ValueError(
            f"release_manifest_members_missing:{release.tag}:seen={len(seen_paths)}:"
            f"expected={len(expected_paths)}:first_missing={missing[:8]}"
        )
    if blocked_paths:
        raise MirrorMemberTooLargeError(
            release_tag=release.tag,
            paths=blocked_paths,
            max_member_bytes=max_member_bytes,
        )


def _release_catalog_payload(releases: Sequence[MirrorRelease]) -> bytes:
    return _json_bytes({"schema": "lawvm.kr.legalize.release_catalog.v1", "releases": [{"tag": r.tag, "published_at": r.published_at, "api_url": r.api_url, "assets": [{"name": a.name, "url": a.url, "bytes": a.bytes_count, "sha256": a.sha256} for a in r.assets]} for r in releases]})


def discover_releases(
    archive: MirrorArchive,
    transport: MirrorStreamTransport,
    *,
    options: MirrorOptions,
    stats: MirrorStats,
    ledger: _ReceiptLedger,
) -> tuple[MirrorRelease, ...]:
    all_releases: list[MirrorRelease] = []
    for page in range(1, options.max_release_pages + 1):
        query = urlencode({"per_page": str(options.page_size), "page": str(page)})
        url = f"{_GITHUB_RELEASES}?{query}"
        try:
            body = _request_bytes(transport, url, policy=options.retry, stats=stats, sleep_fn=options.sleep_fn)
        except MirrorTransportError as exc:
            locator = f"kr://legalize/releases/catalog/page/{page}"
            error_locator = _store_error_response(archive, locator=locator, response_body=exc.response_body, status_code=exc.status_code, url=url)
            _store_receipt(stats, ledger, MirrorReceipt(stats.run_id, "release_catalog", locator, MirrorTerminalStatus.RATE_LIMITED if exc.status_code == 429 else MirrorTerminalStatus.TRANSPORT_ERROR, len(exc.response_body), True, url=url, status_code=exc.status_code, detail={"error_locator": error_locator, "reason": exc.reason, "attempts": exc.attempts}))
            stats.stopped_reason = "release_catalog_unavailable"
            return tuple(all_releases)
        locator = f"kr://legalize/releases/catalog/page/{page}"
        archive.store(locator, body, observed_at=datetime.now(UTC), storage_class="json", series_key="kr://legalize/releases/catalog", metadata={"schema": "lawvm.kr.legalize.release_catalog_page.v1", "page": page, "source_role": MirrorSourceRole.RELEASE_CATALOG.value, "raw_sha256": hashlib.sha256(body).hexdigest(), "replay_authorized": False})
        try:
            page_releases = _parse_release(body, api_url=url)
        except ValueError as exc:
            _store_receipt(stats, ledger, MirrorReceipt(stats.run_id, "release_catalog", locator, MirrorTerminalStatus.INCOMPLETE, len(body), True, url=url, detail={"reason": str(exc)}))
            stats.diagnostics += 1
            return tuple(all_releases)
        all_releases.extend(page_releases)
        if len(page_releases) < options.page_size:
            break
    deduped = {release.tag: release for release in all_releases}
    releases = tuple(sorted(deduped.values(), key=lambda release: (release.published_at, release.tag)))
    archive.store("kr://legalize/releases/catalog.json", _release_catalog_payload(releases), observed_at=datetime.now(UTC), storage_class="json", series_key="kr://legalize/releases/catalog", metadata={"schema": "lawvm.kr.legalize.release_catalog.v1", "release_count": len(releases), "source_role": MirrorSourceRole.RELEASE_CATALOG.value, "replay_authorized": False})
    _store_receipt(stats, ledger, MirrorReceipt(stats.run_id, "release_catalog", "kr://legalize/releases/catalog.json", MirrorTerminalStatus.STORED, len(releases), False, detail={"release_count": len(releases)}))
    return releases


def ingest_release(
    archive: MirrorArchive,
    transport: MirrorStreamTransport,
    *,
    release: MirrorRelease,
    options: MirrorOptions,
    stats: MirrorStats,
    ledger: _ReceiptLedger,
) -> None:
    manifest_asset = release.asset("manifest.json")
    if manifest_asset is None:
        _store_receipt(stats, ledger, MirrorReceipt(stats.run_id, "release_manifest", f"kr://legalize/releases/{release.tag}/manifest.json", MirrorTerminalStatus.INCOMPLETE, 0, True, release.tag, detail={"reason": "manifest_json_asset_missing"}))
        return
    if _release_complete(archive, release, manifest_asset.sha256):
        stats.releases_skipped += 1
        _store_receipt(stats, ledger, MirrorReceipt(stats.run_id, "release", _release_status_locator(release.tag), MirrorTerminalStatus.SKIPPED, 0, False, release.tag, detail={"reason": "release_already_complete", "manifest_sha256": manifest_asset.sha256}))
        return
    manifest_url = manifest_asset.url
    try:
        manifest_bytes = _request_bytes(transport, manifest_url, policy=options.retry, stats=stats, sleep_fn=options.sleep_fn)
        manifest = _parse_release_manifest(manifest_bytes, release=release)
    except (MirrorTransportError, ValueError) as exc:
        status = MirrorTerminalStatus.RATE_LIMITED if isinstance(exc, MirrorTransportError) and exc.status_code == 429 else MirrorTerminalStatus.INCOMPLETE
        body = exc.response_body if isinstance(exc, MirrorTransportError) else b""
        error_locator = _store_error_response(archive, locator=f"kr://legalize/releases/{release.tag}/manifest.json", response_body=body, status_code=exc.status_code if isinstance(exc, MirrorTransportError) else None, url=manifest_url, release_tag=release.tag)
        _store_receipt(stats, ledger, MirrorReceipt(stats.run_id, "release_manifest", f"kr://legalize/releases/{release.tag}/manifest.json", status, len(body), True, release.tag, manifest_url, exc.status_code if isinstance(exc, MirrorTransportError) else None, {"error_locator": error_locator, "reason": str(exc)}))
        return
    manifest_locator = f"kr://legalize/releases/{release.tag}/manifest.json"
    archive.store(manifest_locator, manifest_bytes, observed_at=_monotone_observed_at(archive, manifest_locator, manifest.generated_at), storage_class="json", series_key="kr://legalize/releases/manifest", metadata={"schema": "lawvm.kr.legalize.cache_release_manifest.v1", "release_tag": release.tag, "manifest_sha256": manifest.sha256, "generated_at": manifest.generated_at.isoformat(), "source_role": MirrorSourceRole.RELEASE_MANIFEST.value, "authority": "source_only", "replay_authorized": False})
    _store_receipt(stats, ledger, MirrorReceipt(stats.run_id, "release_manifest", manifest_locator, MirrorTerminalStatus.STORED, len(manifest_bytes), False, release.tag, manifest_url, detail={"manifest_sha256": manifest.sha256, "generated_at": manifest.generated_at.isoformat(), "file_count": len(manifest.files)}))
    try:
        _check_free_space(
            options.db_path,
            required_bytes=max(options.min_free_bytes, int(manifest.total_bytes * 1.2)),
        )
    except RuntimeError as exc:
        _store_receipt(stats, ledger, MirrorReceipt(stats.run_id, "release", _release_status_locator(release.tag), MirrorTerminalStatus.INCOMPLETE, 0, True, release.tag, detail={"reason": str(exc), "manifest_total_bytes": manifest.total_bytes}))
        _store_status(archive, release=release, manifest=manifest, status=MirrorTerminalStatus.INCOMPLETE, stats=stats, reason=str(exc))
        return
    stats.last_release = release.tag
    batch_writer = _MemberBatchWriter(archive, batch_size=options.batch_size)
    for attempt in range(options.retry.attempts):
        before = stats.members_seen
        try:
            _stream_tar_release(archive, ledger, stats, release=release, manifest=manifest, transport=transport, policy=options.retry, max_member_bytes=options.max_member_bytes, sleep_fn=options.sleep_fn, batch_writer=batch_writer)
            batch_writer.flush()
            _store_status(archive, release=release, manifest=manifest, status=MirrorTerminalStatus.COMPLETE, stats=stats)
            stats.releases_completed += 1
            _store_receipt(stats, ledger, MirrorReceipt(stats.run_id, "release", _release_status_locator(release.tag), MirrorTerminalStatus.COMPLETE, stats.members_seen - before, False, release.tag, detail={"manifest_sha256": manifest.sha256, "attempt": attempt + 1}))
            return
        except MirrorMemberTooLargeError as exc:
            batch_writer.flush()
            _store_status(
                archive,
                release=release,
                manifest=manifest,
                status=MirrorTerminalStatus.INCOMPLETE,
                stats=stats,
                reason=f"{exc}; rule=kr.mirror.member_size_cap.v1",
            )
            return
        except (MirrorTransportError, MirrorAssetIntegrityError, zstd.ZstdError, tarfile.TarError, EOFError, ValueError) as exc:
            batch_writer.flush()
            stats.retries += 1
            retry_limit = options.retry.attempts
            if isinstance(exc, MirrorAssetIntegrityError):
                retry_limit = min(retry_limit, _MAX_ASSET_INTEGRITY_ATTEMPTS)
            if attempt + 1 >= retry_limit:
                _store_receipt(stats, ledger, MirrorReceipt(stats.run_id, "release", _release_status_locator(release.tag), MirrorTerminalStatus.INCOMPLETE, 0, True, release.tag, detail={"reason": str(exc), "attempt": attempt + 1, "retry_limit": retry_limit, "retry_limit_rule": "kr.mirror.asset_integrity_retry_cap.v1" if isinstance(exc, MirrorAssetIntegrityError) else "configured_retry_attempts"}))
                _store_status(archive, release=release, manifest=manifest, status=MirrorTerminalStatus.INCOMPLETE, stats=stats, reason=str(exc))
                return
            if options.progress:
                print(f"kr-mirror retry release={release.tag} attempt={attempt + 2}/{retry_limit} reason={type(exc).__name__}: {exc}", flush=True)
            options.sleep_fn(_retry_delay_seconds(None, attempt=attempt, policy=options.retry))
    stats.stopped_reason = "release_ingest_exhausted"


def _proxy_candidate_ids(value: object) -> tuple[str, ...]:
    """Extract provider identifiers as observations; no identifier grants replay."""

    found: list[str] = []
    wanted = {"id", "mst", "lid", "법령id", "법령일련번호", "법령mst", "법령lid"}
    def walk(node: object) -> None:
        if isinstance(node, dict):
            for key, child in node.items():
                if str(key).lower() in wanted and isinstance(child, (str, int)) and str(child):
                    text = str(child)
                    if text not in found:
                        found.append(text)
                walk(child)
        elif isinstance(node, list):
            for child in node:
                walk(child)
    walk(value)
    return tuple(found)


def acquire_proxy_queries(
    archive: MirrorArchive,
    transport: MirrorStreamTransport,
    *,
    queries: Sequence[str],
    base_url: str,
    options: MirrorOptions,
    stats: MirrorStats,
    ledger: _ReceiptLedger,
) -> None:
    for query in queries:
        search_url = f"{base_url.rstrip('/')}/v1/korean-law/search?{urlencode({'target': 'law', 'query': query})}"
        search_locator = f"kr://k-skill/search/{hashlib.sha256(search_url.encode('utf-8')).hexdigest()}"
        try:
            body = _request_bytes(transport, search_url, policy=options.retry, stats=stats, sleep_fn=options.sleep_fn)
        except MirrorTransportError as exc:
            error_locator = _store_error_response(archive, locator=search_locator, response_body=exc.response_body, status_code=exc.status_code, url=search_url)
            _store_receipt(stats, ledger, MirrorReceipt(stats.run_id, "proxy_search", search_locator, MirrorTerminalStatus.RATE_LIMITED if exc.status_code == 429 else MirrorTerminalStatus.TRANSPORT_ERROR, len(exc.response_body), False, url=search_url, status_code=exc.status_code, detail={"query": query, "error_locator": error_locator, "reason": exc.reason}))
            continue
        archive.store(search_locator, body, observed_at=datetime.now(UTC), storage_class="json", series_key="kr://k-skill/search", metadata={"schema": "lawvm.kr.k_skill.proxy_search.v1", "query": query, "source_role": MirrorSourceRole.PROXY_SEARCH.value, "authority": "source_only", "replay_authorized": False, "raw_sha256": hashlib.sha256(body).hexdigest()})
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            _store_receipt(stats, ledger, MirrorReceipt(stats.run_id, "proxy_search", search_locator, MirrorTerminalStatus.INCOMPLETE, len(body), False, url=search_url, detail={"query": query, "reason": str(exc)}))
            stats.diagnostics += 1
            continue
        _store_receipt(stats, ledger, MirrorReceipt(stats.run_id, "proxy_search", search_locator, MirrorTerminalStatus.STORED, len(body), False, url=search_url, detail={"query": query, "candidate_count": len(_proxy_candidate_ids(payload))}))
        for identifier in _proxy_candidate_ids(payload)[: options.proxy_max_details]:
            detail_url = f"{base_url.rstrip('/')}/v1/korean-law/detail?{urlencode({'target': 'law', 'ID': identifier})}"
            detail_locator = f"kr://k-skill/detail/{quote(identifier, safe='')}/{hashlib.sha256(detail_url.encode('utf-8')).hexdigest()}"
            try:
                detail_body = _request_bytes(transport, detail_url, policy=options.retry, stats=stats, sleep_fn=options.sleep_fn)
            except MirrorTransportError as exc:
                error_locator = _store_error_response(archive, locator=detail_locator, response_body=exc.response_body, status_code=exc.status_code, url=detail_url)
                _store_receipt(stats, ledger, MirrorReceipt(stats.run_id, "proxy_detail", detail_locator, MirrorTerminalStatus.RATE_LIMITED if exc.status_code == 429 else MirrorTerminalStatus.TRANSPORT_ERROR, len(exc.response_body), False, url=detail_url, status_code=exc.status_code, detail={"query": query, "identifier": identifier, "error_locator": error_locator, "reason": exc.reason}))
                continue
            archive.store(detail_locator, detail_body, observed_at=datetime.now(UTC), storage_class="json", series_key="kr://k-skill/detail", metadata={"schema": "lawvm.kr.k_skill.proxy_detail.v1", "query": query, "identifier": identifier, "source_role": MirrorSourceRole.PROXY_DETAIL.value, "authority": "source_only", "replay_authorized": False, "raw_sha256": hashlib.sha256(detail_body).hexdigest()})
            _store_receipt(stats, ledger, MirrorReceipt(stats.run_id, "proxy_detail", detail_locator, MirrorTerminalStatus.STORED, len(detail_body), False, url=detail_url, detail={"query": query, "identifier": identifier}))


def mirror_once(
    archive: MirrorArchive,
    *,
    options: MirrorOptions,
    transport: MirrorStreamTransport | None = None,
) -> MirrorStats:
    """Run one oldest-first release pass plus optional bounded proxy queries."""

    run_id = options.run_id or f"kr-mirror-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}-{uuid.uuid4().hex[:8]}"
    stats = MirrorStats(run_id=run_id)
    ledger = _ReceiptLedger(archive, run_id=run_id, flush_every=options.receipt_flush_every)
    http = transport or UrllibMirrorTransport()
    try:
        releases = (
            discover_releases(archive, http, options=options, stats=stats, ledger=ledger)
            if options.all_releases or options.release_tags
            else tuple()
        )
        if options.release_tags:
            selected = {tag for tag in options.release_tags}
            releases = tuple(release for release in releases if release.tag in selected)
        stats.releases_seen = len(releases)
        for release in releases:
            ingest_release(archive, http, release=release, options=options, stats=stats, ledger=ledger)
        if options.proxy_queries:
            acquire_proxy_queries(archive, http, queries=options.proxy_queries, base_url=options.proxy_base_url, options=options, stats=stats, ledger=ledger)
    finally:
        ledger.flush()
        archive.store(
            f"kr://runs/{run_id}/manifest.json",
            _json_bytes({"schema": "lawvm.kr.mirror_run.v1", "authority": "source_only", "replay_authorized": False, "summary": stats.as_summary()}),
            observed_at=datetime.now(UTC),
            storage_class="json",
            series_key="kr://runs/kr-mirror/manifest",
            metadata={"schema": "lawvm.kr.mirror_run.v1", "run_id": run_id, "source_role": "kr.acquisition.run_manifest", "replay_authorized": False},
        )
    return stats


def _parse_args() -> object:
    import argparse

    parser = argparse.ArgumentParser(description="stream Legalize-KR cache releases and hosted proxy responses into farchive")
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--release-tag", action="append", default=[])
    parser.add_argument("--no-all-releases", action="store_true")
    parser.add_argument("--max-release-pages", type=int, default=10)
    parser.add_argument("--retry-attempts", type=int, default=30)
    parser.add_argument("--max-retry-sleep-seconds", type=float, default=900.0)
    parser.add_argument("--timeout", type=float, default=120.0)
    parser.add_argument("--max-member-bytes", type=int, default=_DEFAULT_MAX_MEMBER_BYTES)
    parser.add_argument("--min-free-gib", type=float, default=200.0)
    parser.add_argument("--proxy-query", action="append", default=[])
    parser.add_argument("--proxy-base-url", default=_KSKILL_PROXY)
    parser.add_argument("--proxy-max-details", type=int, default=20)
    parser.add_argument("--receipt-flush-every", type=int, default=1000)
    parser.add_argument("--batch-size", type=int, default=512)
    parser.add_argument("--compression-level", type=int, default=1)
    parser.add_argument("--run-id", default="")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--progress", action="store_true")
    parser.add_argument("--follow", action="store_true", help="poll the release catalogue forever after each pass")
    parser.add_argument("--poll-seconds", type=float, default=1800.0)
    return parser.parse_args()


def main(args: object | None = None) -> None:
    from farchive import Farchive
    from farchive import CompressionPolicy
    from lawvm.corpus_store import validate_farchive_create_path

    from argparse import Namespace

    parsed = cast(Namespace, args or _parse_args())
    db_path = Path(cast(str, parsed.db))
    validate_farchive_create_path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    options = MirrorOptions(
        db_path=db_path,
        release_tags=tuple(cast(list[str], parsed.release_tag)),
        all_releases=not bool(parsed.no_all_releases),
        max_release_pages=int(parsed.max_release_pages),
        retry=MirrorRetryPolicy(attempts=int(parsed.retry_attempts), max_sleep_seconds=float(parsed.max_retry_sleep_seconds), timeout_seconds=float(parsed.timeout)),
        max_member_bytes=int(parsed.max_member_bytes),
        min_free_bytes=int(float(parsed.min_free_gib) * _GIB),
        proxy_queries=tuple(cast(list[str], parsed.proxy_query)),
        proxy_base_url=str(parsed.proxy_base_url),
        proxy_max_details=int(parsed.proxy_max_details),
        receipt_flush_every=int(parsed.receipt_flush_every),
        batch_size=int(parsed.batch_size),
        compression_level=int(parsed.compression_level),
        run_id=str(parsed.run_id),
        progress=bool(parsed.progress),
    )
    follow = bool(parsed.follow)
    poll_seconds = float(parsed.poll_seconds)
    if poll_seconds < 60.0:
        raise SystemExit("--poll-seconds must be at least 60")
    while True:
        archive = Farchive(
            db_path,
            compression=CompressionPolicy(compression_level=options.compression_level),
            readonly=False,
        )
        try:
            stats = mirror_once(archive, options=options)
        finally:
            archive.close()
        if bool(parsed.json):
            print(json.dumps(stats.as_summary(), ensure_ascii=False, sort_keys=True), flush=True)
        else:
            print(" ".join(f"{key}={value}" for key, value in stats.as_summary().items()), flush=True)
        if stats.blocking and not follow:
            raise SystemExit(1)
        if not follow:
            return
        options.sleep_fn(poll_seconds)


__all__ = [
    "MirrorExpectedFile",
    "MirrorOptions",
    "MirrorReceipt",
    "MirrorRelease",
    "MirrorReleaseAsset",
    "MirrorReleaseManifest",
    "MirrorMemberTooLargeError",
    "MirrorRetryPolicy",
    "MirrorStats",
    "MirrorTerminalStatus",
    "UrllibMirrorTransport",
    "acquire_proxy_queries",
    "discover_releases",
    "ingest_release",
    "mirror_once",
]
