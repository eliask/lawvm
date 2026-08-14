"""Bounded Legalize-KR source/history acquisition.

Legalize-KR publishes a Markdown projection of raw Law Center responses and a
public Git history.  This adapter keeps that projection on the source/evidence
plane: it records the upstream path, commit/ref, bytes and front-matter
identity, but never treats a Git SHA or Markdown diff as legal replay
authority.  The raw-cache release can be consumed by a future companion
adapter; this small path is intentionally usable without a Korean account and
is bounded to one law plus an explicit history limit.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

from lawvm.core.frozen_values import freeze_mapping
from lawvm.korea.acquisition import KoreanArchive, KoreanHttpResponse, KoreanTransport


_GITHUB_API_COMMITS = "https://api.github.com/repos/legalize-kr/legalize-kr/commits"
_GITHUB_API_RELEASE = "https://api.github.com/repos/legalize-kr/legalize-pipeline/releases/tags"
_GITHUB_RAW_ROOT = "https://raw.githubusercontent.com/legalize-kr/legalize-kr"
_MAX_HISTORY_LIMIT = 20
_HASH_PREFIX = "sha256:"


class LegalizeTerminalStatus(StrEnum):
    """Terminal status for a bounded Legalize acquisition unit."""

    AVAILABLE = "available"
    AUTHENTICATION_BLOCKED = "authentication_blocked"
    UNAVAILABLE = "unavailable"
    RATE_LIMITED = "rate_limited"
    INCOMPLETE = "incomplete"
    STALE = "stale"
    UNVERIFIED = "unverified"


class LegalizeSourceRole(StrEnum):
    """Source/evidence roles; neither role grants replay authority."""

    MARKDOWN_PROJECTION = "kr.legalize.markdown_projection"
    HISTORY_INDEX = "kr.legalize.history_index"
    RELEASE_MANIFEST = "kr.legalize.cache_release_manifest"


@dataclass(frozen=True, slots=True)
class LegalizeAssetDigest:
    """Published release-asset digest; the asset itself need not be downloaded."""

    name: str
    bytes_count: int
    sha256: str

    def __post_init__(self) -> None:
        if not self.name or self.bytes_count < 0 or not re.fullmatch(r"sha256:[0-9a-f]{64}", self.sha256):
            raise ValueError("LegalizeAssetDigest fields are invalid")

    def to_jsonable(self) -> dict[str, object]:
        return {"name": self.name, "bytes": self.bytes_count, "sha256": self.sha256}


@dataclass(frozen=True, slots=True)
class LegalizeCacheReleaseManifest:
    """Pinned release metadata plus the small public manifest.md witness."""

    release_tag: str
    published_at: str
    manifest_url: str
    manifest_sha256: str
    generated_at: str
    assets: tuple[LegalizeAssetDigest, ...]

    def __post_init__(self) -> None:
        if not self.release_tag or not self.manifest_url or not self.generated_at:
            raise ValueError("LegalizeCacheReleaseManifest identity fields are required")
        if not re.fullmatch(r"[0-9a-f]{64}", self.manifest_sha256):
            raise ValueError("manifest_sha256 must be hexadecimal SHA-256 text")

    def to_jsonable(self) -> dict[str, object]:
        return {
            "release_tag": self.release_tag,
            "published_at": self.published_at,
            "manifest_url": self.manifest_url,
            "manifest_sha256": self.manifest_sha256,
            "generated_at": self.generated_at,
            "assets": [asset.to_jsonable() for asset in self.assets],
        }


@dataclass(frozen=True, slots=True)
class LegalizeLawIdentity:
    """Identity fields read from one Legalize front-matter witness."""

    title: str
    law_id: str
    mst: str
    law_type: str
    promulgation_date: str
    promulgation_number: str
    effective_date: str
    status: str
    source_url: str

    def __post_init__(self) -> None:
        if not self.title or not self.law_id or not self.mst:
            raise ValueError("LegalizeLawIdentity requires title, law_id, and mst")

    def to_jsonable(self) -> dict[str, str]:
        return {
            "title": self.title,
            "law_id": self.law_id,
            "mst": self.mst,
            "law_type": self.law_type,
            "promulgation_date": self.promulgation_date,
            "promulgation_number": self.promulgation_number,
            "effective_date": self.effective_date,
            "status": self.status,
            "source_url": self.source_url,
        }


@dataclass(frozen=True, slots=True)
class LegalizeCommit:
    """One Git history entry; SHA is a retrieval locator, never identity."""

    revision_ref: str
    committed_at: str
    message: str
    path: str

    def __post_init__(self) -> None:
        if not re.fullmatch(r"[0-9a-f]{40}", self.revision_ref):
            raise ValueError("revision_ref must be a 40-character Git SHA locator")
        if not self.path or not self.message:
            raise ValueError("LegalizeCommit path and message are required")

    def to_jsonable(self) -> dict[str, str]:
        return {
            "revision_ref": self.revision_ref,
            "committed_at": self.committed_at,
            "message": self.message,
            "path": self.path,
        }


@dataclass(frozen=True, slots=True)
class LegalizeSnapshot:
    """One immutable Markdown response and its source identity witness."""

    path: str
    retrieval_ref: str
    locator: str
    raw_sha256: str
    bytes_count: int
    identity: LegalizeLawIdentity
    source_role: LegalizeSourceRole = LegalizeSourceRole.MARKDOWN_PROJECTION

    def __post_init__(self) -> None:
        if not self.path or not self.retrieval_ref or not self.locator:
            raise ValueError("LegalizeSnapshot locator fields are required")
        if not re.fullmatch(r"[0-9a-f]{64}", self.raw_sha256):
            raise ValueError("raw_sha256 must be hexadecimal SHA-256 text")
        if self.bytes_count < 1:
            raise ValueError("LegalizeSnapshot bytes_count must be positive")

    def to_jsonable(self) -> dict[str, object]:
        return {
            "path": self.path,
            "retrieval_ref": self.retrieval_ref,
            "locator": self.locator,
            "raw_sha256": self.raw_sha256,
            "bytes": self.bytes_count,
            "identity": self.identity.to_jsonable(),
            "source_role": self.source_role.value,
        }


@dataclass(frozen=True, slots=True)
class LegalizeAcquisitionReceipt:
    """Terminal accounting row for one API/raw request."""

    run_id: str
    request_kind: str
    locator: str
    url: str
    status: LegalizeTerminalStatus
    status_code: int | None
    bytes_count: int
    blocking: bool
    detail: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.run_id or not self.request_kind or not self.locator:
            raise ValueError("LegalizeAcquisitionReceipt identity fields are required")
        if self.bytes_count < 0:
            raise ValueError("LegalizeAcquisitionReceipt.bytes_count must be non-negative")
        object.__setattr__(self, "detail", freeze_mapping(self.detail))

    def to_jsonable(self) -> dict[str, object]:
        return {
            "run_id": self.run_id,
            "request_kind": self.request_kind,
            "locator": self.locator,
            "url": self.url,
            "status": self.status.value,
            "status_code": self.status_code,
            "bytes": self.bytes_count,
            "blocking": self.blocking,
            "detail": dict(self.detail),
        }


@dataclass(frozen=True, slots=True)
class LegalizeAcquisitionDiagnostic:
    rule_id: str
    phase: str
    reason: str
    locator: str
    url: str = ""
    status_code: int | None = None
    blocking: bool = False
    metadata: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.rule_id or not self.reason or not self.locator:
            raise ValueError("LegalizeAcquisitionDiagnostic fields are required")
        object.__setattr__(self, "metadata", freeze_mapping(self.metadata))

    def to_jsonable(self) -> dict[str, object]:
        return {
            "rule_id": self.rule_id,
            "phase": self.phase,
            "reason": self.reason,
            "locator": self.locator,
            "url": self.url,
            "status_code": self.status_code,
            "blocking": self.blocking,
            "metadata": dict(self.metadata),
        }


@dataclass
class LegalizeAcquisitionResult:
    run_id: str
    path: str
    receipts: list[LegalizeAcquisitionReceipt] = field(default_factory=list)
    diagnostics: list[LegalizeAcquisitionDiagnostic] = field(default_factory=list)
    snapshots: list[LegalizeSnapshot] = field(default_factory=list)
    commits: list[LegalizeCommit] = field(default_factory=list)
    requests: int = 0
    stored: int = 0
    cached: int = 0
    bytes_stored: int = 0
    release_manifest: LegalizeCacheReleaseManifest | None = None

    @property
    def blocking(self) -> bool:
        return any(row.blocking for row in self.receipts) or any(row.blocking for row in self.diagnostics)

    def as_summary(self) -> dict[str, object]:
        return {
            "run_id": self.run_id,
            "path": self.path,
            "requests": self.requests,
            "stored": self.stored,
            "cached": self.cached,
            "bytes_stored": self.bytes_stored,
            "receipts": len(self.receipts),
            "diagnostics": len(self.diagnostics),
            "snapshots": len(self.snapshots),
            "commits": len(self.commits),
            "blocking": self.blocking,
            "currentness": "not_computed",
            "cache_release_tag": self.release_manifest.release_tag if self.release_manifest else "",
        }


def legalize_path(law_name: str, instrument_name: str = "법률") -> str:
    """Apply the repository's documented path convention explicitly."""

    normalized_name = law_name.replace(" ", "")
    if not normalized_name or not instrument_name:
        raise ValueError("law_name and instrument_name must be non-empty")
    return f"kr/{normalized_name}/{instrument_name}.md"


