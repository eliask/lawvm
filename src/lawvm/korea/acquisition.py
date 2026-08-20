"""Acquisition-only South Korean corpus lanes.

This module implements K0 from the Korea source-account briefs in
.  It is deliberately acquisition-only: the data.go law
list lane records the official current-index response and, when present,
follows the exact upstream-provided ``법령상세링크`` for that row.  It never
promotes the embedded OC in that link into a general credential.
It deliberately does not parse Korean legal meaning or mint replay authority.  It
enumerates and archives source manifestations, preserves a redacted request
locator and response metadata, and emits a receipt for every request, skip,
credential gap, endpoint gap, and HTTP/transport failure.

The concrete Law Information Center, Electronic Gazette, government-draft, and
ELIS operations are based on published provider surfaces.  The National
Assembly bill lane uses the published ALLBILLV2 operation and requires an
explicit Assembly-session scope; a missing scope is a typed, blocking
acquisition result rather than a guessed session.

All locators intentionally omit ``OC``/``serviceKey`` values.  Credentials are
read from environment variables (or an injected mapping in tests), sent only
on the request URL, and represented in metadata only as ``present``/``missing``.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import time
import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Protocol, cast, runtime_checkable
from collections.abc import Callable
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET

from lawvm.core.frozen_values import freeze_mapping
from lawvm.core.source_lane import SourceLaneAttempt, SourceLaneSelectionEvidence


class KoreanSourceLane(StrEnum):
    """Closed acquisition lanes from the Korean source hierarchy."""

    LAW_CENTER_LAW = "law_center_law"
    LAW_CENTER_EFFECTIVE = "law_center_effective"
    LAW_CENTER_HISTORY = "law_center_history"
    LAW_CENTER_CHANGE_HISTORY = "law_center_change_history"
    LAW_CENTER_ARTICLE_HISTORY = "law_center_article_history"
    LAW_CENTER_ADMIN_RULE = "law_center_admin_rule"
    LAW_CENTER_ADMIN_RULE_HISTORY = "law_center_admin_rule_history"
    LAW_CENTER_TREATY = "law_center_treaty"
    LAW_CENTER_LOCAL_LAW = "law_center_local_law"
    LAW_CENTER_DELETED = "law_center_deleted"
    LAW_CENTER_SYSTEM_DIAGRAM = "law_center_system_diagram"
    LAW_CENTER_DELEGATED_LAW = "law_center_delegated_law"
    LAW_CENTER_LOCAL_LINK = "law_center_local_link"
    LAW_CENTER_FULL_LIST = "law_center_full_list"
    DATA_GO_LAW_LIST = "data_go_law_list"
    GAZETTE = "gazette"
    NATIONAL_ASSEMBLY = "national_assembly"
    GOVERNMENT_DRAFT = "government_draft"
    ELIS_LOCAL = "elis_local"


ALL_KOREAN_LANES: tuple[KoreanSourceLane, ...] = tuple(KoreanSourceLane)


class KoreanSourceRole(StrEnum):
    """Source-plane role; none of these values is replay authority."""

    OFFICIAL_LAW_CENTER_OBSERVED_STATE = "official_lawcenter_observed_state"
    OFFICIAL_LAW_CENTER_AMENDMENT_TEXT = "official_lawcenter_amendment_text"
    OFFICIAL_LAW_CENTER_SYSTEM = "official_lawcenter_system"
    OFFICIAL_DATA_GO_LAW_INDEX = "official_data_go_law_index"
    OFFICIAL_GAZETTE = "official_promulgated_gazette"
    OFFICIAL_ASSEMBLY_BILL = "official_assembly_bill"
    OFFICIAL_GOVERNMENT_DRAFT = "official_government_draft"
    OFFICIAL_ADMINISTRATIVE_RULE = "official_administrative_rule"
    OFFICIAL_TREATY_MANIFESTATION = "official_treaty_manifestation"
    OFFICIAL_LOCAL_PROMULGATION = "official_local_promulgation"
    OFFICIAL_LOCAL_INDEX = "official_local_index"
    SOURCE_INDEX_ONLY = "source_index_only"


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
    """Optional POST boundary for provider download forms.

    The ordinary list/body lanes only need ``GET``.  The Law Center's full-list
    service is a separate browser form, so keeping this capability in a
    protocol of its own lets GET-only test transports and callers remain valid
    while making an unavailable POST boundary an explicit acquisition finding.
    """

    def post_form(
        self,
        url: str,
        fields: Sequence[tuple[str, str]],
        *,
        timeout_seconds: float,
    ) -> KoreanHttpResponse: ...


class UrllibKoreanTransport:
    """Small HTTP boundary; all semantic/accounting decisions stay upstream."""

    def __init__(self, *, user_agent: str = "LawVM/0.1 (Korean corpus acquisition)") -> None:
        self._user_agent = user_agent

    def get(self, url: str, *, timeout_seconds: float) -> KoreanHttpResponse:
        request = Request(url, headers={"User-Agent": self._user_agent, "Accept": "application/json, application/xml, */*"})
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
        """Submit a small multipart form, matching the provider's browser flow."""

        boundary = f"lawvm-{uuid.uuid4().hex}"
        chunks: list[bytes] = []
        for name, value in fields:
            chunks.extend(
                (
                    f"--{boundary}\r\n".encode("ascii"),
                    f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode("utf-8"),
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


@dataclass(frozen=True, slots=True)
class KoreanLaneSpec:
    lane: KoreanSourceLane
    source_role: KoreanSourceRole
    list_url: str
    list_params: tuple[tuple[str, str], ...]
    credential_env: str | None
    credential_param: str | None
    body_url: str | None
    body_target: str | None
    identifier_keys: tuple[str, ...]
    link_keys: tuple[str, ...]
    default_delay_seconds: float
    default_request_budget: int | None
    description: str
    # Some provider list operations are intentionally date-scoped.  Each
    # inner tuple is one acceptable set of query keys; at least one set must
    # be supplied by the operator or in an endpoint override.  We do not
    # invent a date merely to make a request succeed.
    required_param_groups: tuple[tuple[str, ...], ...] = ()
    page_param: str = "page"
    page_size_param: str = "display"
    # Some index responses emit a provider-owned relative link.  The
    # reference base is source metadata, not a guessed semantic target.
    reference_base_url: str = ""
    # When true, ``법령상세링크`` is followed byte-for-byte after URL joining;
    # no lane credential or body endpoint may rewrite it.
    follow_exact_detail_links: bool = False
    # A detail link can carry a provider OC even though the list credential is
    # a data.go serviceKey.  These query names are redacted from locators and
    # derived metadata, while the raw response remains untouched in the
    # archive.
    redaction_params: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class KoreanReference:
    """A candidate detail reference extracted from an acquired list surface."""

    identifier: str = ""
    identifier_key: str = ""
    detail_url: str = ""
    ordinal: int = 0

    def __post_init__(self) -> None:
        if not self.identifier and not self.detail_url:
            raise ValueError("KoreanReference requires identifier or detail_url")


@dataclass(frozen=True, slots=True)
class KoreanProviderResponseError:
    """A provider-level error encoded in an otherwise successful HTTP body."""

    code: str
    response_snippet: str

    def __post_init__(self) -> None:
        if not self.code or not self.response_snippet:
            raise ValueError("KoreanProviderResponseError requires code and response_snippet")


KoreanProviderErrorDetector = Callable[[bytes], KoreanProviderResponseError | None]


@dataclass(frozen=True, slots=True)
class KoreanAcquisitionDiagnostic:
    rule_id: str
    lane: KoreanSourceLane
    phase: str
    reason: str
    locator: str
    url: str = ""
    status_code: int | None = None
    blocking: bool = False
    strict_disposition: str = "record"
    metadata: Mapping[str, object] = field(default_factory=dict)
    source_lane_selection: Mapping[str, object] | None = None

    def __post_init__(self) -> None:
        if not self.rule_id or not self.reason or not self.locator:
            raise ValueError("KoreanAcquisitionDiagnostic requires rule_id, reason, and locator")
        object.__setattr__(self, "metadata", freeze_mapping(self.metadata))
        if self.source_lane_selection is not None:
            object.__setattr__(self, "source_lane_selection", freeze_mapping(self.source_lane_selection))

    def to_jsonable(self) -> dict[str, object]:
        result: dict[str, object] = {
            "rule_id": self.rule_id,
            "lane": self.lane.value,
            "phase": self.phase,
            "reason": self.reason,
            "locator": self.locator,
            "url": self.url,
            "status_code": self.status_code,
            "blocking": self.blocking,
            "strict_disposition": self.strict_disposition,
            "metadata": dict(self.metadata),
        }
        if self.source_lane_selection is not None:
            result["source_lane_selection"] = dict(self.source_lane_selection)
        return result


@dataclass(frozen=True, slots=True)
class KoreanAcquisitionReceipt:
    """One terminal accounting row for one acquisition unit."""

    run_id: str
    lane: KoreanSourceLane
    request_kind: str
    locator: str
    url: str
    status: str
    status_code: int | None
    bytes_count: int
    blocking: bool
    detail: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.run_id or not self.request_kind or not self.locator or not self.status:
            raise ValueError("KoreanAcquisitionReceipt identity fields are required")
        if self.bytes_count < 0:
            raise ValueError("KoreanAcquisitionReceipt.bytes_count must be non-negative")
        object.__setattr__(self, "detail", freeze_mapping(self.detail))

    def to_jsonable(self) -> dict[str, object]:
        return {
            "run_id": self.run_id,
            "lane": self.lane.value,
            "request_kind": self.request_kind,
            "locator": self.locator,
            "url": self.url,
            "status": self.status,
            "status_code": self.status_code,
            "bytes": self.bytes_count,
            "blocking": self.blocking,
            "detail": dict(self.detail),
        }


@dataclass
class KoreanAcquisitionStats:
    run_id: str
    requests: int = 0
    retries: int = 0
    stored: int = 0
    cached: int = 0
    body_requests: int = 0
    attachment_requests: int = 0
    bytes_stored: int = 0
    receipts: list[KoreanAcquisitionReceipt] = field(default_factory=list)
    diagnostics: list[KoreanAcquisitionDiagnostic] = field(default_factory=list)
    lane_results: dict[str, int] = field(default_factory=dict)
    stopped_reason: str = ""

    @property
    def blocking(self) -> bool:
        return any(row.blocking for row in self.diagnostics) or any(row.blocking for row in self.receipts)

    def as_summary(self) -> dict[str, object]:
        return {
            "run_id": self.run_id,
            "requests": self.requests,
            "retries": self.retries,
            "stored": self.stored,
            "cached": self.cached,
            "body_requests": self.body_requests,
            "attachment_requests": self.attachment_requests,
            "bytes_stored": self.bytes_stored,
            "receipts": len(self.receipts),
            "diagnostics": len(self.diagnostics),
            "blocking": self.blocking,
            "lane_results": dict(sorted(self.lane_results.items())),
            "stopped_reason": self.stopped_reason,
        }


@dataclass(frozen=True, slots=True)
class KoreanSyncOptions:
    db_path: Path
    lanes: tuple[KoreanSourceLane, ...] = ALL_KOREAN_LANES
    page_size: int = 100
    max_pages: int | None = None
    max_items: int | None = None
    include_bodies: bool = True
    skip_existing: bool = True
    delay_seconds: float = 0.25
    request_budget: int | None = None
    reserve_remaining: int = 100
    # Library callers retain a bounded, test-friendly default.  The CLI and
    # long-running launchers opt into the congested-provider policy (30 tries,
    # 15-minute cap) explicitly so a one-off in-process sync cannot sleep for
    # hours after an ordinary authentication failure.
    retry_attempts: int = 2
    max_retry_sleep_seconds: float = 60.0
    timeout_seconds: float = 60.0
    progress: bool = False
    diagnostics_jsonl: Path | None = None
    endpoint_overrides: Mapping[str, str] = field(default_factory=dict)
    lane_parameters: Mapping[str, tuple[tuple[str, str], ...]] = field(default_factory=dict)
    credentials: Mapping[str, str] = field(default_factory=dict)
    run_id: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "lanes", tuple(dict.fromkeys(self.lanes)))
        if not self.lanes:
            raise ValueError("KoreanSyncOptions.lanes must not be empty")
        if self.page_size < 1:
            raise ValueError("page_size must be positive")
        if self.max_pages is not None and self.max_pages < 1:
            raise ValueError("max_pages must be positive when supplied")
        if self.max_items is not None and self.max_items < 1:
            raise ValueError("max_items must be positive when supplied")
        if self.retry_attempts < 0:
            raise ValueError("retry_attempts must be non-negative")
        if self.max_retry_sleep_seconds < 0:
            raise ValueError("max_retry_sleep_seconds must be non-negative")
        if self.timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        endpoint_overrides = {
            key.value if isinstance(key, KoreanSourceLane) else str(key): value
            for key, value in self.endpoint_overrides.items()
        }
        object.__setattr__(self, "endpoint_overrides", freeze_mapping(endpoint_overrides))
        lane_parameters: dict[str, tuple[tuple[str, str], ...]] = {}
        for key, pairs in self.lane_parameters.items():
            lane_key = key.value if isinstance(key, KoreanSourceLane) else str(key)
            normalized_pairs: list[tuple[str, str]] = []
            for pair in pairs:
                if len(pair) != 2 or not pair[0] or not pair[1]:
                    raise ValueError("lane_parameters entries must be non-empty (key, value) pairs")
                normalized_pairs.append((str(pair[0]), str(pair[1])))
            lane_parameters[lane_key] = tuple(normalized_pairs)
        object.__setattr__(self, "lane_parameters", freeze_mapping(lane_parameters))
        object.__setattr__(self, "credentials", freeze_mapping(self.credentials))


_LAW_CENTER_SEARCH = "https://www.law.go.kr/DRF/lawSearch.do"
_LAW_CENTER_SERVICE = "https://www.law.go.kr/DRF/lawService.do"
_LAW_CENTER_FULL_LIST = "https://open.law.go.kr/LSO/lab/lawListSupport.do"
_DATA_GO_LAW_LIST = "https://apis.data.go.kr/1170000/law/lawSearchList.do"
_GAZETTE_LIST = "https://apis.data.go.kr/1741000/ApiTotalService/getApiTotalList"
# Source census witness: the official Assembly Open API catalogue (linked from
# data.go.kr dataset 15126095) lists infId OOWY4R001216HX11536 with apiRes
# ALLBILLV2.  Its published metadata requires ERACO and documents
# KEY/Type/pIndex/pSize as the standard request coordinates.
_ASSEMBLY_BILL_LIST = "https://open.assembly.go.kr/portal/openapi/ALLBILLV2"
_GOVERNMENT_DRAFT_LIST = "https://opinion.lawmaking.go.kr/rest/ogLmPp.xml"
_ELIS_LIST = "https://www.elis.go.kr/allalr/allAlrList"
_ELIS_DETAIL = "https://www.elis.go.kr/allalr/selectAlrBdtOne"


def _law_center_spec(
    lane: KoreanSourceLane,
    *,
    target: str,
    role: KoreanSourceRole,
    body_target: str | None,
    description: str,
    mobile: bool = False,
    required_param_groups: tuple[tuple[str, ...], ...] = (),
    list_extra_params: tuple[tuple[str, str], ...] = (),
    output_type: str = "JSON",
) -> KoreanLaneSpec:
    params: list[tuple[str, str]] = [("target", target), ("type", output_type)]
    if mobile:
        params.append(("mobileYn", "Y"))
    params.extend(list_extra_params)
    keys = ("ID", "MST", "법령ID", "법령일련번호", "행정규칙ID", "행정규칙일련번호", "자치법규ID", "자치법규일련번호")
    return KoreanLaneSpec(
        lane=lane,
        source_role=role,
        list_url=_LAW_CENTER_SEARCH,
        list_params=tuple(params),
        required_param_groups=required_param_groups,
        credential_env="LAWVM_KR_LAW_CENTER_OC",
        credential_param="OC",
        body_url=_LAW_CENTER_SERVICE if body_target else None,
        body_target=body_target,
        identifier_keys=keys,
        link_keys=(
            "법령상세링크",
            "행정규칙상세링크",
            "자치법규상세링크",
            "조문링크",
            "조문변경이력상세링크",
            "위임법령상세링크",
            "위임법령링크",
            "법령연계링크",
            "법령자치법규연계링크",
            "자치법규연계링크",
            "별표서식파일링크",
            "별표서식PDF파일링크",
            "첨부파일링크",
            "FileDownLink",
            "pdfFilePath",
            "originalDocumentLink",
            "originalDocumentUrl",
            "상세링크",
            "link",
            "url",
        ),
        default_delay_seconds=0.25,
        default_request_budget=None,
        description=description,
    )


_LAW_CENTER_FULL_LIST_CLASS_CODES = (
    "(A0002),(A0075),(A0083),(A0007),(A0009),(A0026),(A0084),"
    "(A0001),(A0014),(A0015),(A0016),(A0017),(A0018),(A0019),"
    "(A0020),(A0021),(A0022),(A0023),(A0024),(A0025),(A0076),"
    "(A0077),(A0078),(A0079),(A0080),(A0081),(A0082),(A0085),(A0086),"
    "(A0088),(A0089),(A0090)"
)


KOREAN_LANE_SPECS: Mapping[KoreanSourceLane, KoreanLaneSpec] = {
    KoreanSourceLane.LAW_CENTER_LAW: _law_center_spec(
        KoreanSourceLane.LAW_CENTER_LAW,
        target="law",
        role=KoreanSourceRole.OFFICIAL_LAW_CENTER_OBSERVED_STATE,
        body_target="law",
        description="current law list by promulgation date and body",
    ),
    KoreanSourceLane.LAW_CENTER_EFFECTIVE: _law_center_spec(
        KoreanSourceLane.LAW_CENTER_EFFECTIVE,
        target="eflaw",
        role=KoreanSourceRole.OFFICIAL_LAW_CENTER_OBSERVED_STATE,
        body_target=None,
        description="current law list by effective date and direct detail links",
    ),
    KoreanSourceLane.LAW_CENTER_HISTORY: _law_center_spec(
        KoreanSourceLane.LAW_CENTER_HISTORY,
        target="lsHistory",
        role=KoreanSourceRole.OFFICIAL_LAW_CENTER_OBSERVED_STATE,
        body_target="law",
        description="law revision/history list; bodies are fetched by MST/ID",
    ),
    KoreanSourceLane.LAW_CENTER_CHANGE_HISTORY: _law_center_spec(
        KoreanSourceLane.LAW_CENTER_CHANGE_HISTORY,
        target="lsHstInf",
        role=KoreanSourceRole.OFFICIAL_LAW_CENTER_AMENDMENT_TEXT,
        body_target="law",
        description="law change-history list",
        required_param_groups=(("regDt",),),
    ),
    KoreanSourceLane.LAW_CENTER_ARTICLE_HISTORY: _law_center_spec(
        KoreanSourceLane.LAW_CENTER_ARTICLE_HISTORY,
        target="lsJoHstInf",
        role=KoreanSourceRole.OFFICIAL_LAW_CENTER_AMENDMENT_TEXT,
        body_target=None,
        description="date/article-level change-history list",
        required_param_groups=(("regDt",), ("fromRegDt", "toRegDt"), ("ID", "JO")),
    ),
    KoreanSourceLane.LAW_CENTER_ADMIN_RULE: _law_center_spec(
        KoreanSourceLane.LAW_CENTER_ADMIN_RULE,
        target="admrul",
        role=KoreanSourceRole.OFFICIAL_ADMINISTRATIVE_RULE,
        body_target="admrul",
        description="administrative-rule list and body",
        mobile=True,
    ),
    KoreanSourceLane.LAW_CENTER_ADMIN_RULE_HISTORY: _law_center_spec(
        KoreanSourceLane.LAW_CENTER_ADMIN_RULE_HISTORY,
        target="admrul",
        role=KoreanSourceRole.OFFICIAL_ADMINISTRATIVE_RULE,
        body_target="admrul",
        description="historical administrative-rule list and body",
        mobile=True,
        list_extra_params=(("nw", "2"),),
    ),
    KoreanSourceLane.LAW_CENTER_TREATY: _law_center_spec(
        KoreanSourceLane.LAW_CENTER_TREATY,
        target="trty",
        role=KoreanSourceRole.OFFICIAL_TREATY_MANIFESTATION,
        body_target=None,
        description="treaty list; detail links are archived when supplied",
        mobile=True,
    ),
    KoreanSourceLane.LAW_CENTER_LOCAL_LAW: _law_center_spec(
        KoreanSourceLane.LAW_CENTER_LOCAL_LAW,
        target="ordin",
        role=KoreanSourceRole.OFFICIAL_LOCAL_PROMULGATION,
        body_target="ordin",
        description="local ordinance/rule list and body",
    ),
    KoreanSourceLane.LAW_CENTER_DELETED: _law_center_spec(
        KoreanSourceLane.LAW_CENTER_DELETED,
        target="delHst",
        role=KoreanSourceRole.SOURCE_INDEX_ONLY,
        body_target=None,
        description="deleted-data feed",
    ),
    KoreanSourceLane.LAW_CENTER_SYSTEM_DIAGRAM: _law_center_spec(
        KoreanSourceLane.LAW_CENTER_SYSTEM_DIAGRAM,
        target="lsStmd",
        role=KoreanSourceRole.OFFICIAL_LAW_CENTER_SYSTEM,
        body_target="lsStmd",
        description="law-system hierarchy list and body",
    ),
    KoreanSourceLane.LAW_CENTER_DELEGATED_LAW: _law_center_spec(
        KoreanSourceLane.LAW_CENTER_DELEGATED_LAW,
        target="law",
        role=KoreanSourceRole.OFFICIAL_LAW_CENTER_SYSTEM,
        body_target="lsDelegated",
        description="delegated-law relation list and per-law relation body",
    ),
    KoreanSourceLane.LAW_CENTER_LOCAL_LINK: _law_center_spec(
        KoreanSourceLane.LAW_CENTER_LOCAL_LINK,
        target="drlaw",
        role=KoreanSourceRole.OFFICIAL_LOCAL_INDEX,
        body_target=None,
        description="law-to-local-law linkage index",
        output_type="HTML",
    ),
    KoreanSourceLane.LAW_CENTER_FULL_LIST: KoreanLaneSpec(
        lane=KoreanSourceLane.LAW_CENTER_FULL_LIST,
        source_role=KoreanSourceRole.OFFICIAL_LAW_CENTER_OBSERVED_STATE,
        list_url=_LAW_CENTER_FULL_LIST,
        list_params=(),
        credential_env=None,
        credential_param=None,
        body_url=None,
        body_target=None,
        identifier_keys=("ID", "MST", "법령ID", "법령일련번호"),
        link_keys=("법령상세링크", "상세링크", "link", "url"),
        default_delay_seconds=1.0,
        default_request_budget=1,
        description="Law Center browser full-list download for the initial census",
    ),
    KoreanSourceLane.DATA_GO_LAW_LIST: KoreanLaneSpec(
        lane=KoreanSourceLane.DATA_GO_LAW_LIST,
        source_role=KoreanSourceRole.OFFICIAL_DATA_GO_LAW_INDEX,
        list_url=_DATA_GO_LAW_LIST,
        list_params=(("target", "law"),),
        credential_env="LAWVM_KR_DATA_GO_LAW_SERVICE_KEY",
        credential_param="serviceKey",
        body_url=None,
        body_target=None,
        identifier_keys=(
            "법령일련번호",
            "법령ID",
            "MST",
            "ID",
        ),
        link_keys=("법령상세링크",),
        default_delay_seconds=0.5,
        default_request_budget=10_000,
        description=(
            "data.go.kr 15000115 current-law index; query is explicit and "
            "returned detail links are followed without OC substitution"
        ),
        required_param_groups=(("query",),),
        page_param="pageNo",
        page_size_param="numOfRows",
        reference_base_url="https://www.law.go.kr",
        follow_exact_detail_links=True,
        redaction_params=("OC",),
    ),
    KoreanSourceLane.GAZETTE: KoreanLaneSpec(
        lane=KoreanSourceLane.GAZETTE,
        source_role=KoreanSourceRole.OFFICIAL_GAZETTE,
        list_url=_GAZETTE_LIST,
        list_params=(("type", "JSON"),),
        credential_env="LAWVM_KR_GAZETTE_SERVICE_KEY",
        credential_param="serviceKey",
        body_url=None,
        body_target=None,
        identifier_keys=("issueNumber", "issueNo", "관보번호", "cntntSeqNo", "원문ID", "id"),
        link_keys=(
            "originalDocumentLink",
            "originalDocumentUrl",
            "pdfFilePath",
            "원문링크",
            "원문",
            "link",
            "url",
        ),
        default_delay_seconds=0.5,
        default_request_budget=9_900,
        description="Electronic Gazette index and original-document links",
        page_param="pageNo",
        page_size_param="numOfRows",
    ),
    KoreanSourceLane.NATIONAL_ASSEMBLY: KoreanLaneSpec(
        lane=KoreanSourceLane.NATIONAL_ASSEMBLY,
        source_role=KoreanSourceRole.OFFICIAL_ASSEMBLY_BILL,
        list_url=_ASSEMBLY_BILL_LIST,
        list_params=(("Type", "XML"),),
        credential_env="LAWVM_KR_ASSEMBLY_SERVICE_KEY",
        credential_param="KEY",
        body_url=None,
        body_target=None,
        identifier_keys=("billId", "billNo", "의안ID", "의안번호", "id"),
        link_keys=("originalBillUrl", "원문링크", "상세링크", "link", "url"),
        default_delay_seconds=1.0,
        default_request_budget=None,
        description="National Assembly ALLBILLV2 bill/provenance catalogue by Assembly session",
        required_param_groups=(("ERACO",),),
        page_param="pIndex",
        page_size_param="pSize",
    ),
    KoreanSourceLane.GOVERNMENT_DRAFT: KoreanLaneSpec(
        lane=KoreanSourceLane.GOVERNMENT_DRAFT,
        source_role=KoreanSourceRole.OFFICIAL_GOVERNMENT_DRAFT,
        list_url=_GOVERNMENT_DRAFT_LIST,
        list_params=(),
        credential_env="LAWVM_KR_GOVERNMENT_DRAFT_OC",
        credential_param="OC",
        body_url=None,
        body_target=None,
        identifier_keys=("ogLmPpSeq", "proposalId", "draftId", "입법예고ID", "id"),
        link_keys=("FileDownLink", "originalDocumentLink", "첨부파일링크", "상세링크", "link", "url"),
        default_delay_seconds=1.0,
        default_request_budget=None,
        description="Public Participation in Legislation consultation-package list and file links",
        page_param="pageIndex",
        page_size_param="pageSize",
    ),
    KoreanSourceLane.ELIS_LOCAL: KoreanLaneSpec(
        lane=KoreanSourceLane.ELIS_LOCAL,
        source_role=KoreanSourceRole.OFFICIAL_LOCAL_INDEX,
        list_url=_ELIS_LIST,
        list_params=(),
        credential_env=None,
        credential_param=None,
        body_url=_ELIS_DETAIL,
        body_target=None,
        identifier_keys=("alrNo", "ordinanceId", "자치법규ID", "id"),
        link_keys=("originalDocumentLink", "상세링크", "link", "url"),
        default_delay_seconds=1.0,
        default_request_budget=None,
        description="ELIS shared local-law HTML catalogue and detail bodies",
        page_param="curPage",
        page_size_param="pageSize",
    ),
}


class _RateGate:
    def __init__(self, *, delay_seconds: float, budget: int | None, reserve_remaining: int) -> None:
        self.delay_seconds = max(delay_seconds, 0.0)
        self.budget = budget
        self.reserve_remaining = max(reserve_remaining, 0)
        self.requests = 0
        self.remaining: int | None = None
        self._last_request = 0.0

    def can_request(self) -> tuple[bool, str]:
        if self.budget is not None and self.requests >= self.budget:
            return False, "request_budget_exhausted"
        if self.remaining is not None and self.remaining <= self.reserve_remaining:
            return False, "rate_limit_reserve_reached"
        return True, ""

    def before_request(self) -> None:
        elapsed = time.monotonic() - self._last_request
        if self._last_request and elapsed < self.delay_seconds:
            time.sleep(self.delay_seconds - elapsed)
        self._last_request = time.monotonic()
        self.requests += 1

    def observe(self, headers: Mapping[str, str]) -> None:
        for name in ("X-RateLimit-Remaining", "x-ratelimit-remaining", "remaining"):
            raw = headers.get(name)
            if raw is not None:
                try:
                    self.remaining = int(raw)
                except ValueError:
                    self.remaining = None
                break


_RETRYABLE_HTTP_STATUS_CODES = frozenset({403, 429, 500, 502, 503, 504})


def _credential(options: KoreanSyncOptions, spec: KoreanLaneSpec) -> str:
    if spec.credential_env is None:
        return ""
    injected = options.credentials.get(spec.credential_env)
    if injected:
        return injected
    return os.environ.get(spec.credential_env, "")


def _endpoint(options: KoreanSyncOptions, spec: KoreanLaneSpec) -> str:
    override = options.endpoint_overrides.get(spec.lane.value)
    if isinstance(override, str) and override:
        return override
    if spec.lane is KoreanSourceLane.NATIONAL_ASSEMBLY:
        configured = os.environ.get("LAWVM_KR_ASSEMBLY_LIST_URL", "")
        return configured or spec.list_url
    if spec.lane is KoreanSourceLane.GOVERNMENT_DRAFT:
        configured = os.environ.get("LAWVM_KR_GOVERNMENT_DRAFT_LIST_URL", "")
        return configured or spec.list_url
    if spec.lane is KoreanSourceLane.ELIS_LOCAL:
        configured = os.environ.get("LAWVM_KR_ELIS_LIST_URL", "")
        return configured or spec.list_url
    return spec.list_url


def _configured_lane_parameters(options: KoreanSyncOptions, spec: KoreanLaneSpec) -> tuple[tuple[str, str], ...]:
    """Return operator-supplied query parameters for one source lane."""

    raw = options.lane_parameters.get(spec.lane.value, ())
    return tuple((str(key), str(value)) for key, value in raw)


def _scope_status(
    spec: KoreanLaneSpec,
    endpoint: str,
    configured_parameters: Sequence[tuple[str, str]],
) -> tuple[str, tuple[str, ...]]:
    """Validate required source scope without choosing a date implicitly."""

    if not spec.required_param_groups:
        return "", ()
    endpoint_keys = {key for key, _value in parse_qsl(urlsplit(endpoint).query, keep_blank_values=True)}
    configured_keys = {key for key, _value in configured_parameters}
    available = endpoint_keys | configured_keys
    if any(set(group) <= available for group in spec.required_param_groups):
        conflicts = tuple(
            key
            for key, value in configured_parameters
            if any(existing_value != value for existing_key, existing_value in parse_qsl(urlsplit(endpoint).query, keep_blank_values=True) if existing_key == key)
        )
        if conflicts:
            return "scope_parameter_conflict", tuple(sorted(set(conflicts)))
        return "", ()
    alternatives = tuple("+".join(group) for group in spec.required_param_groups)
    return "scope_unconfigured", alternatives


def _redact_url(
    url: str,
    *,
    secret_param: str | None,
    extra_secret_params: Sequence[str] = (),
) -> str:
    split = urlsplit(url)
    secret_params = set(extra_secret_params)
    if secret_param is not None:
        secret_params.add(secret_param)
    filtered: list[tuple[str, str]] = []
    for key, value in parse_qsl(split.query, keep_blank_values=True):
        if key in secret_params:
            continue
        filtered.append((key, value))
    return urlunsplit((split.scheme, split.netloc, split.path, urlencode(filtered), split.fragment))


def _redact_spec_url(url: str, *, spec: KoreanLaneSpec) -> str:
    """Redact the lane credential and any provider credentials in a link.

    ``data.go.kr`` list rows can carry an upstream Law Center ``OC`` in their
    detail link even though the list call uses a separate ``serviceKey``.  A
    locator must not persist either value; the raw response remains the source
    witness and is stored unchanged.
    """

    return _redact_url(
        url,
        secret_param=spec.credential_param,
        extra_secret_params=spec.redaction_params,
    )


def _locator(lane: KoreanSourceLane, kind: str, url_without_secret: str) -> str:
    digest = hashlib.sha256(url_without_secret.encode("utf-8")).hexdigest()[:24]
    return f"kr://{lane.value}/{kind}/{digest}"


def _error_response_locator(locator: str, status_code: int) -> str:
    """Return a durable raw-response locator without satisfying the request locator."""

    suffix = "transport" if status_code == 0 else str(status_code)
    return f"{locator}/error/{suffix}"


def _request_url(
    endpoint: str,
    params: Sequence[tuple[str, str]],
    *,
    credential_param: str | None,
    credential: str,
) -> str:
    query = list(params)
    if credential_param and credential:
        query.append((credential_param, credential))
    split = urlsplit(endpoint)
    existing = [
        (key, value)
        for key, value in parse_qsl(split.query, keep_blank_values=True)
        if credential_param is None or key != credential_param
    ]
    return urlunsplit((split.scheme, split.netloc, split.path, urlencode([*existing, *query]), split.fragment))


def _response_storage_class(response: KoreanHttpResponse, url: str) -> str:
    content_type = response.content_type.lower()
    if "json" in content_type or url.lower().endswith("json"):
        return "json"
    if "xml" in content_type or url.lower().endswith("xml"):
        return "xml"
    if "pdf" in content_type or url.lower().endswith(".pdf"):
        return "pdf"
    if "html" in content_type:
        return "html"
    return "binary"


def _header(headers: Mapping[str, str], name: str) -> str:
    target = name.lower()
    for key, value in headers.items():
        if key.lower() == target:
            return value
    return ""


def _redact_headers(headers: Mapping[str, str], *, credential: str) -> tuple[dict[str, str], bool]:
    """Keep response headers useful while preventing credential persistence."""

    if not credential:
        return dict(headers), False
    redacted = False
    result: dict[str, str] = {}
    for key, value in headers.items():
        if credential in value:
            result[key] = value.replace(credential, "<redacted-credential>")
            redacted = True
        else:
            result[key] = value
    return result, redacted


def _json_value(data: bytes) -> object | None:
    try:
        return json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None


_GOVERNMENT_PROVIDER_ERROR_TAGS = frozenset({"retcode", "retmsg", "resultcode"})
_DATA_GO_PROVIDER_ERROR_TAGS = frozenset({"returnreasoncode", "resultcode"})
_DATA_GO_SUCCESS_CODES = frozenset({"0", "00", "000", "ok", "success", "normal service"})
_ASSEMBLY_SUCCESS_CODES = frozenset({"info-000", "000", "ok", "success"})
_LAW_CENTER_API_LANES = frozenset(
    lane
    for lane in KoreanSourceLane
    if lane.name.startswith("LAW_CENTER_") and lane is not KoreanSourceLane.LAW_CENTER_FULL_LIST
)
_HTML_EXPECTED_LANES = frozenset(
    {
        KoreanSourceLane.LAW_CENTER_LOCAL_LINK,
        KoreanSourceLane.ELIS_LOCAL,
    }
)


def _looks_like_html(data: bytes) -> bool:
    normalized = data.lstrip().lower()
    return normalized.startswith((b"<!doctype html", b"<html"))


def _provider_response_error(
    spec: KoreanLaneSpec,
    data: bytes,
    *,
    allow_html: bool = False,
) -> KoreanProviderResponseError | None:
    """Recognize the government's documented error envelope without guessing content.

    The government-draft operation can return HTTP 200 with ``<retMsg>401</retMsg>``
    when the OC is not authorized, and data.go services use a
    ``returnReasonCode``/``resultCode`` envelope. Treating either body as an empty
    list would make an authentication failure look like a successful crawl, so
    retain the exact body and emit a blocking acquisition diagnostic. Other lanes
    are left to their own provider-specific response contracts until a source
    witness exists.
    """

    if spec.lane is KoreanSourceLane.LAW_CENTER_FULL_LIST:
        # The download handler currently serves a rendered Korean error page
        # for unavailable/invalid form submissions with HTTP 200.  Preserve
        # that exact response as a source artifact but never count it as a
        # successful census list.
        response_text = data.decode("utf-8", "replace")
        marker = next(
            (value for value in ("오류페이지", "페이지를 찾을수 없습니다") if value in response_text),
            "",
        )
        if marker:
            marker_position = response_text.find(marker)
            snippet = response_text[max(0, marker_position - 120) : marker_position + 280]
            return KoreanProviderResponseError(
                code="full_list_error_page",
                response_snippet=snippet,
            )
        if _looks_like_html(data):
            return KoreanProviderResponseError(
                code="full_list_unexpected_html",
                response_snippet=response_text[:400],
            )
        return None
    if spec.lane not in _HTML_EXPECTED_LANES and not allow_html and _looks_like_html(data):
        return KoreanProviderResponseError(
            code="unexpected_html_response",
            response_snippet=data.decode("utf-8", "replace")[:400],
        )
    if spec.lane is KoreanSourceLane.GOVERNMENT_DRAFT:
        try:
            root = ET.fromstring(data)
        except ET.ParseError:
            return None
        for element in root.iter():
            if not isinstance(element.tag, str):
                continue
            tag = element.tag.rsplit("}", 1)[-1].lower()
            if tag not in _GOVERNMENT_PROVIDER_ERROR_TAGS:
                continue
            value = (element.text or "").strip()
            if not value:
                continue
            try:
                code = int(value)
            except ValueError:
                continue
            if code >= 400:
                return KoreanProviderResponseError(
                    code=value,
                    response_snippet=data.decode("utf-8", "replace")[:400],
                )
        return None
    if spec.lane is KoreanSourceLane.NATIONAL_ASSEMBLY:
        try:
            root = ET.fromstring(data)
        except ET.ParseError:
            return None
        for element in root.iter():
            if not isinstance(element.tag, str):
                continue
            tag = element.tag.rsplit("}", 1)[-1].lower()
            if tag != "code":
                continue
            value = (element.text or "").strip()
            if value and value.lower() not in _ASSEMBLY_SUCCESS_CODES:
                return KoreanProviderResponseError(
                    code=value,
                    response_snippet=data.decode("utf-8", "replace")[:400],
                )
        return None
    if spec.lane not in {
        KoreanSourceLane.DATA_GO_LAW_LIST,
        KoreanSourceLane.GAZETTE,
        KoreanSourceLane.NATIONAL_ASSEMBLY,
    } | _LAW_CENTER_API_LANES:
        return None

    parsed_json = _json_value(data) if data.lstrip().startswith((b"{", b"[")) else None

    def walk_json(value: object) -> str:
        if isinstance(value, Mapping):
            for raw_key, child in value.items():
                if not isinstance(raw_key, str):
                    continue
                if _normal_key(raw_key) in _DATA_GO_PROVIDER_ERROR_TAGS and isinstance(child, (str, int)):
                    code = str(child).strip()
                    if code.lower() not in _DATA_GO_SUCCESS_CODES:
                        return code
                nested = walk_json(child)
                if nested:
                    return nested
        elif isinstance(value, list):
            for child in value:
                nested = walk_json(child)
                if nested:
                    return nested
        return ""

    code = walk_json(parsed_json) if parsed_json is not None else ""
    if not code:
        try:
            root = ET.fromstring(data)
        except ET.ParseError:
            return None
        for element in root.iter():
            if not isinstance(element.tag, str):
                continue
            tag = element.tag.rsplit("}", 1)[-1].lower()
            if tag not in _DATA_GO_PROVIDER_ERROR_TAGS:
                continue
            value = (element.text or "").strip()
            if value and value.lower() not in _DATA_GO_SUCCESS_CODES:
                code = value
                break
    if code:
        return KoreanProviderResponseError(
            code=code,
            response_snippet=data.decode("utf-8", "replace")[:400],
        )
    return None


def _normal_key(value: str) -> str:
    return "".join(ch.lower() for ch in value if ch.isalnum() or ch in "가-힣")


_CANONICAL_IDENTIFIER_KEYS = {
    "ID",
    "MST",
    "법령ID",
    "행정규칙ID",
    "자치법규ID",
    "billId",
    "proposalId",
    "draftId",
    "alrNo",
    "ordinanceId",
}
_SERIAL_IDENTIFIER_KEYS = {
    "법령일련번호",
    "행정규칙일련번호",
    "자치법규일련번호",
}
_JSON_METADATA_WRAPPER_KEYS = {
    "법령정보",
    "조문정보",
    "행정규칙정보",
    "자치법규정보",
    "조약정보",
}


def _identifier_priority(raw_key: str) -> int:
    """Prefer provider identity over a result-row ordinal named ``id``."""

    if raw_key in _CANONICAL_IDENTIFIER_KEYS:
        return 0
    if raw_key in _SERIAL_IDENTIFIER_KEYS:
        return 1
    if _normal_key(raw_key) == "id":
        return 2
    return 3


def _link_priority(raw_key: str) -> int:
    """Prefer a change-history detail link over a current-text projection."""

    if raw_key == "조문변경이력상세링크":
        return 0
    if raw_key in {"법령상세링크", "행정규칙상세링크", "자치법규상세링크"}:
        return 1
    if raw_key == "조문링크":
        return 2
    return 3


def _javascript_call_arguments(value: str, function_name: str) -> tuple[str, ...]:
    """Parse the provider's quoted identifier arguments without executing JS."""

    marker = f"{function_name}("
    start = value.find(marker)
    if start < 0:
        return ()
    index = start + len(marker)
    arguments: list[str] = []
    while index < len(value):
        while index < len(value) and value[index].isspace():
            index += 1
        if index >= len(value):
            return ()
        quote = value[index]
        if quote not in {"'", '"'}:
            return ()
        index += 1
        chars: list[str] = []
        while index < len(value):
            current = value[index]
            if current == "\\":
                index += 1
                if index >= len(value):
                    return ()
                chars.append(value[index])
                index += 1
                continue
            if current == quote:
                break
            chars.append(current)
            index += 1
        if index >= len(value) or value[index] != quote:
            return ()
        arguments.append("".join(chars))
        index += 1
        while index < len(value) and value[index].isspace():
            index += 1
        if index >= len(value) or value[index] == ")":
            return tuple(arguments)
        if value[index] != ",":
            return ()
        index += 1
    return ()


class _KoreanHtmlReferenceParser(HTMLParser):
    """Collect provider detail/download anchors from an HTML index surface."""

    def __init__(self, *, base_url: str, spec: KoreanLaneSpec) -> None:
        super().__init__(convert_charrefs=True)
        self._base_url = base_url
        self._spec = spec
        self.references: list[KoreanReference] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "a":
            return
        href = next((value for key, value in attrs if key.lower() == "href" and value), "")
        onclick = next((value for key, value in attrs if key.lower() == "onclick" and value), "")
        if self._spec.lane is KoreanSourceLane.ELIS_LOCAL and onclick:
            arguments = _javascript_call_arguments(onclick, "fnSrchDtls")
            if len(arguments) >= 2 and arguments[0] and arguments[1]:
                detail_url = urljoin(self._base_url, "/allalr/selectAlrBdtOne")
                detail_url = urlunsplit(
                    (
                        urlsplit(detail_url).scheme,
                        urlsplit(detail_url).netloc,
                        urlsplit(detail_url).path,
                        urlencode((
                            ("alrNo", arguments[0]),
                            ("histNo", arguments[1]),
                            ("menuNm", "allalr"),
                        )),
                        "",
                    )
                )
                self.references.append(
                    KoreanReference(
                        identifier=arguments[0],
                        identifier_key="alrNo",
                        detail_url=detail_url,
                        ordinal=len(self.references),
                    )
                )
                return
        if not href or href.startswith(("#", "javascript:", "mailto:")):
            return
        detail_url = urljoin(self._base_url, href.strip())
        split = urlsplit(detail_url)
        if split.scheme not in {"http", "https"}:
            return
        lower_url = detail_url.lower()
        if not (
            "lawservice.do" in split.path.lower()
            or any(token in lower_url for token in ("original", "download", "document", "attach", ".pdf"))
        ):
            return
        identifier_values: list[tuple[int, str, str]] = []
        allowed = {_normal_key(key) for key in self._spec.identifier_keys}
        for raw_key, value in parse_qsl(split.query, keep_blank_values=True):
            if _normal_key(raw_key) in allowed and value:
                identifier_values.append((_identifier_priority(raw_key), raw_key, value))
        if identifier_values:
            _priority, identifier_key, identifier = min(identifier_values, key=lambda row: (row[0], row[1]))
        else:
            identifier_key, identifier = "", ""
        self.references.append(
            KoreanReference(
                identifier=identifier,
                identifier_key=identifier_key,
                detail_url=detail_url,
                ordinal=len(self.references),
            )
        )


def _extract_references(
    data: bytes,
    *,
    content_type: str,
    spec: KoreanLaneSpec,
    base_url: str = "",
) -> tuple[KoreanReference, ...]:
    """Extract only provider identifiers/links; never infer legal operations."""

    candidates: list[KoreanReference] = []
    identifier_keys = {_normal_key(key) for key in spec.identifier_keys}
    link_keys = {_normal_key(key) for key in spec.link_keys}
    is_html_surface = "html" in content_type.lower() or data.lstrip().lower().startswith((b"<!doctype html", b"<html"))
    parsed_json = _json_value(data) if "json" in content_type.lower() or data.lstrip().startswith((b"{", b"[")) else None

    def walk_json(value: object, ordinal: list[int], *, parent_key: str = "") -> None:
        if isinstance(value, Mapping):
            identifiers: list[tuple[int, str, str]] = []
            detail_url = ""
            detail_priority = 99
            for raw_key, raw_value in value.items():
                if not isinstance(raw_key, str):
                    continue
                key = _normal_key(raw_key)
                if key in identifier_keys and isinstance(raw_value, (str, int)):
                    priority = _identifier_priority(raw_key)
                    identifiers.append((priority, raw_key, str(raw_value).strip()))
                if key in link_keys and isinstance(raw_value, str):
                    candidate_url = raw_value.strip()
                    if candidate_url.startswith(("http://", "https://", "/")):
                        candidate_priority = _link_priority(raw_key)
                        if candidate_priority < detail_priority:
                            detail_url = urljoin(base_url, candidate_url)
                            detail_priority = candidate_priority
            ident_key = ""
            ident = ""
            if identifiers:
                _priority, ident_key, ident = min(identifiers, key=lambda row: (row[0], row[1]))
            # A wrapper row's ``id=1``/``id=2`` is only a display ordinal.  Do
            # not turn it into a body request when the provider's actual
            # identity/detail link lives in a nested child record; the child
            # owns that source unit and will emit its own reference.
            has_provider_identifier = any(priority < 2 for priority, _key, _value in identifiers)
            if (detail_url or has_provider_identifier) and not (
                not detail_url and parent_key in _JSON_METADATA_WRAPPER_KEYS
            ):
                candidates.append(KoreanReference(ident, ident_key, detail_url, ordinal[0]))
                ordinal[0] += 1
            for raw_key, child in value.items():
                walk_json(child, ordinal, parent_key=raw_key if isinstance(raw_key, str) else "")
        elif isinstance(value, list):
            for child in value:
                walk_json(child, ordinal, parent_key=parent_key)

    if parsed_json is not None:
        walk_json(parsed_json, [0])
    elif not is_html_surface:
        try:
            root = ET.fromstring(data)
        except ET.ParseError:
            root = None
        if root is not None:
            ordinal = 0
            record_tags = {"law", "admrul", "ordin", "trty", "item", "row", "result"}
            record_candidates = [
                element
                for element in root.iter()
                if isinstance(element.tag, str) and _normal_key(element.tag.rsplit("}", 1)[-1]) in record_tags
            ]
            records = [
                element
                for element in record_candidates
                if not any(
                    isinstance(child.tag, str)
                    and _normal_key(child.tag.rsplit("}", 1)[-1]) in record_tags
                    for child in list(element.iter())[1:]
                )
            ]
            if not records:
                records = [root]
            for record in records:
                identifiers: list[tuple[int, str, str]] = []
                detail_url = ""
                detail_priority = 99
                for element in record.iter():
                    if not isinstance(element.tag, str):
                        continue
                    raw_element_key = element.tag.rsplit("}", 1)[-1]
                    key = _normal_key(raw_element_key)
                    value = (element.text or "").strip()
                    if key in identifier_keys and value:
                        priority = _identifier_priority(raw_element_key)
                        identifiers.append((priority, raw_element_key, value))
                    if key in link_keys and value.startswith(("http://", "https://", "/")):
                        candidate_priority = _link_priority(raw_element_key)
                        if candidate_priority < detail_priority:
                            detail_url = urljoin(base_url, value)
                            detail_priority = candidate_priority
                    for attr_key, attr_value in element.attrib.items():
                        attr_norm = _normal_key(attr_key)
                        if attr_norm in identifier_keys and attr_value.strip():
                            priority = _identifier_priority(attr_key)
                            identifiers.append((priority, attr_key, attr_value.strip()))
                        if attr_norm in link_keys and attr_value.startswith(("http://", "https://", "/")):
                            candidate_priority = _link_priority(attr_key)
                            if candidate_priority < detail_priority:
                                detail_url = urljoin(base_url, attr_value.strip())
                                detail_priority = candidate_priority
                ident_key = ""
                ident = ""
                if identifiers:
                    _priority, ident_key, ident = min(identifiers, key=lambda row: (row[0], row[1]))
                if ident or detail_url:
                    candidates.append(KoreanReference(ident, ident_key, detail_url, ordinal))
                    ordinal += 1

    if not candidates and is_html_surface:
        parser = _KoreanHtmlReferenceParser(base_url=base_url, spec=spec)
        parser.feed(data.decode("utf-8", "replace"))
        candidates.extend(parser.references)

    # Preserve duplicate provider rows.  A duplicate is an input unit that
    # still needs an ownership receipt; archive-level cache hits account for
    # byte-identical detail fetches without silently deleting the second row.
    return tuple(ref for ref in candidates if ref.identifier or ref.detail_url)


def _provider_reference_metadata(
    data: bytes,
    *,
    spec: KoreanLaneSpec,
    base_url: str,
) -> Mapping[str, object]:
    """Return an auditable provider-identity summary for one list response.

    The raw response remains the source artifact.  This small derived summary
    makes the K0 archive contract queryable without re-parsing every response:
    provider identifiers are preserved in encounter order (including
    duplicates), and detail URLs are retained only as credential-free
    witnesses.  It never turns an identifier into replay authority.
    """

    references = _extract_references(data, content_type="", spec=spec, base_url=base_url)
    identifiers = tuple(ref.identifier for ref in references if ref.identifier)
    identifier_keys = tuple(ref.identifier_key for ref in references if ref.identifier)
    detail_urls = tuple(
        _redact_spec_url(ref.detail_url, spec=spec)
        for ref in references
        if ref.detail_url
    )
    return {
        "provider_reference_count": len(references),
        "provider_ids": identifiers,
        "provider_id_keys": identifier_keys,
        "provider_detail_urls": detail_urls,
        "provider_detail_link_mode": (
            "exact_upstream_link" if spec.follow_exact_detail_links else "lane_resolved"
        ),
    }


_ATTACHMENT_LINK_KEYS = frozenset(
    _normal_key(key)
    for key in (
        "별표서식파일링크",
        "별표서식PDF파일링크",
        "첨부파일링크",
        "FileDownLink",
        "pdfFilePath",
        "originalDocumentLink",
        "originalDocumentUrl",
        "attachFileLink",
        "attachmentUrl",
        "downloadUrl",
    )
)


_LAW_CENTER_FULL_LIST_DEFAULT_FIELDS: tuple[tuple[str, str], ...] = (
    # These are the hidden form defaults emitted by the official page.  The
    # private urlM value is a provider-owned form parameter, not a locator that
    # LawVM calls directly; the public POST endpoint remains the source URL.
    ("urlM", "http://10.175.67.142:9090/srch_resultxml?base64=N&"),
    ("lsDownP", "02"),
    ("sectionP", "011301"),
    ("srcTypeP", "00"),
    ("srcTargetP", "00"),
    ("lsClsCdP", _LAW_CENTER_FULL_LIST_CLASS_CODES),
    ("orgP", ""),
    ("trtyP", "00"),
    ("orgAll", "true"),
    ("lsClsCdAll", "true"),
    ("natP", ""),
    ("fdP", ""),
    ("curtClsP", ""),
    ("evtToP", ""),
    ("jdgClsCdP", ""),
    ("evtKndP", ""),
    ("edResultP", ""),
    ("srcWord", ""),
    ("ancNoFrom", "0"),
    ("ancNoTo", "0"),
    ("ordinAncNoFrom", ""),
    ("ordinAncNoTo", ""),
    ("ancDtFrom", ""),
    ("ancDtTo", ""),
    ("efDtFrom", ""),
    ("efDtTo", ""),
    ("range", "00"),
    ("deccClsP", ""),
    ("lsRvs", "00"),
    # Checked controls and the selected output format are included so the
    # request is equivalent to the browser FormData submission.
    ("section", "011301"),
    ("srcTypeA", "00"),
    ("srcTargetA", "00"),
    ("lsClsAllA", "on"),
    ("lsCls01A", "on"),
    ("lsCls02A", "on"),
    ("lsCls03A", "on"),
    ("lsCls04A", "on"),
    ("orgAllA", "on"),
    ("org01A", "on"),
    ("org02A", "on"),
    ("org03A", "on"),
    ("org04A", "on"),
    ("lsDown", "02"),
)


def _full_list_form_fields(options: KoreanSyncOptions, spec: KoreanLaneSpec) -> tuple[tuple[str, str], ...]:
    """Build the official full-list form from observed defaults plus overrides."""

    configured = _configured_lane_parameters(options, spec)
    values = dict(_LAW_CENTER_FULL_LIST_DEFAULT_FIELDS)
    extra_order: list[str] = []
    for key, value in configured:
        if key not in values:
            extra_order.append(key)
        values[key] = value
    # ``chkDown`` updates the hidden value and the checked radio together.
    # Keep those provider-owned controls synchronized when an operator asks
    # for CSV or Excel instead of the default XML.
    values["lsDown"] = values.get("lsDownP", "")
    search_word = values.get("srcWord", "")
    if search_word:
        # The provider's onClCon handler mirrors the selected search controls
        # into these hidden fields before constructing FormData.
        values["srcTargetP"] = "01"
        values["srcTargetA"] = "01"
        values["srcWordA"] = search_word
    fields = [(key, values[key]) for key, _value in _LAW_CENTER_FULL_LIST_DEFAULT_FIELDS]
    if search_word:
        fields.append(("srcWordA", search_word))
    fields.extend((key, values[key]) for key in extra_order)
    return tuple(fields)


def _sync_full_list_lane(
    archive: KoreanArchive,
    transport: KoreanTransport,
    stats: KoreanAcquisitionStats,
    options: KoreanSyncOptions,
    spec: KoreanLaneSpec,
) -> None:
    """Acquire one official Law Center full-list response via POST FormData."""

    endpoint = _endpoint(options, spec)
    redacted_url = _redact_spec_url(endpoint, spec=spec)
    locator = _locator(spec.lane, "full_list", redacted_url)
    fields = _full_list_form_fields(options, spec)
    format_code = dict(fields).get("lsDownP", "")
    if format_code not in {"01", "02", "03"}:
        _receipt(
            stats,
            options,
            lane=spec.lane,
            kind="full_list",
            locator=locator,
            url=redacted_url,
            status="form_invalid_format",
            status_code=None,
            bytes_count=0,
            blocking=True,
            detail={"lsDownP": format_code, "allowed": ("01", "02", "03")},
        )
        _append_diagnostic(
            stats,
            KoreanAcquisitionDiagnostic(
                rule_id="kr_acquisition_full_list_format_invalid",
                lane=spec.lane,
                phase="acquisition",
                reason="full-list form output must be Excel, XML, or CSV; HTML is not a census artifact",
                locator=locator,
                url=redacted_url,
                blocking=True,
                strict_disposition="block",
                metadata={"lsDownP": format_code, "allowed": ("01", "02", "03")},
            ),
            options,
        )
        return
    if not isinstance(transport, KoreanFormTransport):
        _receipt(
            stats,
            options,
            lane=spec.lane,
            kind="full_list",
            locator=locator,
            url=redacted_url,
            status="form_transport_unavailable",
            status_code=None,
            bytes_count=0,
            blocking=True,
            detail={"required_protocol": "KoreanFormTransport"},
        )
        _append_diagnostic(
            stats,
            KoreanAcquisitionDiagnostic(
                rule_id="kr_acquisition_full_list_transport_unavailable",
                lane=spec.lane,
                phase="acquisition",
                reason="the selected transport does not implement the provider's POST form boundary",
                locator=locator,
                url=redacted_url,
                blocking=True,
                strict_disposition="block",
                metadata={"required_protocol": "KoreanFormTransport"},
            ),
            options,
        )
        return

    delay = options.delay_seconds if options.delay_seconds >= 0 else spec.default_delay_seconds
    budget = options.request_budget if options.request_budget is not None else spec.default_request_budget
    gate = _RateGate(delay_seconds=delay, budget=budget, reserve_remaining=options.reserve_remaining)
    form_transport = cast(KoreanFormTransport, transport)

    def post_request(request_url: str, timeout_seconds: float) -> KoreanHttpResponse:
        del request_url
        return form_transport.post_form(endpoint, fields, timeout_seconds=timeout_seconds)

    form_metadata = {
        "download_format": format_code,
        "form_method": "POST",
        "form_source_url": redacted_url,
        "form_fields": fields,
        "source_role": spec.source_role.value,
    }
    _fetch_and_store(
        archive,
        transport,
        stats,
        options,
        spec,
        gate,
        kind="full_list",
        url=endpoint,
        locator=locator,
        metadata=form_metadata,
        metadata_enricher=lambda data: _provider_reference_metadata(
            data,
            spec=spec,
            base_url=endpoint,
        ),
        provider_error_detector=lambda data: _provider_response_error(spec, data),
        request=post_request,
    )


def _extract_attachment_references(
    data: bytes,
    *,
    base_url: str,
) -> tuple[KoreanReference, ...]:
    """Collect explicitly labelled annex/form/download links from a body.

    This is an acquisition-only projection: it follows provider-labelled file
    links, never infers legal meaning from the attachment bytes, and leaves all
    link ownership visible in the parent-body metadata and receipt.
    """

    candidates: list[KoreanReference] = []
    seen_urls: set[str] = set()

    def add(raw_key: str, raw_value: str) -> None:
        if _normal_key(raw_key) not in _ATTACHMENT_LINK_KEYS:
            return
        value = raw_value.strip()
        if not value or value.startswith(("#", "javascript:", "mailto:")):
            return
        detail_url = urljoin(base_url, value)
        if urlsplit(detail_url).scheme not in {"http", "https"} or detail_url in seen_urls:
            return
        seen_urls.add(detail_url)
        candidates.append(
            KoreanReference(
                identifier_key=raw_key,
                detail_url=detail_url,
                ordinal=len(candidates),
            )
        )

    parsed_json = _json_value(data) if data.lstrip().startswith((b"{", b"[")) else None

    def walk_json(value: object) -> None:
        if isinstance(value, Mapping):
            for raw_key, child in value.items():
                if isinstance(raw_key, str) and isinstance(child, str):
                    add(raw_key, child)
                else:
                    walk_json(child)
        elif isinstance(value, list):
            for child in value:
                walk_json(child)

    if parsed_json is not None:
        walk_json(parsed_json)
        return tuple(candidates)

    try:
        root = ET.fromstring(data)
    except ET.ParseError:
        return ()
    for element in root.iter():
        if not isinstance(element.tag, str):
            continue
        raw_key = element.tag.rsplit("}", 1)[-1]
        if element.text:
            add(raw_key, element.text)
        for attr_key, attr_value in element.attrib.items():
            add(attr_key, attr_value)
    return tuple(candidates)


def _body_url(spec: KoreanLaneSpec, ref: KoreanReference, *, credential: str) -> str:
    if spec.follow_exact_detail_links and ref.detail_url:
        # The list response owns this locator.  In particular, do not replace
        # an upstream OC with the data.go serviceKey or route the row through a
        # guessed Law Center body target.
        return ref.detail_url
    if (
        ref.detail_url
        and spec.body_url
        and spec.body_target
        and "lawservice.do" in urlsplit(ref.detail_url).path.lower()
    ):
        detail_query = parse_qsl(urlsplit(ref.detail_url).query, keep_blank_values=True)
        detail_target = next((value for key, value in detail_query if key == "target" and value), "")
        list_target = next((value for key, value in spec.list_params if key == "target" and value), "")
        if detail_target and detail_target not in {spec.body_target, list_target}:
            # A provider-labelled cross-lane link (for example a delegated
            # administrative rule from a law body) already names its source
            # target.  Do not rewrite it into this lane's body target.
            return _request_url(
                ref.detail_url,
                (),
                credential_param=spec.credential_param,
                credential=credential,
            )
        # List responses commonly expose a human HTML detail link.  For the
        # structured Law Center lanes, use the provider's body endpoint and
        # retain its authoritative MST/ID/effective-date coordinates instead
        # of silently downgrading the source tier to HTML.
        identity_keys = {"ID", "MST", "id", "mst"}
        detail_params = [
            (key, value)
            for key, value in detail_query
            if key not in {spec.credential_param, "target", "type", "mobileYn"}
        ]
        if not any(key in identity_keys for key, _value in detail_params) and ref.identifier:
            fallback_key = "MST" if _normal_key(ref.identifier_key) in {
                _normal_key("MST"),
                _normal_key("법령일련번호"),
                _normal_key("행정규칙일련번호"),
                _normal_key("자치법규일련번호"),
            } else "ID"
            detail_params.append((fallback_key, ref.identifier))
        params = [("target", spec.body_target), ("type", "XML"), *detail_params]
        return _request_url(
            spec.body_url,
            params,
            credential_param=spec.credential_param,
            credential=credential,
        )
    if ref.detail_url:
        return _request_url(
            ref.detail_url,
            (),
            credential_param=spec.credential_param,
            credential=credential,
        )
    if not spec.body_url or not spec.body_target or not ref.identifier:
        return ""
    id_key = "MST" if _normal_key(ref.identifier_key) in {
        _normal_key("MST"),
        _normal_key("법령일련번호"),
        _normal_key("행정규칙일련번호"),
        _normal_key("자치법규일련번호"),
    } else "ID"
    params = (("target", spec.body_target), (id_key, ref.identifier), ("type", "XML"))
    return _request_url(spec.body_url, params, credential_param=spec.credential_param, credential=credential)


def _url_declares_html(url: str) -> bool:
    return any(
        key.lower() == "type" and value.upper() == "HTML"
        for key, value in parse_qsl(urlsplit(url).query, keep_blank_values=True)
    )


def _source_lane_evidence(
    *,
    spec: KoreanLaneSpec,
    locator: str,
    reason: str,
    attempts: tuple[SourceLaneAttempt, ...],
    blocking: bool,
) -> Mapping[str, object]:
    return SourceLaneSelectionEvidence(
        rule_id="kr_acquisition_source_lane_selection",
        phase="acquisition",
        reason=reason,
        selected_lane=spec.lane.value if not blocking else f"no_source_lane_selected_{spec.lane.value}",
        selected_locator=locator if not blocking else "",
        attempts=attempts,
        blocking=blocking,
        strict_disposition="block" if blocking else "record",
    ).to_diagnostic_detail()


def _append_diagnostic(stats: KoreanAcquisitionStats, diagnostic: KoreanAcquisitionDiagnostic, options: KoreanSyncOptions) -> None:
    stats.diagnostics.append(diagnostic)
    if options.diagnostics_jsonl is not None:
        options.diagnostics_jsonl.parent.mkdir(parents=True, exist_ok=True)
        with options.diagnostics_jsonl.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(diagnostic.to_jsonable(), ensure_ascii=False, sort_keys=True) + "\n")
    if options.progress and (diagnostic.blocking or diagnostic.status_code in {0, 401, 403, 429}):
        print(
            f"kr-error lane={diagnostic.lane.value} rule={diagnostic.rule_id} status={diagnostic.status_code} reason={diagnostic.reason}",
            file=sys.stderr,
            flush=True,
        )


