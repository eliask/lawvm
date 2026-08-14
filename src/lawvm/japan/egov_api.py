"""Small, rate-limited e-Gov Law API v2 client.

The client owns HTTP acquisition only.  It returns bytes and typed response
carriers; it never interprets amendment prose or chooses replay operations.
"""

from __future__ import annotations

import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final
from urllib.parse import urlencode

from lawvm.japan.models import (
    EGOV_API_BASE,
    JPRevisionId,
    JPLawHistory,
    JPLawPage,
    JapanNetworkError,
    history_url,
    law_data_url,
    parse_law_history,
    parse_law_page,
    revision_attachment_url,
    revision_xml_url,
    content_digest,
    response_incident_id,
)

_DEFAULT_USER_AGENT: Final[str] = "LawVM-Japan/0.1 (+https://laws.e-gov.go.jp/)"
_DEFAULT_TIMEOUT_SECONDS: Final[int] = 120


@dataclass(frozen=True, slots=True)
class JapanHttpResponse:
    """A complete response envelope retained at the HTTP/source boundary."""

    url: str
    status_code: int
    content_type: str
    body: bytes
    body_digest: str
    body_preview: str
    headers: tuple[tuple[str, str], ...] = ()
    elapsed_seconds: float = 0.0
    delay_seconds: float = 0.0
    incident_id: str = ""

    @property
    def is_success(self) -> bool:
        return 200 <= self.status_code < 300