def _raw_url(path: str, retrieval_ref: str) -> str:
    return f"{_GITHUB_RAW_ROOT}/{quote(retrieval_ref, safe='')}/{quote(path, safe='/')}"


def _api_url(path: str, history_limit: int) -> str:
    query = urlencode({"path": path, "per_page": str(history_limit), "page": "1"})
    return f"{_GITHUB_API_COMMITS}?{query}"


def _release_api_url(tag: str) -> str:
    return f"{_GITHUB_API_RELEASE}/{quote(tag, safe='')}"


def _locator(kind: str, url: str) -> str:
    return f"kr://legalize/{kind}/{hashlib.sha256(url.encode('utf-8')).hexdigest()[:24]}"


def _error_locator(locator: str, status_code: int) -> str:
    return f"{locator}/error/{status_code or 'transport'}"


def _parse_frontmatter(text: str) -> LegalizeLawIdentity:
    if not text.startswith("---\n"):
        raise ValueError("frontmatter_missing")
    end = text.find("\n---", 4)
    if end < 0:
        raise ValueError("frontmatter_unterminated")
    block = text[4:end]

    def field(name: str) -> str:
        match = re.search(rf"(?m)^{re.escape(name)}:\s*(.+?)\s*$", block)
        if match is None:
            return ""
        value = match.group(1).strip().strip("'\"")
        return value

    identity = LegalizeLawIdentity(
        title=field("제목"),
        law_id=field("법령ID"),
        mst=field("법령MST"),
        law_type=field("법령구분"),
        promulgation_date=field("공포일자"),
        promulgation_number=field("공포번호"),
        effective_date=field("시행일자"),
        status=field("상태"),
        source_url=field("출처"),
    )
    return identity