def _receipt(
    stats: KoreanAcquisitionStats,
    options: KoreanSyncOptions,
    *,
    lane: KoreanSourceLane,
    kind: str,
    locator: str,
    url: str,
    status: str,
    status_code: int | None,
    bytes_count: int,
    blocking: bool,
    detail: Mapping[str, object] | None = None,
) -> KoreanAcquisitionReceipt:
    row = KoreanAcquisitionReceipt(
        run_id=stats.run_id,
        lane=lane,
        request_kind=kind,
        locator=locator,
        url=url,
        status=status,
        status_code=status_code,
        bytes_count=bytes_count,
        blocking=blocking,
        detail=detail or {},
    )
    stats.receipts.append(row)
    stats.lane_results[lane.value] = stats.lane_results.get(lane.value, 0) + 1
    return row


def _request_with_retries(
    transport: KoreanTransport,
    gate: _RateGate,
    url: str,
    *,
    timeout_seconds: float,
    retry_attempts: int,
    max_retry_sleep_seconds: float,
    request: Callable[[str, float], KoreanHttpResponse] | None = None,
) -> tuple[KoreanHttpResponse | None, str]:
    attempts = 0
    requester = request or (lambda request_url, timeout: transport.get(request_url, timeout_seconds=timeout))
    while True:
        allowed, reason = gate.can_request()
        if not allowed:
            return None, reason
        gate.before_request()
        response = requester(url, timeout_seconds)
        gate.observe(response.headers)
        if response.status_code not in _RETRYABLE_HTTP_STATUS_CODES:
            return response, ""
        if attempts >= retry_attempts:
            return response, ""
        time.sleep(
            _retry_delay_seconds(
                response,
                attempt=attempts,
                max_retry_sleep_seconds=max_retry_sleep_seconds,
            )
        )
        attempts += 1