@dataclass(frozen=True, slots=True)
class JapanApiClient:
    """e-Gov API client with a shared inter-request throttle."""

    base_url: str = EGOV_API_BASE
    user_agent: str = _DEFAULT_USER_AGENT
    timeout_seconds: int = _DEFAULT_TIMEOUT_SECONDS
    retries: int = 5
    min_interval_seconds: float = 0.05
    _throttle: "_RequestThrottle" = field(
        default_factory=lambda: _RequestThrottle(),
        compare=False,
        repr=False,
    )

    def fetch_laws(self, *, offset: int, limit: int) -> tuple[bytes, JPLawPage]:
        """Fetch and validate one catalog page."""
        response = self.fetch_laws_response(offset=offset, limit=limit)
        if not response.is_success:
            raise JapanNetworkError(
                url=response.url,
                reason=f"HTTP status {response.status_code}",
                detail=response.body_preview,
                status_code=response.status_code,
                content_type=response.content_type,
                body_digest=response.body_digest,
                body_preview=response.body_preview,
                headers=response.headers,
                elapsed_seconds=response.elapsed_seconds,
                incident_id=response.incident_id,
            )
        if not response.body:
            raise JapanNetworkError(
                url=response.url,
                reason="e-Gov returned an empty response",
                status_code=response.status_code,
                content_type=response.content_type,
                body_digest=response.body_digest,
                body_preview=response.body_preview,
                headers=response.headers,
                elapsed_seconds=response.elapsed_seconds,
                incident_id=response.incident_id,
            )
        return response.body, parse_law_page(
            response.body,
            endpoint=response.url,
            offset=offset,
            limit=limit,
        )

    def fetch_laws_response(self, *, offset: int, limit: int) -> JapanHttpResponse:
        """Fetch a catalog page while retaining the complete HTTP envelope."""
        query = urlencode(
            {
                "offset": str(offset),
                "limit": str(limit),
                "response_format": "json",
            }
        )
        url = f"{self.base_url.rstrip('/')}/laws?{query}"
        return self._request(url)

    def fetch_history(self, law_id: str) -> tuple[bytes, JPLawHistory]:
        """Fetch and validate one law's complete revision history."""
        url = history_url(law_id, base_url=self.base_url)
        raw = self._get(url)
        return raw, parse_law_history(raw, endpoint=url)

    def fetch_history_response(self, identifier: str) -> JapanHttpResponse:
        """Fetch a history without discarding a non-2xx response envelope."""
        return self._request(history_url(identifier, base_url=self.base_url))

    def fetch_revision_xml(self, revision_id: JPRevisionId) -> bytes:
        """Fetch one immutable revision-specific XML file."""
        return self._get(revision_xml_url(revision_id, base_url=self.base_url))

    def fetch_revision_xml_response(
        self, revision_id: JPRevisionId
    ) -> JapanHttpResponse:
        return self._request(revision_xml_url(revision_id, base_url=self.base_url))

    def fetch_revision_attachments(self, revision_id: JPRevisionId) -> bytes:
        """Fetch the revision's attachment ZIP (or e-Gov's typed error body)."""
        return self._get(revision_attachment_url(revision_id, base_url=self.base_url))

    def fetch_revision_attachments_response(
        self, revision_id: JPRevisionId
    ) -> JapanHttpResponse:
        return self._request(
            revision_attachment_url(revision_id, base_url=self.base_url)
        )

    def fetch_law_data_response(self, identifier: str) -> JapanHttpResponse:
        """Fetch the typed law-data envelope for a revision identifier."""
        return self._request(law_data_url(identifier, base_url=self.base_url))

    def fetch_url_response(self, url: str) -> JapanHttpResponse:
        """Fetch one already-validated official source URL.

        Alternate-source lanes (Gazette, issuing authority, NDL and archival
        mirrors) use the same bounded response envelope, while their source
        policy and subject binding remain in the frontend lane.
        """

        return self._request(url)

    def _get(self, url: str) -> bytes:
        response = self._request(url)
        if not response.is_success:
            raise JapanNetworkError(
                url=url,
                reason=f"HTTP status {response.status_code}",
                detail=response.body_preview,
                status_code=response.status_code,
                content_type=response.content_type,
                body_digest=response.body_digest,
                body_preview=response.body_preview,
                headers=response.headers,
                elapsed_seconds=response.elapsed_seconds,
                incident_id=response.incident_id,
            )
        if not response.body:
            raise JapanNetworkError(
                url=url,
                reason="e-Gov returned an empty response",
                status_code=response.status_code,
                content_type=response.content_type,
                body_digest=response.body_digest,
                body_preview=response.body_preview,
                headers=response.headers,
                elapsed_seconds=response.elapsed_seconds,
                incident_id=response.incident_id,
            )
        return response.body

    def _request(self, url: str) -> JapanHttpResponse:
        delay_seconds = self._throttle.wait(self.min_interval_seconds)
        with tempfile.TemporaryDirectory(prefix="lawvm-jp-http-") as temp_dir:
            output_path = Path(temp_dir) / "response.bin"
            headers_path = Path(temp_dir) / "response.headers"
            started = time.monotonic()
            command = [
                "curl",
                "--fail-with-body",
                "--silent",
                "--show-error",
                "--location",
                "--retry",
                str(self.retries),
                "--retry-delay",
                "1",
                "--max-time",
                str(self.timeout_seconds),
                "--user-agent",
                self.user_agent,
                "--header",
                "Accept: application/json, application/xml, application/octet-stream;q=0.9",
                "--output",
                str(output_path),
                "--dump-header",
                str(headers_path),
                "--write-out",
                "%{http_code}\t%{content_type}\t%{time_total}",
                "--",
                url,
            ]
            try:
                result = subprocess.run(
                    command,
                    check=False,
                    capture_output=True,
                    timeout=self.timeout_seconds + 15,
                )
            except subprocess.TimeoutExpired as exc:
                raise JapanNetworkError(
                    url=url,
                    reason="curl process exceeded the acquisition timeout",
                    detail=str(exc),
                    elapsed_seconds=time.monotonic() - started,
                ) from exc
            except OSError as exc:
                raise JapanNetworkError(
                    url=url,
                    reason="curl could not be started",
                    detail=str(exc),
                    elapsed_seconds=time.monotonic() - started,
                ) from exc

            metadata = result.stdout.decode("utf-8", errors="replace").strip()
            fields = metadata.split("\t")
            status_text = fields[0] if fields else ""
            content_type = fields[1] if len(fields) > 1 else ""
            elapsed_text = fields[2] if len(fields) > 2 else ""
            try:
                status_code = int(status_text) if len(fields) > 1 else 0
            except ValueError:
                status_code = 0
            try:
                elapsed_seconds = float(elapsed_text) if elapsed_text else time.monotonic() - started
            except ValueError:
                elapsed_seconds = time.monotonic() - started
            if output_path.exists():
                body = output_path.read_bytes()
            else:
                body = b""
            body_digest = content_digest(body) if body else ""
            body_preview = body[:400].decode("utf-8", errors="replace")
            headers = _selected_headers(
                headers_path.read_bytes() if headers_path.exists() else b""
            )
            if not content_type:
                content_type = dict(headers).get("content-type", "")
            incident_id = response_incident_id(
                status_code=status_code or None,
                content_type=content_type,
                body_digest=body_digest,
                body_preview=body_preview,
            )

            # curl uses exit 22 for a normal HTTP error when --fail-with-body is
            # active.  Keep that response as data so callers can classify the
            # publisher's JSON/HTML body.  A zero HTTP status is a transport
            # failure and remains an exception at this boundary.
            if result.returncode != 0 and status_code == 0:
                detail = result.stderr.decode("utf-8", errors="replace")
                raise JapanNetworkError(
                    url=url,
                    reason=f"curl exited with status {result.returncode}",
                    detail=detail,
                    body_digest=body_digest,
                    body_preview=body_preview,
                    headers=headers,
                    elapsed_seconds=elapsed_seconds,
                    incident_id=incident_id,
                )
            return JapanHttpResponse(
                url=url,
                status_code=status_code,
                content_type=content_type,
                body=body,
                body_digest=body_digest,
                body_preview=body_preview,
                headers=headers,
                elapsed_seconds=elapsed_seconds,
                delay_seconds=delay_seconds,
                incident_id=incident_id,
            )


class _RequestThrottle:
    """Process-local monotone request throttle shared by worker threads."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._last_request = 0.0

    def wait(self, minimum_interval: float) -> float:
        if minimum_interval <= 0:
            return 0.0
        with self._lock:
            now = time.monotonic()
            delay = minimum_interval - (now - self._last_request)
            if delay > 0:
                time.sleep(delay)
            self._last_request = time.monotonic()
            return max(0.0, delay)


def _selected_headers(raw: bytes) -> tuple[tuple[str, str], ...]:
    """Keep only source-audit headers from the final HTTP response block."""
    text = raw.decode("iso-8859-1", errors="replace")
    blocks = [block for block in text.split("\r\n\r\n") if block.strip()]
    block = blocks[-1] if blocks else text
    selected: dict[str, str] = {}
    wanted = {
        "content-type",
        "date",
        "etag",
        "last-modified",
        "retry-after",
        "x-request-id",
        "x-ratelimit-limit",
        "x-ratelimit-remaining",
        "x-ratelimit-reset",
    }
    for line in block.splitlines():
        name, separator, value = line.partition(":")
        normalized = name.strip().lower()
        if separator and normalized in wanted:
            selected[normalized] = value.strip()[:400]
    return tuple(sorted(selected.items()))
