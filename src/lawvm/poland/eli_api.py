"""Typed request planning and index parsing for the Polish ELI API.

The adapter is deliberately transport-free: it produces explicit resource
requests and parses local response bytes.  Network acquisition belongs to
``lawvm.poland.acquisition`` so tests can exercise the source contract without
silently substituting an online response for an archived artifact.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from html.parser import HTMLParser
from hashlib import sha256
from typing import Final, NoReturn, cast
from urllib.parse import quote, urljoin, urlparse

from lawvm.poland.identifiers import PLPublicationRef, PLSourceManifestationKind
from lawvm.poland.sources import PolandActMetadata
from lawvm.substrate.canonical_json import JsonValue


SEJM_ELI_BASE: Final[str] = "https://api.sejm.gov.pl/eli"
SEJM_ELI_ACTS_BASE: Final[str] = f"{SEJM_ELI_BASE}/acts"
SEJM_ELI_OPENAPI_LOCATOR: Final[str] = f"{SEJM_ELI_BASE}/openapi/"
DZIENNIK_USTAW_BASE: Final[str] = "https://dziennikustaw.gov.pl"
MONITOR_POLSKI_BASE: Final[str] = "https://monitorpolski.gov.pl"
POLAND_API_SCHEMA: Final[str] = "lawvm.poland.eli_api.v1"


class PLApiResourceKind(StrEnum):
    """Acquisition lane for one ELI/journal response."""

    OPENAPI = "openapi"
    PUBLISHERS_INDEX = "publishers_index"
    ACTS_INDEX = "acts_index"
    ACT_DETAIL = "act_detail"
    REFERENCES = "references"
    STRUCTURE_JSON = "structure_json"
    TEXT_HTML = "text_html"
    TEXT_PDF = "text_pdf"
    TEXT_FILE = "text_file"
    OFFICIAL_JOURNAL_LANDING = "official_journal_landing"
    OFFICIAL_JOURNAL_PDF = "official_journal_pdf"
    CHANGES_ACTS = "changes_acts"


class PLApiParseError(ValueError):
    """A malformed local API response with a stable diagnostic id."""

    def __init__(self, *, rule_id: str, path: str, reason: str, snippet: str = "") -> None:
        self.rule_id = rule_id
        self.path = path
        self.reason = reason
        self.snippet = snippet[:400]
        detail = f"{rule_id} at {path}: {reason}"
        if self.snippet:
            detail += f"; snippet={self.snippet!r}"
        super().__init__(detail)


def _fail(rule_id: str, path: str, reason: str, value: object = "") -> NoReturn:
    raise PLApiParseError(
        rule_id=rule_id,
        path=path,
        reason=reason,
        snippet=str(value)[:400] if value != "" else "",
    )


def _unique_pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            _fail("POLAND.API.DUPLICATE_KEY", key, "duplicate JSON object key", key)
        result[key] = value
    return result


def _object(value: object, *, path: str) -> dict[str, object]:
    if not isinstance(value, dict):
        _fail("POLAND.API.OBJECT_REQUIRED", path, "expected a JSON object", value)
    return cast(dict[str, object], value)


def _required_string(row: dict[str, object], key: str) -> str:
    value = row.get(key)
    if not isinstance(value, str) or not value:
        _fail("POLAND.API.REQUIRED_STRING", key, "required non-empty string", value)
    return value


def _required_int(row: dict[str, object], key: str) -> int:
    value = row.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        _fail("POLAND.API.REQUIRED_INTEGER", key, "required integer", value)
    return value


def _optional_int(row: dict[str, object], key: str) -> int | None:
    value = row.get(key)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        _fail("POLAND.API.INTEGER_TYPE", key, "optional field must be an integer", value)
    return value


@dataclass(frozen=True, slots=True)
class PLPublicationIndexRow:
    """One row from ``/acts/{publisher}/{year}`` or ``/acts``."""

    publication: PLPublicationRef
    address: str
    raw_payload: dict[str, JsonValue]

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.publication_index_row.v1",
            "publication": self.publication.to_jsonable(),
            "address": self.address,
            "raw_payload": self.raw_payload,
        }


@dataclass(frozen=True, slots=True)
class PLPublisherIndexRow:
    """One publisher/year universe row from ``/acts``."""

    code: str
    name: str
    years: tuple[int, ...]
    acts_count: int
    raw_payload: dict[str, JsonValue]

    def __post_init__(self) -> None:
        if not self.code or not self.name:
            raise ValueError("PLPublisherIndexRow code and name are required")
        if self.acts_count < 0:
            raise ValueError("PLPublisherIndexRow.acts_count must be non-negative")

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.publisher_index_row.v1",
            "code": self.code,
            "name": self.name,
            "years": list(self.years),
            "acts_count": self.acts_count,
            "raw_payload": self.raw_payload,
        }


@dataclass(frozen=True, slots=True)
class PLChangedActRow:
    """One row from the incremental ``/changes/acts`` feed.

    The feed repeats full act metadata.  This carrier intentionally keeps the
    change timestamp alongside the publication identity; it does not treat a
    keeper change as proof that legal text changed.
    """

    publication: PLPublicationRef
    change_date: str
    raw_payload: dict[str, JsonValue]

    def __post_init__(self) -> None:
        if not self.change_date:
            raise ValueError("PLChangedActRow.change_date is required")

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.changed_act_row.v1",
            "publication": self.publication.to_jsonable(),
            "change_date": self.change_date,
            "raw_payload": self.raw_payload,
        }


@dataclass(frozen=True, slots=True)
class PLChangesSyncPlan:
    """Bounded overlap/page plan for an incremental ELI synchronization."""

    requested_since: str
    overlap_since: str
    overlap_seconds: int
    limit: int
    pages: tuple[PLResourceRequest, ...]

    def __post_init__(self) -> None:
        if not self.requested_since or not self.overlap_since:
            raise ValueError("changes sync plan requires requested and overlap timestamps")
        if self.overlap_seconds < 1:
            raise ValueError("changes sync overlap_seconds must be positive")
        if not self.pages:
            raise ValueError("changes sync plan requires at least one page")
        object.__setattr__(self, "pages", tuple(self.pages))

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.changes_sync_plan.v1",
            "requested_since": self.requested_since,
            "overlap_since": self.overlap_since,
            "overlap_seconds": self.overlap_seconds,
            "limit": self.limit,
            "pages": [page.to_jsonable() for page in self.pages],
            "replay_authorized": False,
        }


def _json_value(value: object, *, path: str) -> JsonValue:
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, list):
        return [_json_value(item, path=f"{path}[{index}]") for index, item in enumerate(value)]
    if isinstance(value, dict):
        result: dict[str, JsonValue] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                _fail("POLAND.API.NON_STRING_KEY", path, "JSON object keys must be strings", key)
            key_string = key
            result[key_string] = _json_value(item, path=f"{path}.{key_string}")
        return result
    _fail("POLAND.API.UNSUPPORTED_JSON_VALUE", path, "unsupported JSON value", value)


def _parse_index_row(value: object, *, index: int) -> PLPublicationIndexRow:
    row = _object(value, path=f"[{index}]")
    publisher = _required_string(row, "publisher")
    year = _required_int(row, "year")
    position = _required_int(row, "pos")
    volume = _optional_int(row, "volume")
    isap_value = row.get("isapAddress")
    isap_address = isap_value if isinstance(isap_value, str) else None
    eli_value = row.get("ELI", row.get("eli"))
    if eli_value is None:
        publication = PLPublicationRef.from_components(
            publisher=publisher,
            year=year,
            position=position,
            volume=volume,
            isap_address=isap_address,
        )
    elif isinstance(eli_value, str):
        parsed_publication = PLPublicationRef.parse(
            eli_value,
            volume=volume,
            isap_address=isap_address,
        )
        if (
            parsed_publication.publisher != publisher
            or parsed_publication.year != year
            or (parsed_publication.position != position and volume is None)
        ):
            _fail(
                "POLAND.API.PUBLICATION_ID_MISMATCH",
                f"[{index}].ELI",
                "ELI identity differs from publisher/year/pos",
                eli_value,
            )
        publication = PLPublicationRef(
            publisher=publisher,
            year=year,
            position=position,
            volume=volume,
            eli_id=parsed_publication.canonical,
            isap_address=parsed_publication.isap_address,
        )
    else:
        _fail("POLAND.API.ELI_TYPE", f"[{index}].ELI", "ELI must be a string", eli_value)
    address = row.get("address")
    if address is None:
        address = ""
    if not isinstance(address, str):
        _fail("POLAND.API.ADDRESS_TYPE", f"[{index}].address", "address must be a string", address)
    return PLPublicationIndexRow(
        publication=publication,
        address=address,
        raw_payload=cast(dict[str, JsonValue], _json_value(row, path=f"[{index}]")),
    )


def parse_poland_publication_index_bytes(source_bytes: bytes) -> tuple[PLPublicationIndexRow, ...]:
    """Parse an acts-index response without treating it as semantic law."""

    if type(source_bytes) is not bytes:
        raise TypeError("parse_poland_publication_index_bytes expects bytes")
    try:
        decoded = source_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise PLApiParseError(
            rule_id="POLAND.API.UTF8",
            path="<bytes>",
            reason="API response is not valid UTF-8",
            snippet=source_bytes[:400].decode("utf-8", errors="replace"),
        ) from exc
    try:
        payload = json.loads(decoded, object_pairs_hook=_unique_pairs)
    except PLApiParseError:
        raise
    except json.JSONDecodeError as exc:
        raise PLApiParseError(
            rule_id="POLAND.API.JSON_DECODE",
            path=f"line {exc.lineno}, column {exc.colno}",
            reason=exc.msg,
            snippet=decoded[max(0, exc.pos - 180) : exc.pos + 220],
        ) from exc
    if isinstance(payload, list):
        items = payload
    elif isinstance(payload, dict) and isinstance(payload.get("items"), list):
        count = payload.get("count")
        if count is not None and (isinstance(count, bool) or not isinstance(count, int)):
            _fail("POLAND.API.INDEX_COUNT_TYPE", "count", "index count must be an integer", count)
        items = cast(list[object], payload["items"])
    else:
        _fail(
            "POLAND.API.INDEX_ITEMS_REQUIRED",
            "<root>",
            "acts index must be a list or an object containing items[]",
            payload,
        )
    return tuple(_parse_index_row(item, index=index) for index, item in enumerate(items))


def parse_poland_publisher_index_bytes(source_bytes: bytes) -> tuple[PLPublisherIndexRow, ...]:
    """Parse the root ``/acts`` publisher/year universe."""

    if type(source_bytes) is not bytes:
        raise TypeError("parse_poland_publisher_index_bytes expects bytes")
    decoded = ""
    try:
        decoded = source_bytes.decode("utf-8")
        payload = json.loads(decoded, object_pairs_hook=_unique_pairs)
    except UnicodeDecodeError as exc:
        raise PLApiParseError(
            rule_id="POLAND.API.UTF8",
            path="<bytes>",
            reason="API response is not valid UTF-8",
            snippet=source_bytes[:400].decode("utf-8", errors="replace"),
        ) from exc
    except PLApiParseError:
        raise
    except json.JSONDecodeError as exc:
        raise PLApiParseError(
            rule_id="POLAND.API.JSON_DECODE",
            path=f"line {exc.lineno}, column {exc.colno}",
            reason=exc.msg,
            snippet=decoded[max(0, exc.pos - 180) : exc.pos + 220],
        ) from exc
    if not isinstance(payload, list):
        _fail("POLAND.API.PUBLISHER_ARRAY_REQUIRED", "<root>", "publishers index must be a JSON array", payload)
    rows: list[PLPublisherIndexRow] = []
    for index, item in enumerate(payload):
        row = _object(item, path=f"[{index}]")
        code = _required_string(row, "code")
        name = _required_string(row, "name")
        acts_count = _required_int(row, "actsCount")
        years = row.get("years")
        if not isinstance(years, list) or any(isinstance(year, bool) or not isinstance(year, int) for year in years):
            _fail("POLAND.API.PUBLISHER_YEARS_TYPE", f"[{index}].years", "years must be an integer array", years)
        rows.append(
            PLPublisherIndexRow(
                code=code,
                name=name,
                years=tuple(cast(list[int], years)),
                acts_count=acts_count,
                raw_payload=cast(dict[str, JsonValue], _json_value(row, path=f"[{index}]")),
            )
        )
    return tuple(rows)


def parse_poland_changes_bytes(source_bytes: bytes) -> tuple[PLChangedActRow, ...]:
    """Parse one page of the ELI incremental change feed."""

    if type(source_bytes) is not bytes:
        raise TypeError("parse_poland_changes_bytes expects bytes")
    decoded = ""
    try:
        decoded = source_bytes.decode("utf-8")
        payload = json.loads(decoded, object_pairs_hook=_unique_pairs)
    except UnicodeDecodeError as exc:
        raise PLApiParseError(
            rule_id="POLAND.API.UTF8",
            path="<bytes>",
            reason="changes response is not valid UTF-8",
            snippet=source_bytes[:400].decode("utf-8", errors="replace"),
        ) from exc
    except PLApiParseError:
        raise
    except json.JSONDecodeError as exc:
        raise PLApiParseError(
            rule_id="POLAND.API.JSON_DECODE",
            path=f"line {exc.lineno}, column {exc.colno}",
            reason=exc.msg,
            snippet=decoded[max(0, exc.pos - 180) : exc.pos + 220],
        ) from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
        _fail(
            "POLAND.API.CHANGES_ITEMS_REQUIRED",
            "<root>.items",
            "changes feed must be an object containing items[]",
            payload,
        )
    rows: list[PLChangedActRow] = []
    for index, item in enumerate(cast(list[object], payload["items"])):
        row = _object(item, path=f"items[{index}]")
        parsed = _parse_index_row(row, index=index)
        change_date = _required_string(row, "changeDate")
        rows.append(
            PLChangedActRow(
                publication=parsed.publication,
                change_date=change_date,
                raw_payload=cast(dict[str, JsonValue], _json_value(row, path=f"items[{index}]")),
            )
        )
    return tuple(rows)


@dataclass(frozen=True, slots=True)
class PLResourceRequest:
    """One planned response; requiredness is acquisition accounting only."""

    request_id: str
    publication: PLPublicationRef | None
    kind: PLApiResourceKind
    locator: str
    required: bool
    source_kind: PLSourceManifestationKind
    media_type: str
    text_type_code: str = ""
    file_name: str = ""

    def __post_init__(self) -> None:
        for field_name, value in (("request_id", self.request_id), ("locator", self.locator)):
            if not value:
                raise ValueError(f"PLResourceRequest.{field_name} is required")

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.resource_request.v1",
            "request_id": self.request_id,
            "publication": self.publication.to_jsonable() if self.publication is not None else None,
            "kind": self.kind.value,
            "locator": self.locator,
            "required": self.required,
            "source_kind": self.source_kind.value,
            "media_type": self.media_type,
            "text_type_code": self.text_type_code,
            "file_name": self.file_name,
        }


def _request(
    publication: PLPublicationRef,
    kind: PLApiResourceKind,
    locator: str,
    *,
    required: bool,
    source_kind: PLSourceManifestationKind,
    media_type: str,
    text_type_code: str = "",
    file_name: str = "",
    request_suffix: str = "",
) -> PLResourceRequest:
    suffix = f":{text_type_code}:{file_name}" if file_name else request_suffix
    return PLResourceRequest(
        request_id=f"{publication.identity_key}:{kind.value}{suffix}",
        publication=publication,
        kind=kind,
        locator=locator,
        required=required,
        source_kind=source_kind,
        media_type=media_type,
        text_type_code=text_type_code,
        file_name=file_name,
    )


def official_journal_landing_locator(publication: PLPublicationRef) -> str:
    """Build only the official landing page locator; PDF links are discovered."""

    if publication.publisher == "DU":
        return f"{DZIENNIK_USTAW_BASE}/DU/{publication.year}/{publication.position}"
    if publication.publisher == "MP":
        return f"{MONITOR_POLSKI_BASE}/MP/{publication.year}/{publication.position}"
    raise ValueError(f"unsupported Polish journal publisher {publication.publisher!r}")


def build_act_resource_requests(
    publication: PLPublicationRef,
    *,
    metadata: PolandActMetadata | None = None,
) -> tuple[PLResourceRequest, ...]:
    """Plan detail, relation, structure, ELI text, journal landing, and files."""

    base = f"{SEJM_ELI_ACTS_BASE}/{publication.eli_id}"
    requests = [
        _request(
            publication,
            PLApiResourceKind.ACT_DETAIL,
            base,
            required=True,
            source_kind=PLSourceManifestationKind.ELI_METADATA,
            media_type="application/json",
        ),
        _request(
            publication,
            PLApiResourceKind.REFERENCES,
            f"{base}/references",
            required=True,
            source_kind=PLSourceManifestationKind.ELI_METADATA,
            media_type="application/json",
        ),
        _request(
            publication,
            PLApiResourceKind.STRUCTURE_JSON,
            f"{base}/struct",
            required=False,
            source_kind=PLSourceManifestationKind.ELI_STRUCTURE_JSON,
            media_type="application/json",
        ),
        _request(
            publication,
            PLApiResourceKind.TEXT_HTML,
            f"{base}/text.html",
            required=False,
            source_kind=PLSourceManifestationKind.ELI_STRUCTURED_HTML,
            media_type="text/html",
        ),
        _request(
            publication,
            PLApiResourceKind.TEXT_PDF,
            f"{base}/text.pdf",
            required=False,
            source_kind=PLSourceManifestationKind.ELI_PUBLISHED_PDF,
            media_type="application/pdf",
        ),
        _request(
            publication,
            PLApiResourceKind.OFFICIAL_JOURNAL_LANDING,
            official_journal_landing_locator(publication),
            required=True,
            source_kind=PLSourceManifestationKind.OFFICIAL_ELECTRONIC_JOURNAL_PDF,
            media_type="text/html",
        ),
    ]
    if metadata is not None:
        for text in metadata.texts:
            requests.append(
                _request(
                    publication,
                    PLApiResourceKind.TEXT_FILE,
                    f"{base}/text/{quote(text.kind, safe='')}/{quote(text.file_name, safe='')}",
                    required=True,
                    source_kind=PLSourceManifestationKind.ELI_TEXT_FILE,
                    media_type="application/octet-stream",
                    text_type_code=text.kind,
                    file_name=text.file_name,
                )
            )
    return tuple(requests)


def build_index_request(publisher: str, year: int) -> PLResourceRequest:
    """Plan one year inventory response."""

    publication = None
    locator = f"{SEJM_ELI_ACTS_BASE}/{quote(publisher, safe='')}/{year}"
    return PLResourceRequest(
        request_id=f"index:{publisher}:{year}",
        publication=publication,
        kind=PLApiResourceKind.ACTS_INDEX,
        locator=locator,
        required=True,
        source_kind=PLSourceManifestationKind.ELI_METADATA,
        media_type="application/json",
    )


def build_publishers_request() -> PLResourceRequest:
    """Plan the root publisher/year inventory response."""

    return PLResourceRequest(
        request_id="index:publishers",
        publication=None,
        kind=PLApiResourceKind.PUBLISHERS_INDEX,
        locator=SEJM_ELI_ACTS_BASE,
        required=True,
        source_kind=PLSourceManifestationKind.ELI_METADATA,
        media_type="application/json",
    )


def build_changes_request(*, since: str, limit: int = 500, offset: int = 0) -> PLResourceRequest:
    """Plan one bounded page of the incremental changes feed."""

    if not since:
        raise ValueError("changes feed since timestamp is required")
    if limit < 1 or limit > 500:
        raise ValueError("changes feed limit must be between 1 and 500")
    if offset < 0:
        raise ValueError("changes feed offset must be non-negative")
    query = f"since={quote(since, safe=':')}&limit={limit}&offset={offset}"
    return PLResourceRequest(
        request_id=f"changes:acts:{since}:{limit}:{offset}",
        publication=None,
        kind=PLApiResourceKind.CHANGES_ACTS,
        locator=f"{SEJM_ELI_BASE}/changes/acts?{query}",
        required=True,
        source_kind=PLSourceManifestationKind.ELI_METADATA,
        media_type="application/json",
    )


def plan_poland_changes_sync(
    *,
    since: str,
    pages: int,
    limit: int = 500,
    overlap_seconds: int = 60,
) -> PLChangesSyncPlan:
    """Plan an overlapped, terminally-accounted changes-feed pass.

    The overlap protects against boundary races in the keeper feed; repeated
    publication rows remain observations to deduplicate/account downstream.
    This planner does not claim that the delta feed is a complete inventory.
    """

    if not since:
        raise ValueError("changes sync since timestamp is required")
    if pages < 1:
        raise ValueError("changes sync pages must be positive")
    if overlap_seconds < 1:
        raise ValueError("changes sync overlap_seconds must be positive")
    try:
        parsed = datetime.fromisoformat(since.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("changes sync since must be an ISO timestamp") from exc
    overlap = parsed - timedelta(seconds=overlap_seconds)
    overlap_since = overlap.isoformat().replace("+00:00", "Z")
    requests = tuple(
        build_changes_request(since=overlap_since, limit=limit, offset=page * limit)
        for page in range(pages)
    )
    return PLChangesSyncPlan(
        requested_since=since,
        overlap_since=overlap_since,
        overlap_seconds=overlap_seconds,
        limit=limit,
        pages=requests,
    )


def build_openapi_request() -> PLResourceRequest:
    """Plan the pinned upstream OpenAPI response."""

    return PLResourceRequest(
        request_id="openapi:eli",
        publication=None,
        kind=PLApiResourceKind.OPENAPI,
        locator=SEJM_ELI_OPENAPI_LOCATOR,
        required=True,
        source_kind=PLSourceManifestationKind.ELI_METADATA,
        media_type="text/plain",
    )


def build_official_pdf_request(
    publication: PLPublicationRef,
    locator: str,
) -> PLResourceRequest:
    """Plan a PDF link discovered from an official journal landing page."""

    if not locator:
        raise ValueError("official PDF locator is required")
    return _request(
        publication,
        PLApiResourceKind.OFFICIAL_JOURNAL_PDF,
        locator,
        required=True,
        source_kind=PLSourceManifestationKind.OFFICIAL_ELECTRONIC_JOURNAL_PDF,
        media_type="application/pdf",
        request_suffix=f":sha256={sha256(locator.encode('utf-8')).hexdigest()[:20]}",
    )


def is_official_publication_pdf_link(publication: PLPublicationRef, locator: str) -> bool:
    """Classify a landing-page PDF by its explicit journal publication path.

    Official landing pages also contain site-wide PDFs (for example a privacy
    policy).  Those links remain typed residuals in acquisition; this helper
    only admits a URL whose path is below the exact journal/year/position
    landing path for the publication.
    """

    expected = urlparse(official_journal_landing_locator(publication))
    candidate = urlparse(locator)
    expected_path = expected.path.rstrip("/") + "/"
    return (
        candidate.scheme == expected.scheme
        and candidate.netloc == expected.netloc
        and candidate.path.startswith(expected_path)
        and candidate.path.lower().endswith(".pdf")
    )


class _PdfLinkParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "a":
            return
        href = next((value for key, value in attrs if key.lower() == "href"), None)
        if href is not None and href.lower().split("?", 1)[0].endswith(".pdf"):
            self.links.append(href)


def discover_official_pdf_links(html_bytes: bytes, *, page_locator: str) -> tuple[str, ...]:
    """Return every PDF href on an official journal page; never choose silently."""

    if type(html_bytes) is not bytes:
        raise TypeError("discover_official_pdf_links expects bytes")
    parser = _PdfLinkParser()
    try:
        parser.feed(html_bytes.decode("utf-8", errors="replace"))
    except (AssertionError, ValueError) as exc:
        raise PLApiParseError(
            rule_id="POLAND.JOURNAL.HTML_PARSE",
            path=page_locator,
            reason="official journal landing page could not be scanned for PDF links",
            snippet=html_bytes[:400].decode("utf-8", errors="replace"),
        ) from exc
    links: list[str] = []
    for link in parser.links:
        link = urljoin(page_locator, link)
        if link not in links:
            links.append(link)
    return tuple(links)


__all__ = [
    "DZIENNIK_USTAW_BASE",
    "MONITOR_POLSKI_BASE",
    "PLApiParseError",
    "PLApiResourceKind",
    "PLChangedActRow",
    "PLChangesSyncPlan",
    "PLPublicationIndexRow",
    "PLPublisherIndexRow",
    "PLResourceRequest",
    "POLAND_API_SCHEMA",
    "SEJM_ELI_ACTS_BASE",
    "SEJM_ELI_BASE",
    "SEJM_ELI_OPENAPI_LOCATOR",
    "build_act_resource_requests",
    "build_changes_request",
    "plan_poland_changes_sync",
    "build_index_request",
    "build_publishers_request",
    "build_official_pdf_request",
    "build_openapi_request",
    "discover_official_pdf_links",
    "is_official_publication_pdf_link",
    "official_journal_landing_locator",
    "parse_poland_publication_index_bytes",
    "parse_poland_changes_bytes",
    "parse_poland_publisher_index_bytes",
]