def _retry_delay_seconds(
    response: KoreanHttpResponse,
    *,
    attempt: int,
    max_retry_sleep_seconds: float,
) -> float:
    """Honor provider retry timers before falling back to bounded backoff.

    Korean providers have used both HTTP headers and JSON/XML-adjacent JSON
    envelopes for congestion hints.  This is transport policy only: the
    response remains an archived source artifact and no body field is treated
    as legal meaning.
    """

    for header_name in ("retry-in-ms", "retry-after-ms", "retry-after"):
        raw = _header(response.headers, header_name)
        if not raw:
            continue
        try:
            numeric = float(raw)
        except ValueError:
            continue
        seconds = numeric / 1000.0 if header_name.endswith("-ms") or header_name == "retry-in-ms" else numeric
        return min(max(seconds, 0.0), max_retry_sleep_seconds)

    payload = _json_value(response.body)
    if isinstance(payload, Mapping):
        payload_mapping = cast(Mapping[str, object], payload)
        for key in ("retry_in_ms", "retry_after_ms", "retry_after"):
            value = payload_mapping.get(key)
            if isinstance(value, (int, float)):
                seconds = float(value) / 1000.0 if key.endswith("_ms") else float(value)
                return min(max(seconds, 0.0), max_retry_sleep_seconds)
    return min(float(2**min(attempt, 10)), max_retry_sleep_seconds)