def _json_bytes(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _commit_entries(data: bytes, path: str) -> tuple[LegalizeCommit, ...]:
    try:
        decoded = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("history_json_invalid") from exc
    if not isinstance(decoded, list):
        raise ValueError("history_payload_not_list")
    entries: list[LegalizeCommit] = []
    for item in decoded:
        if not isinstance(item, dict):
            raise ValueError("history_entry_not_object")
        raw_sha = item.get("sha")
        commit = item.get("commit")
        if not isinstance(raw_sha, str) or not isinstance(commit, dict):
            raise ValueError("history_entry_missing_commit")
        author = commit.get("author")
        if not isinstance(author, dict):
            raise ValueError("history_entry_missing_author")
        date = author.get("date")
        message = commit.get("message")
        if not isinstance(date, str) or not isinstance(message, str):
            raise ValueError("history_entry_missing_metadata")
        entries.append(
            LegalizeCommit(
                revision_ref=raw_sha,
                committed_at=date,
                message=message.splitlines()[0].strip() or "(empty commit message)",
                path=path,
            )
        )
    return tuple(entries)


def _release_manifest_from_bytes(
    release_data: bytes,
    manifest_data: bytes,
    *,
    release_tag: str,
    manifest_url: str,
) -> LegalizeCacheReleaseManifest:
    try:
        release_payload = json.loads(release_data.decode("utf-8"))
        manifest_text = manifest_data.decode("utf-8")
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("release_manifest_payload_invalid") from exc
    if not isinstance(release_payload, dict):
        raise ValueError("release_metadata_not_object")
    published_at = release_payload.get("published_at")
    assets_raw = release_payload.get("assets")
    if not isinstance(published_at, str) or not isinstance(assets_raw, list):
        raise ValueError("release_metadata_missing_assets")
    expected_manifest_digest = ""
    for asset in assets_raw:
        if not isinstance(asset, dict) or asset.get("name") != "manifest.md":
            continue
        digest = asset.get("digest")
        if isinstance(digest, str):
            expected_manifest_digest = digest
        break
    manifest_sha256 = hashlib.sha256(manifest_data).hexdigest()
    if expected_manifest_digest and expected_manifest_digest != f"sha256:{manifest_sha256}":
        raise ValueError("release_manifest_digest_mismatch")
    generated_match = re.search(r"_Generated at ([0-9T:-]+Z)_", manifest_text)
    generated_at = generated_match.group(1) if generated_match else ""
    if not generated_at:
        raise ValueError("release_manifest_generated_at_missing")
    asset_rows: list[LegalizeAssetDigest] = []
    row_pattern = re.compile(r"^\| `([^`]+)` \| ([0-9][0-9,]*) \| `(?:sha256:)?([0-9a-f]{64})` \|$", re.MULTILINE)
    for name, raw_bytes, digest in row_pattern.findall(manifest_text):
        asset_rows.append(
            LegalizeAssetDigest(name=name, bytes_count=int(raw_bytes.replace(",", "")), sha256=f"sha256:{digest}")
        )
    if not asset_rows:
        raise ValueError("release_manifest_asset_rows_missing")
    return LegalizeCacheReleaseManifest(
        release_tag=release_tag,
        published_at=published_at,
        manifest_url=manifest_url,
        manifest_sha256=manifest_sha256,
        generated_at=generated_at,
        assets=tuple(asset_rows),
    )


def _status_for_response(response: KoreanHttpResponse) -> LegalizeTerminalStatus:
    if response.status_code == 401:
        return LegalizeTerminalStatus.AUTHENTICATION_BLOCKED
    if response.status_code in {403, 429}:
        remaining = next(
            (value for key, value in response.headers.items() if key.lower() == "x-ratelimit-remaining"),
            "",
        )
        return LegalizeTerminalStatus.RATE_LIMITED if response.status_code == 429 or remaining == "0" else LegalizeTerminalStatus.AUTHENTICATION_BLOCKED
    if response.status_code == 404:
        return LegalizeTerminalStatus.UNAVAILABLE
    if response.status_code == 0 or response.status_code >= 500:
        return LegalizeTerminalStatus.UNAVAILABLE
    if not 200 <= response.status_code < 300:
        return LegalizeTerminalStatus.UNAVAILABLE
    return LegalizeTerminalStatus.AVAILABLE


def _record_response(
    result: LegalizeAcquisitionResult,
    archive: KoreanArchive,
    response: KoreanHttpResponse,
    *,
    request_kind: str,
    url: str,
    locator: str,
    metadata: Mapping[str, object],
) -> bytes | None:
    status = _status_for_response(response)
    if status is not LegalizeTerminalStatus.AVAILABLE:
        error_locator = _error_locator(locator, response.status_code)
        archive.store(
            error_locator,
            response.body,
            observed_at=datetime.now(UTC),
            storage_class="json" if request_kind in {"history", "release"} else "text",
            series_key=f"kr://legalize/{request_kind}/errors",
            metadata={
                **dict(metadata),
                "error_response": True,
                "requested_locator": locator,
                "raw_response_locator": error_locator,
                "terminal_status": status.value,
                "status_code": response.status_code,
            },
        )
        result.stored += 1
        result.bytes_stored += len(response.body)
        result.receipts.append(
            LegalizeAcquisitionReceipt(
                run_id=result.run_id,
                request_kind=request_kind,
                locator=locator,
                url=url,
                status=status,
                status_code=response.status_code,
                bytes_count=len(response.body),
                blocking=True,
                detail={"raw_response_locator": error_locator},
            )
        )
        result.diagnostics.append(
            LegalizeAcquisitionDiagnostic(
                rule_id=f"kr_legalize_{status.value}",
                phase="acquisition",
                reason=f"Legalize upstream returned terminal status {status.value}",
                locator=locator,
                url=url,
                status_code=response.status_code,
                blocking=True,
                metadata={"raw_response_locator": error_locator, "response_snippet": response.body[:400].decode("utf-8", "replace")},
            )
        )
        return None
    if not response.body:
        result.receipts.append(
            LegalizeAcquisitionReceipt(
                run_id=result.run_id,
                request_kind=request_kind,
                locator=locator,
                url=url,
                status=LegalizeTerminalStatus.INCOMPLETE,
                status_code=response.status_code,
                bytes_count=0,
                blocking=True,
            )
        )
        result.diagnostics.append(
            LegalizeAcquisitionDiagnostic(
                rule_id="kr_legalize_empty_response",
                phase="acquisition",
                reason="Legalize returned HTTP success with an empty body",
                locator=locator,
                url=url,
                status_code=response.status_code,
                blocking=True,
            )
        )
        return None
    archive.store(
        locator,
        response.body,
        observed_at=datetime.now(UTC),
        storage_class="json" if request_kind in {"history", "release"} else "text",
        series_key=f"kr://legalize/{request_kind}",
        metadata={
            **dict(metadata),
            "status_code": response.status_code,
            "raw_sha256": hashlib.sha256(response.body).hexdigest(),
            "bytes": len(response.body),
            "retrieved_at": datetime.now(UTC).isoformat(),
            "source_role": (
                LegalizeSourceRole.HISTORY_INDEX.value
                if request_kind == "history"
                else (
                    LegalizeSourceRole.RELEASE_MANIFEST.value
                    if request_kind in {"release", "release_manifest"}
                    else LegalizeSourceRole.MARKDOWN_PROJECTION.value
                )
            ),
        },
    )
    result.stored += 1
    result.bytes_stored += len(response.body)
    result.receipts.append(
        LegalizeAcquisitionReceipt(
            run_id=result.run_id,
            request_kind=request_kind,
            locator=locator,
            url=url,
            status=LegalizeTerminalStatus.AVAILABLE,
            status_code=response.status_code,
            bytes_count=len(response.body),
            blocking=False,
            detail={"raw_sha256": hashlib.sha256(response.body).hexdigest()},
        )
    )
    return response.body


def acquire_legalize_snapshot(
    archive: KoreanArchive,
    *,
    law_name: str,
    instrument_name: str = "법률",
    history_limit: int = 5,
    transport: KoreanTransport | None = None,
    timeout_seconds: float = 60.0,
    run_id: str = "",
    cache_release_tag: str = "",
) -> LegalizeAcquisitionResult:
    """Acquire one current Legalize projection and a bounded commit history."""

    if history_limit < 1 or history_limit > _MAX_HISTORY_LIMIT:
        raise ValueError(f"history_limit must be between 1 and {_MAX_HISTORY_LIMIT}")
    path = legalize_path(law_name, instrument_name)
    result = LegalizeAcquisitionResult(
        run_id=run_id or f"kr-legalize-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}-{uuid.uuid4().hex[:8]}",
        path=path,
    )
    http = transport
    if http is None:
        from lawvm.korea.acquisition import UrllibKoreanTransport

        http = UrllibKoreanTransport(user_agent="LawVM/0.1 (Legalize-KR source account)")

    if cache_release_tag:
        release_url = _release_api_url(cache_release_tag)
        release_locator = _locator("release", release_url)
        release_response = http.get(release_url, timeout_seconds=timeout_seconds)
        result.requests += 1
        release_body = _record_response(
            result,
            archive,
            release_response,
            request_kind="release",
            url=release_url,
            locator=release_locator,
            metadata={"release_tag": cache_release_tag},
        )
        if release_body is not None:
            try:
                release_payload = json.loads(release_body.decode("utf-8"))
                assets = release_payload.get("assets", []) if isinstance(release_payload, dict) else []
                manifest_asset = next(
                    asset
                    for asset in assets
                    if isinstance(asset, dict) and asset.get("name") == "manifest.md"
                )
                manifest_url = str(manifest_asset.get("browser_download_url", ""))
                if not manifest_url:
                    raise ValueError("release_manifest_url_missing")
            except (UnicodeDecodeError, json.JSONDecodeError, StopIteration, ValueError) as exc:
                result.diagnostics.append(
                    LegalizeAcquisitionDiagnostic(
                        rule_id="kr_legalize_release_metadata_unverified",
                        phase="parse",
                        reason=f"Legalize release metadata could not locate manifest.md: {exc}",
                        locator=release_locator,
                        url=release_url,
                        blocking=True,
                    )
                )
            else:
                manifest_locator = _locator("release-manifest", manifest_url)
                manifest_response = http.get(manifest_url, timeout_seconds=timeout_seconds)
                result.requests += 1
                manifest_body = _record_response(
                    result,
                    archive,
                    manifest_response,
                    request_kind="release_manifest",
                    url=manifest_url,
                    locator=manifest_locator,
                    metadata={"release_tag": cache_release_tag, "release_locator": release_locator},
                )
                if manifest_body is not None:
                    try:
                        result.release_manifest = _release_manifest_from_bytes(
                            release_body,
                            manifest_body,
                            release_tag=cache_release_tag,
                            manifest_url=manifest_url,
                        )
                    except ValueError as exc:
                        result.diagnostics.append(
                            LegalizeAcquisitionDiagnostic(
                                rule_id="kr_legalize_release_manifest_unverified",
                                phase="parse",
                                reason=f"Legalize release manifest could not be verified: {exc}",
                                locator=manifest_locator,
                                url=manifest_url,
                                blocking=True,
                                metadata={"release_tag": cache_release_tag},
                            )
                        )

    history_url = _api_url(path, history_limit)
    history_locator = _locator("history", history_url)
    history_body = archive.get(history_locator)
    if history_body is not None:
        result.cached += 1
        result.receipts.append(
            LegalizeAcquisitionReceipt(
                run_id=result.run_id,
                request_kind="history",
                locator=history_locator,
                url=history_url,
                status=LegalizeTerminalStatus.AVAILABLE,
                status_code=None,
                bytes_count=len(history_body),
                blocking=False,
                detail={"cached": True},
            )
        )
    else:
        response = http.get(history_url, timeout_seconds=timeout_seconds)
        result.requests += 1
        history_body = _record_response(
            result,
            archive,
            response,
            request_kind="history",
            url=history_url,
            locator=history_locator,
            metadata={"path": path, "history_limit": history_limit},
        )
    if history_body is None:
        return result
    try:
        commits = _commit_entries(history_body, path)
    except ValueError as exc:
        result.diagnostics.append(
            LegalizeAcquisitionDiagnostic(
                rule_id="kr_legalize_history_unverified",
                phase="parse",
                reason=f"Legalize history index could not be typed: {exc}",
                locator=history_locator,
                url=history_url,
                blocking=True,
                metadata={"path": path, "raw_sha256": hashlib.sha256(history_body).hexdigest()},
            )
        )
        return result
    result.commits.extend(commits)

    # Fetch the repository head independently of the history list.  Its
    # ``main`` ref is a retrieval coordinate, not a version identity.
    refs: list[tuple[str, str, str]] = [("current", "main", "")]
    refs.extend(("history", commit.revision_ref, commit.committed_at) for commit in commits)
    for kind, retrieval_ref, committed_at in refs:
        raw_url = _raw_url(path, retrieval_ref)
        raw_locator = _locator("markdown", raw_url)
        raw_body = archive.get(raw_locator)
        if raw_body is not None:
            result.cached += 1
            result.receipts.append(
                LegalizeAcquisitionReceipt(
                    run_id=result.run_id,
                    request_kind=kind,
                    locator=raw_locator,
                    url=raw_url,
                    status=LegalizeTerminalStatus.AVAILABLE,
                    status_code=None,
                    bytes_count=len(raw_body),
                    blocking=False,
                    detail={"cached": True, "retrieval_ref": retrieval_ref},
                )
            )
        else:
            response = http.get(raw_url, timeout_seconds=timeout_seconds)
            result.requests += 1
            raw_body = _record_response(
                result,
                archive,
                response,
                request_kind=kind,
                url=raw_url,
                locator=raw_locator,
                metadata={"path": path, "retrieval_ref": retrieval_ref, "committed_at": committed_at},
            )
        if raw_body is None:
            continue
        try:
            identity = _parse_frontmatter(raw_body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            result.diagnostics.append(
                LegalizeAcquisitionDiagnostic(
                    rule_id="kr_legalize_snapshot_unverified",
                    phase="parse",
                    reason=f"Legalize Markdown front-matter could not be typed: {exc}",
                    locator=raw_locator,
                    url=raw_url,
                    blocking=True,
                    metadata={"path": path, "retrieval_ref": retrieval_ref},
                )
            )
            continue
        result.snapshots.append(
            LegalizeSnapshot(
                path=path,
                retrieval_ref=retrieval_ref,
                locator=raw_locator,
                raw_sha256=hashlib.sha256(raw_body).hexdigest(),
                bytes_count=len(raw_body),
                identity=identity,
            )
        )
    return result


def _manifest_bytes(result: LegalizeAcquisitionResult) -> bytes:
    payload = {
        "schema": "lawvm.kr.legalize_source_account.v0",
        "summary": result.as_summary(),
        "path": result.path,
        "cache_release": result.release_manifest.to_jsonable() if result.release_manifest else None,
        "commits": [entry.to_jsonable() for entry in result.commits],
        "snapshots": [snapshot.to_jsonable() for snapshot in result.snapshots],
        "receipts": [row.to_jsonable() for row in result.receipts],
        "diagnostics": [row.to_jsonable() for row in result.diagnostics],
    }
    return _json_bytes(payload)


def main(args: Any) -> None:
    """CLI adapter for the bounded public Legalize source account."""

    from farchive import Farchive
    from lawvm.corpus_store import validate_farchive_create_path

    db_path = Path(args.db)
    validate_farchive_create_path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    archive = Farchive(db_path, readonly=False)
    try:
        result = acquire_legalize_snapshot(
            archive,
            law_name=args.law_name,
            instrument_name=args.instrument,
            history_limit=args.history_limit,
            timeout_seconds=args.timeout,
            run_id=args.run_id or "",
            cache_release_tag=args.cache_release_tag or "",
        )
        manifest_locator = f"kr://runs/{result.run_id}/legalize-manifest.json"
        archive.store(
            manifest_locator,
            _manifest_bytes(result),
            observed_at=datetime.now(UTC),
            storage_class="json",
            series_key="kr://runs/legalize-manifest",
            metadata={"schema": "lawvm.kr.legalize_source_account.v0", "run_id": result.run_id},
        )
    finally:
        archive.close()
    if args.json:
        print(json.dumps(result.as_summary(), ensure_ascii=False, sort_keys=True, indent=2))
    else:
        print(" ".join(f"{key}={value}" for key, value in result.as_summary().items()))
    if result.blocking:
        raise SystemExit(1)


__all__ = [
    "LegalizeAcquisitionDiagnostic",
    "LegalizeAcquisitionReceipt",
    "LegalizeAcquisitionResult",
    "LegalizeAssetDigest",
    "LegalizeCacheReleaseManifest",
    "LegalizeCommit",
    "LegalizeLawIdentity",
    "LegalizeSnapshot",
    "LegalizeSourceRole",
    "LegalizeTerminalStatus",
    "acquire_legalize_snapshot",
    "legalize_path",
]
