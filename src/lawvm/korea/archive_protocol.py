"""Semantic-neutral archive and transport carriers for Korean source witnesses.

Acquisition implements these protocols; observed-state, indexing, and benchmark
modules depend only on this surface so they do not import the acquisition
boundary directly.
"""

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol, runtime_checkable
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from lawvm.core.frozen_values import freeze_mapping


@dataclass(frozen=True, slots=True)
class KoreanHttpResponse:
    """Transport result, including status ``0`` for no HTTP response."""

    status_code: int
    body: bytes
    headers: Mapping[str, str]
    content_type: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "headers", freeze_mapping(self.headers))


class KoreanTransport(Protocol):
    def get(self, url: str, *, timeout_seconds: float) -> KoreanHttpResponse: ...


@runtime_checkable
class KoreanFormTransport(Protocol):
    """Optional POST boundary for provider download forms."""

    def post_form(
        self,
        url: str,
        fields: Sequence[tuple[str, str]],
        *,
        timeout_seconds: float,
    ) -> KoreanHttpResponse: ...


class KoreanArchive(Protocol):
    def get(self, locator: str, *, at: datetime | None = None) -> bytes | None: ...

    def store(
        self,
        locator: str,
        data: bytes,
        *,
        observed_at: datetime | None = None,
        storage_class: str | None = None,
        series_key: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> str: ...


class UrllibKoreanTransport:
    """Small HTTP transport implementing :class:`KoreanTransport`."""

    def __init__(self, *, user_agent: str = "LawVM/0.1 (Korean corpus acquisition)") -> None:
        self._user_agent = user_agent

    def get(self, url: str, *, timeout_seconds: float) -> KoreanHttpResponse:
        request = Request(
            url,
            headers={"User-Agent": self._user_agent, "Accept": "application/json, application/xml, */*"},
        )
        try:
            with urlopen(request, timeout=timeout_seconds) as response:
                return KoreanHttpResponse(
                    status_code=response.getcode(),
                    body=response.read(),
                    headers={key: value for key, value in response.headers.items()},
                    content_type=response.headers.get("Content-Type", ""),
                )
        except HTTPError as exc:
            return KoreanHttpResponse(
                status_code=exc.code,
                body=exc.read(),
                headers={key: value for key, value in exc.headers.items()},
                content_type=exc.headers.get("Content-Type", ""),
            )
        except (URLError, TimeoutError, OSError) as exc:
            return KoreanHttpResponse(
                status_code=0,
                body=str(getattr(exc, "reason", exc)).encode("utf-8", "replace"),
                headers={},
                content_type="text/plain",
            )

    def post_form(
        self,
        url: str,
        fields: Sequence[tuple[str, str]],
        *,
        timeout_seconds: float,
    ) -> KoreanHttpResponse:
        boundary = f"lawvm-{uuid.uuid4().hex}"
        chunks: list[bytes] = []
        for name, value in fields:
            chunks.extend(
                (
                    f"--{boundary}\r\n".encode("ascii"),
                    f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode(),
                    value.encode("utf-8"),
                    b"\r\n",
                )
            )
        chunks.append(f"--{boundary}--\r\n".encode("ascii"))
        request = Request(
            url,
            data=b"".join(chunks),
            method="POST",
            headers={
                "User-Agent": self._user_agent,
                "Accept": "application/xml, text/xml, text/html, */*",
                "Content-Type": f"multipart/form-data; boundary={boundary}",
            },
        )
        try:
            with urlopen(request, timeout=timeout_seconds) as response:
                return KoreanHttpResponse(
                    status_code=response.getcode(),
                    body=response.read(),
                    headers={key: value for key, value in response.headers.items()},
                    content_type=response.headers.get("Content-Type", ""),
                )
        except HTTPError as exc:
            return KoreanHttpResponse(
                status_code=exc.code,
                body=exc.read(),
                headers={key: value for key, value in exc.headers.items()},
                content_type=exc.headers.get("Content-Type", ""),
            )
        except (URLError, TimeoutError, OSError) as exc:
            return KoreanHttpResponse(
                status_code=0,
                body=str(getattr(exc, "reason", exc)).encode("utf-8", "replace"),
                headers={},
                content_type="text/plain",
            )