def _fetch_and_store(
    archive: KoreanArchive,
    transport: KoreanTransport,
    stats: KoreanAcquisitionStats,
    options: KoreanSyncOptions,
    spec: KoreanLaneSpec,
    gate: _RateGate,
    *,
    kind: str,
    url: str,
    locator: str,
    metadata: Mapping[str, object],
    metadata_enricher: Callable[[bytes], Mapping[str, object]] | None = None,
    provider_error_detector: KoreanProviderErrorDetector | None = None,
    request: Callable[[str, float], KoreanHttpResponse] | None = None,
) -> bytes | None:
    if options.skip_existing:
        cached = archive.get(locator)
        if cached is not None:
            cached_error = provider_error_detector(cached) if provider_error_detector is not None else None
            if cached_error is None:
                stats.cached += 1
                _receipt(
                    stats,
                    options,
                    lane=spec.lane,
                    kind=kind,
                    locator=locator,
                    url=_redact_spec_url(url, spec=spec),
                    status="cached",
                    status_code=None,
                    bytes_count=len(cached),
                    blocking=False,
                    detail={"source_role": spec.source_role.value},
                )
                return cached

            # A previous implementation could have stored a provider error
            # under the canonical locator.  Revalidate cached bytes before
            # granting them source-unit ownership; preserve the old response
            # under an explicit error locator and retry the requested unit.
            cached_error_locator = _error_response_locator(locator, 200)
            if archive.get(cached_error_locator) is None:
                archive.store(
                    cached_error_locator,
                    cached,
                    observed_at=datetime.now(UTC),
                    storage_class="html" if _looks_like_html(cached) else "binary",
                    series_key=f"kr://{spec.lane.value}/{kind}/errors",
                    metadata={
                        "requested_locator": locator,
                        "raw_response_locator": cached_error_locator,
                        "error_response": True,
                        "legacy_cached_error": True,
                        "provider_error_code": cached_error.code,
                        "response_snippet": cached_error.response_snippet,
                        "source_role": spec.source_role.value,
                    },
                )
                stats.stored += 1
                stats.bytes_stored += len(cached)
            _receipt(
                stats,
                options,
                lane=spec.lane,
                kind=kind,
                locator=locator,
                url=_redact_spec_url(url, spec=spec),
                status="cached_provider_error_revalidate",
                status_code=200,
                bytes_count=len(cached),
                blocking=False,
                detail={
                    "source_role": spec.source_role.value,
                    "raw_response_locator": cached_error_locator,
                    "provider_error_code": cached_error.code,
                },
            )
            _append_diagnostic(
                stats,
                KoreanAcquisitionDiagnostic(
                    rule_id="kr_acquisition_cached_provider_error_revalidate",
                    lane=spec.lane,
                    phase="acquisition",
                    reason=(
                        "cached canonical bytes match a typed provider-error envelope; "
                        "preserved under an error locator and refetching the source unit"
                    ),
                    locator=locator,
                    url=_redact_spec_url(url, spec=spec),
                    status_code=200,
                    blocking=False,
                    strict_disposition="record",
                    metadata={
                        "raw_response_locator": cached_error_locator,
                        "provider_error_code": cached_error.code,
                        "response_snippet": cached_error.response_snippet,
                    },
                ),
                options,
            )

    request_count_before = gate.requests
    response, stopped_reason = _request_with_retries(
        transport,
        gate,
        url,
        timeout_seconds=options.timeout_seconds,
        retry_attempts=options.retry_attempts,
        max_retry_sleep_seconds=options.max_retry_sleep_seconds,
        request=request,
    )
    request_attempts = gate.requests - request_count_before
    stats.requests += request_attempts
    stats.retries += max(request_attempts - 1, 0)
    redacted_url = _redact_spec_url(url, spec=spec)
    if response is None:
        blocking = True
        _receipt(
            stats,
            options,
            lane=spec.lane,
            kind=kind,
            locator=locator,
            url=redacted_url,
            status=stopped_reason,
            status_code=None,
            bytes_count=0,
            blocking=blocking,
            detail={"source_role": spec.source_role.value},
        )
        _append_diagnostic(
            stats,
            KoreanAcquisitionDiagnostic(
                rule_id="kr_acquisition_rate_limit_stop",
                lane=spec.lane,
                phase="acquisition",
                reason=stopped_reason,
                locator=locator,
                url=redacted_url,
                blocking=True,
                strict_disposition="block",
                metadata={"source_role": spec.source_role.value},
            ),
            options,
        )
        stats.stopped_reason = stopped_reason
        return None

    response_metadata = dict(metadata)
    fetched_at = datetime.now(UTC).isoformat()
    credential = _credential(options, spec)
    redacted_headers, credential_echoed_in_headers = _redact_headers(response.headers, credential=credential)
    credential_echoed_in_body = bool(credential and credential.encode("utf-8") in response.body)
    credential_echoed = credential_echoed_in_body or credential_echoed_in_headers
    raw_sha256 = hashlib.sha256(response.body).hexdigest()
    response_metadata.update(
        {
            "provider": urlsplit(url).netloc,
            "source_locator": locator,
            "source_role": spec.source_role.value,
            "request_url_without_credentials": redacted_url,
            "request_params": tuple(parse_qsl(urlsplit(redacted_url).query, keep_blank_values=True)),
            "credential_present": bool(credential),
            "credential_echoed_in_response": credential_echoed,
            "credential_echoed_in_response_body": credential_echoed_in_body,
            "credential_echoed_in_response_headers": credential_echoed_in_headers,
            "status_code": response.status_code,
            "content_type": response.content_type,
            "response_headers": redacted_headers,
            "fetched_at": fetched_at,
            "retrieved_at": fetched_at,
            "raw_sha256": raw_sha256,
            "response_sha256": raw_sha256,
        }
    )
    if metadata_enricher is not None:
        response_metadata.update(metadata_enricher(response.body))
    if credential_echoed:
        _append_diagnostic(
            stats,
            KoreanAcquisitionDiagnostic(
                rule_id="kr_acquisition_credential_echoed_in_response",
                lane=spec.lane,
                phase="acquisition",
                reason="provider response contains the supplied credential; raw bytes are preserved for source fidelity",
                locator=locator,
                url=redacted_url,
                status_code=response.status_code,
                blocking=False,
                strict_disposition="record",
                metadata={
                    "credential_length": len(credential),
                    "source_role": spec.source_role.value,
                    "raw_sha256": raw_sha256,
                },
            ),
            options,
        )

    def record_error(
        *,
        status: str,
        rule_id: str,
        reason: str,
        blocking: bool,
        extra_metadata: Mapping[str, object] | None = None,
    ) -> None:
        """Archive a failed response without satisfying its requested locator."""

        error_metadata = dict(extra_metadata or {})
        raw_response_locator = _error_response_locator(locator, response.status_code)
        response_metadata.update(
            {
                "requested_locator": locator,
                "raw_response_locator": raw_response_locator,
                "error_response": True,
                **error_metadata,
            }
        )
        archive.store(
            raw_response_locator,
            response.body,
            observed_at=datetime.now(UTC),
            storage_class=_response_storage_class(response, url),
            series_key=f"kr://{spec.lane.value}/{kind}/errors",
            metadata=cast(dict[str, Any], response_metadata),
        )
        stats.stored += 1
        stats.bytes_stored += len(response.body)
        detail: dict[str, object] = {
            "source_role": spec.source_role.value,
            "raw_response_locator": raw_response_locator,
        }
        provider_error_code = error_metadata.get("provider_error_code")
        if provider_error_code is not None:
            detail["provider_error_code"] = provider_error_code
        _receipt(
            stats,
            options,
            lane=spec.lane,
            kind=kind,
            locator=locator,
            url=redacted_url,
            status=status,
            status_code=response.status_code,
            bytes_count=len(response.body),
            blocking=blocking,
            detail=detail,
        )
        attempts = (
            SourceLaneAttempt(
                lane=spec.lane.value,
                locator=locator,
                lane_attempt_status=status,
                detail={"url": redacted_url},
            ),
        )
        _append_diagnostic(
            stats,
            KoreanAcquisitionDiagnostic(
                rule_id=rule_id,
                lane=spec.lane,
                phase="acquisition",
                reason=reason,
                locator=locator,
                url=redacted_url,
                status_code=response.status_code,
                blocking=blocking,
                strict_disposition="block" if blocking else "record",
                metadata=response_metadata,
                source_lane_selection=_source_lane_evidence(
                    spec=spec,
                    locator=locator,
                    reason=reason,
                    attempts=attempts,
                    blocking=blocking,
                ),
            ),
            options,
        )

    # Every non-success response leaves the requested source unit unacquired,
    # but the exact response is still an input artifact that must be retained.
    # Store it under a separate error locator so a later run will retry the
    # requested source rather than treating a cached 4xx/transport body as a
    # successful list response.
    blocking = response.status_code == 0 or response.status_code >= 400
    if not 200 <= response.status_code < 300:
        status = "transport_error" if response.status_code == 0 else "http_error"
        reason = (
            f"transport/connection error: {response.body.decode('utf-8', 'replace')[:350]}"
            if response.status_code == 0
            else f"HTTP status {response.status_code}"
        )
        record_error(
            status=status,
            rule_id="kr_acquisition_http_error",
            reason=reason,
            blocking=blocking,
        )
        return None

    if provider_error_detector is not None:
        provider_error = provider_error_detector(response.body)
        if provider_error is not None:
            record_error(
                status="provider_error",
                rule_id="kr_acquisition_provider_response_error",
                reason=(
                    "provider returned an error envelope in an HTTP-success response; "
                    f"code={provider_error.code}"
                ),
                blocking=True,
                extra_metadata={
                    "provider_error_code": provider_error.code,
                    "response_snippet": provider_error.response_snippet,
                },
            )
            return None

    archive.store(
        locator,
        response.body,
        observed_at=datetime.now(UTC),
        storage_class=_response_storage_class(response, url),
        series_key=f"kr://{spec.lane.value}/{kind}",
        metadata=cast(dict[str, Any], response_metadata),
    )
    stats.stored += 1
    stats.bytes_stored += len(response.body)
    _receipt(
        stats,
        options,
        lane=spec.lane,
        kind=kind,
        locator=locator,
        url=redacted_url,
        status="stored",
        status_code=response.status_code,
        bytes_count=len(response.body),
        blocking=False,
        detail={"source_role": spec.source_role.value, "content_type": response.content_type},
    )
    return response.body


def _manifest_bytes(stats: KoreanAcquisitionStats) -> bytes:
    payload = {
        "schema": "lawvm.kr.acquisition_run.v0",
        "run_id": stats.run_id,
        "summary": stats.as_summary(),
        "receipts": [row.to_jsonable() for row in stats.receipts],
        "diagnostics": [row.to_jsonable() for row in stats.diagnostics],
    }
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _write_diagnostics_header(options: KoreanSyncOptions) -> None:
    if options.diagnostics_jsonl is not None:
        options.diagnostics_jsonl.parent.mkdir(parents=True, exist_ok=True)
        options.diagnostics_jsonl.write_text("", encoding="utf-8")


def _sync_lane(
    archive: KoreanArchive,
    transport: KoreanTransport,
    stats: KoreanAcquisitionStats,
    options: KoreanSyncOptions,
    spec: KoreanLaneSpec,
) -> None:
    endpoint = _endpoint(options, spec)
    reference_base_url = spec.reference_base_url or endpoint
    if not endpoint:
        locator = f"kr://{spec.lane.value}/endpoint/unconfigured"
        _receipt(
            stats,
            options,
            lane=spec.lane,
            kind="list",
            locator=locator,
            url="",
            status="endpoint_unconfigured",
            status_code=None,
            bytes_count=0,
            blocking=True,
            detail={"description": spec.description},
        )
        _append_diagnostic(
            stats,
            KoreanAcquisitionDiagnostic(
                rule_id="kr_acquisition_endpoint_unconfigured",
                lane=spec.lane,
                phase="acquisition",
                reason="lane has no documented stable operation URL; configure an explicit endpoint override or environment URL",
                locator=locator,
                blocking=True,
                strict_disposition="block",
                metadata={"description": spec.description},
            ),
            options,
        )
        return

    credential = _credential(options, spec)
    if spec.credential_env and not credential:
        locator = f"kr://{spec.lane.value}/credential/missing"
        _receipt(
            stats,
            options,
            lane=spec.lane,
            kind="list",
            locator=locator,
            url=_redact_spec_url(endpoint, spec=spec),
            status="credential_missing",
            status_code=None,
            bytes_count=0,
            blocking=True,
            detail={"credential_env": spec.credential_env},
        )
        _append_diagnostic(
            stats,
            KoreanAcquisitionDiagnostic(
                rule_id="kr_acquisition_credential_missing",
                lane=spec.lane,
                phase="acquisition",
                reason=f"required credential {spec.credential_env} is not set",
                locator=locator,
                url=_redact_spec_url(endpoint, spec=spec),
                blocking=True,
                strict_disposition="block",
                metadata={"credential_env": spec.credential_env},
            ),
            options,
        )
        return

    configured_parameters = _configured_lane_parameters(options, spec)
    scope_status, scope_detail = _scope_status(spec, endpoint, configured_parameters)
    if scope_status:
        locator = f"kr://{spec.lane.value}/scope/{scope_status}"
        _receipt(
            stats,
            options,
            lane=spec.lane,
            kind="list",
            locator=locator,
            url=_redact_spec_url(endpoint, spec=spec),
            status=scope_status,
            status_code=None,
            bytes_count=0,
            blocking=True,
            detail={"required_parameter_sets": scope_detail},
        )
        rule_id = (
            "kr_acquisition_scope_parameter_conflict"
            if scope_status == "scope_parameter_conflict"
            else "kr_acquisition_scope_unconfigured"
        )
        reason = (
            "endpoint and lane parameters disagree for: " + ", ".join(scope_detail)
            if scope_status == "scope_parameter_conflict"
            else "source lane requires an explicit date scope; configure one of: " + ", ".join(scope_detail)
        )
        _append_diagnostic(
            stats,
            KoreanAcquisitionDiagnostic(
                rule_id=rule_id,
                lane=spec.lane,
                phase="acquisition",
                reason=reason,
                locator=locator,
                url=_redact_spec_url(endpoint, spec=spec),
                blocking=True,
                strict_disposition="block",
                metadata={"required_parameter_sets": scope_detail},
            ),
            options,
        )
        return

    delay = options.delay_seconds if options.delay_seconds >= 0 else spec.default_delay_seconds
    budget = options.request_budget if options.request_budget is not None else spec.default_request_budget
    gate = _RateGate(delay_seconds=delay, budget=budget, reserve_remaining=options.reserve_remaining)
    page = 1
    items_seen = 0
    seen_list_response_hashes: set[str] = set()
    while options.max_pages is None or page <= options.max_pages:
        params = list(spec.list_params)
        params.extend(configured_parameters)
        params.extend(
            (
                (spec.page_param, str(page)),
                (spec.page_size_param, str(min(options.page_size, 100))),
            )
        )
        request_url = _request_url(endpoint, params, credential_param=spec.credential_param, credential=credential)
        redacted_url = _redact_spec_url(request_url, spec=spec)
        locator = _locator(spec.lane, "list", redacted_url)
        body = _fetch_and_store(
            archive,
            transport,
            stats,
            options,
            spec,
            gate,
            kind="list",
            url=request_url,
            locator=locator,
            metadata={"page": page, "page_size": min(options.page_size, 100)},
            metadata_enricher=lambda data, lane_spec=spec, lane_endpoint=reference_base_url: _provider_reference_metadata(
                data,
                spec=lane_spec,
                base_url=lane_endpoint,
            ),
            provider_error_detector=lambda data, lane_spec=spec: _provider_response_error(lane_spec, data),
        )
        if body is None:
            break
        page_digest = hashlib.sha256(body).hexdigest()
        if page_digest in seen_list_response_hashes:
            _append_diagnostic(
                stats,
                KoreanAcquisitionDiagnostic(
                    rule_id="kr_acquisition_pagination_stalled",
                    lane=spec.lane,
                    phase="acquisition",
                    reason=(
                        "a later list page returned byte-identical content to an earlier page; "
                        "stopping to avoid an unbounded duplicate-page loop"
                    ),
                    locator=locator,
                    url=redacted_url,
                    blocking=True,
                    strict_disposition="block",
                    metadata={
                        "page": page,
                        "response_sha256": page_digest,
                        "source_role": spec.source_role.value,
                    },
                ),
                options,
            )
            stats.stopped_reason = "pagination_stalled"
            break
        seen_list_response_hashes.add(page_digest)
        references = _extract_references(body, content_type="", spec=spec, base_url=reference_base_url)
        if options.progress:
            print(f"kr-acquire lane={spec.lane.value} page={page} refs={len(references)}", file=sys.stderr, flush=True)
        if not references:
            _append_diagnostic(
                stats,
                KoreanAcquisitionDiagnostic(
                    rule_id="kr_acquisition_list_reference_empty",
                    lane=spec.lane,
                    phase="acquisition",
                    reason="list response was archived but no provider identifier/detail link was found",
                    locator=locator,
                    url=redacted_url,
                    blocking=False,
                    metadata={"page": page, "source_role": spec.source_role.value},
                ),
                options,
            )
        for ref_index, ref in enumerate(references):
            if options.max_items is not None and items_seen >= options.max_items:
                deferred_locator = f"kr://{spec.lane.value}/body/deferred/{page}/{ref_index}"
                _receipt(
                    stats,
                    options,
                    lane=spec.lane,
                    kind="body",
                    locator=deferred_locator,
                    url="",
                    status="deferred_max_items",
                    status_code=None,
                    bytes_count=0,
                    blocking=False,
                    detail={"identifier": ref.identifier, "max_items": options.max_items},
                )
                continue
            items_seen += 1
            if not options.include_bodies:
                _receipt(
                    stats,
                    options,
                    lane=spec.lane,
                    kind="body",
                    locator=f"kr://{spec.lane.value}/body/not_requested/{items_seen}",
                    url="",
                    status="not_requested",
                    status_code=None,
                    bytes_count=0,
                    blocking=False,
                    detail={"reason": "include_bodies_false", "identifier": ref.identifier},
                )
                continue
            detail_url = _body_url(spec, ref, credential=credential)
            if not detail_url:
                body_locator = f"kr://{spec.lane.value}/body/unresolved/{items_seen}"
                _receipt(
                    stats,
                    options,
                    lane=spec.lane,
                    kind="body",
                    locator=body_locator,
                    url="",
                    status="detail_unresolved",
                    status_code=None,
                    bytes_count=0,
                    blocking=False,
                    detail={"identifier": ref.identifier, "identifier_key": ref.identifier_key},
                )
                _append_diagnostic(
                    stats,
                    KoreanAcquisitionDiagnostic(
                        rule_id="kr_acquisition_detail_unresolved",
                        lane=spec.lane,
                        phase="acquisition",
                        reason="list item had no detail URL and this lane has no safe identifier-to-body route",
                        locator=body_locator,
                        blocking=False,
                        metadata={"identifier": ref.identifier},
                    ),
                    options,
                )
                continue
            detail_redacted = _redact_spec_url(detail_url, spec=spec)
            body_locator = _locator(spec.lane, "body", detail_redacted)
            stats.body_requests += 1
            detail_allows_html = _url_declares_html(detail_url)
            detail_body = _fetch_and_store(
                archive,
                transport,
                stats,
                options,
                spec,
                gate,
                kind="body",
                url=detail_url,
                locator=body_locator,
                metadata={
                    "identifier": ref.identifier,
                    "identifier_key": ref.identifier_key,
                    "upstream_detail_link": detail_redacted,
                    "detail_link_exact": spec.follow_exact_detail_links,
                },
                metadata_enricher=lambda data, lane_spec=spec, detail_base=detail_url: _provider_reference_metadata(
                    data,
                    spec=lane_spec,
                    base_url=detail_base,
                ),
                provider_error_detector=lambda data, lane_spec=spec, detail_html=detail_allows_html: _provider_response_error(
                    lane_spec,
                    data,
                    allow_html=detail_html,
                ),
            )
            if detail_body is None:
                continue
            attachment_refs = _extract_attachment_references(detail_body, base_url=detail_url)
            for attachment_ref in attachment_refs:
                attachment_redacted = _redact_spec_url(
                    attachment_ref.detail_url,
                    spec=spec,
                )
                attachment_locator = _locator(spec.lane, "attachment", attachment_redacted)
                stats.attachment_requests += 1
                _fetch_and_store(
                    archive,
                    transport,
                    stats,
                    options,
                    spec,
                    gate,
                    kind="attachment",
                    url=attachment_ref.detail_url,
                    locator=attachment_locator,
                    metadata={
                        "parent_locator": body_locator,
                        "identifier": ref.identifier,
                        "identifier_key": ref.identifier_key,
                        "attachment_key": attachment_ref.identifier_key,
                    },
                    provider_error_detector=lambda data, lane_spec=spec: _provider_response_error(lane_spec, data),
                )
        if options.max_items is not None and items_seen >= options.max_items:
            break
        if not references:
            break
        page += 1


def sync_korea_corpus(
    archive: KoreanArchive,
    *,
    options: KoreanSyncOptions,
    transport: KoreanTransport | None = None,
) -> KoreanAcquisitionStats:
    """Acquire selected Korean source lanes into an existing writable archive."""

    run_id = options.run_id or f"kr-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}-{uuid.uuid4().hex[:10]}"
    stats = KoreanAcquisitionStats(run_id=run_id)
    _write_diagnostics_header(options)
    http = transport or UrllibKoreanTransport()
    for lane in options.lanes:
        spec = KOREAN_LANE_SPECS.get(lane)
        if spec is None:
            raise ValueError(f"unknown Korean acquisition lane: {lane!r}")
        if lane is KoreanSourceLane.LAW_CENTER_FULL_LIST:
            _sync_full_list_lane(archive, http, stats, options, spec)
        else:
            _sync_lane(archive, http, stats, options, spec)
    manifest_locator = f"kr://runs/{run_id}/manifest.json"
    archive.store(
        manifest_locator,
        _manifest_bytes(stats),
        observed_at=datetime.now(UTC),
        storage_class="json",
        series_key="kr://runs/manifest",
        metadata={"schema": "lawvm.kr.acquisition_run.v0", "run_id": run_id},
    )
    return stats


def _parse_lane(value: str) -> KoreanSourceLane:
    try:
        return KoreanSourceLane(value)
    except ValueError as exc:
        choices = ", ".join(lane.value for lane in ALL_KOREAN_LANES)
        raise ValueError(f"unknown Korean lane {value!r}; choices: {choices}") from exc


def _parse_endpoint_overrides(rows: Iterable[str]) -> dict[str, str]:
    result: dict[str, str] = {}
    for row in rows:
        lane_text, separator, url = row.partition("=")
        if not separator or not url:
            raise ValueError(f"endpoint override must be LANE=URL, got {row!r}")
        lane = _parse_lane(lane_text)
        if not url.startswith(("http://", "https://")):
            raise ValueError(f"endpoint override URL must be http(s), got {url!r}")
        result[lane.value] = url
    return result


def _parse_lane_parameters(rows: Iterable[str]) -> dict[str, tuple[tuple[str, str], ...]]:
    result: dict[str, list[tuple[str, str]]] = {}
    for row in rows:
        lane_text, first_separator, remainder = row.partition("=")
        key, second_separator, value = remainder.partition("=")
        if not first_separator or not second_separator or not lane_text or not key or not value:
            raise ValueError(f"lane parameter must be LANE=KEY=VALUE, got {row!r}")
        lane = _parse_lane(lane_text)
        result.setdefault(lane.value, []).append((key, value))
    return {lane: tuple(pairs) for lane, pairs in result.items()}


def main(args: Any) -> None:
    """CLI adapter for ``lawvm kr-corpus``; credentials never print."""

    from farchive import Farchive
    from lawvm.corpus_store import validate_farchive_create_path

    db_path = Path(args.db)
    validate_farchive_create_path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    lanes = tuple(_parse_lane(value) for value in (args.lane or [lane.value for lane in ALL_KOREAN_LANES]))
    options = KoreanSyncOptions(
        db_path=db_path,
        lanes=lanes,
        page_size=args.page_size,
        max_pages=args.max_pages,
        max_items=args.max_items,
        include_bodies=not args.no_bodies,
        skip_existing=not args.refetch,
        delay_seconds=args.delay,
        request_budget=args.request_budget,
        reserve_remaining=args.reserve_remaining,
        retry_attempts=args.retry_attempts,
        max_retry_sleep_seconds=args.max_retry_sleep_seconds,
        timeout_seconds=args.timeout,
        progress=not args.quiet,
        diagnostics_jsonl=Path(args.diagnostics) if args.diagnostics else None,
        endpoint_overrides=_parse_endpoint_overrides(args.endpoint or ()),
        lane_parameters=_parse_lane_parameters(args.param or ()),
        run_id=args.run_id or "",
    )
    archive = Farchive(db_path, readonly=False)
    try:
        stats = sync_korea_corpus(archive, options=options)
    finally:
        archive.close()
    if args.json:
        print(json.dumps(stats.as_summary(), ensure_ascii=False, sort_keys=True, indent=2))
    else:
        print(" ".join(f"{key}={value}" for key, value in stats.as_summary().items()))
    if stats.blocking:
        raise SystemExit(1)


__all__ = [
    "ALL_KOREAN_LANES",
    "KOREAN_LANE_SPECS",
    "KoreanAcquisitionDiagnostic",
    "KoreanAcquisitionReceipt",
    "KoreanAcquisitionStats",
    "KoreanHttpResponse",
    "KoreanFormTransport",
    "KoreanProviderResponseError",
    "KoreanReference",
    "KoreanSourceLane",
    "KoreanSourceRole",
    "KoreanSyncOptions",
    "KoreanTransport",
    "sync_korea_corpus",
]
