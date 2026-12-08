"""Bind Riigi Teataja source bytes to an exact archive locator and identity."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

from lxml import etree

from lawvm.core.xml_parse import parse_corpus_xml
from lawvm.estonia.rt_xml import RT_API_ACT_NAMESPACE

if TYPE_CHECKING:
    from farchive import StateSpan

RT_BASE = "https://www.riigiteataja.ee"
RT_API = f"{RT_BASE}/public-api/api/v1"
LEGACY_PUBLICATIONS = f"{RT_BASE}/ilmunud_ilmumas.xml"
LEGACY_DAILY = f"{RT_BASE}/ilmumised_tulemus.xml"
LEGACY_REDACTIONS = f"{RT_BASE}/akti_redaktsioonid.xml"
_LEGACY_ACT_NAMESPACES = frozenset({
    "tyviseadus_1_10.02.2010", "muutmisseadus_1_10.02.2010", "maarus_1_10.02.2010",
    "muutmismaarus_1_10.02.2010", "juurakt_1_10.02.2010",
    "yksikakt_1_10.02.2010",
})
_ATOM_LINK = "{http://www.w3.org/2005/Atom}link"


class RTSourceError(RuntimeError):
    """The requested source is missing, rejected or could not be acquired."""

    def __init__(self, kind: str, locator: str, detail: str = "") -> None:
        self.kind = kind
        self.locator = locator
        self.detail = detail
        super().__init__(f"ee_rt_{kind}: {locator}" + (f": {detail}" if detail else ""))


class RTArchiveReader(Protocol):
    def resolve(self, locator: str) -> StateSpan | None: ...
    def read(self, digest: str) -> bytes | None: ...
    def history(self, locator: str) -> list[StateSpan]: ...


@dataclass(frozen=True, slots=True)
class CheckedRTSpan[T]:
    span: StateSpan
    data: bytes
    value: T
    current: bool


def read_checked_span[T](
    archive: RTArchiveReader, locator: str, decode: Callable[[bytes], T],
) -> CheckedRTSpan[T]:
    """Read the newest valid span without observing or confirming it."""
    current = archive.resolve(locator)
    rejected: RTSourceError | None = None

    def checked(span: StateSpan) -> CheckedRTSpan[T] | None:
        nonlocal rejected
        try:
            data = archive.read(span.digest)
            if data is None:
                raise RTSourceError("missing_blob", locator, span.digest)
            return CheckedRTSpan(span, data, decode(data), current is not None and span.span_id == current.span_id)
        except RTSourceError as exc:
            if rejected is None:
                rejected = exc
            return None

    if current is not None and (result := checked(current)) is not None:
        return result
    for span in archive.history(locator):  # Farchive returns newest first.
        if current is not None and span.span_id == current.span_id:
            continue
        if (result := checked(span)) is not None:
            return result
    if rejected is not None:
        raise rejected
    raise RTSourceError("missing_source", locator)


def legacy_act_locator(revision: str) -> str:
    return f"{RT_BASE}/akt/{revision}.xml"


def api_act_locator(revision: str) -> str:
    return f"{RT_API}/akt/{revision}/blob-xml"


def _decimal(value: str) -> bool:
    return value.isascii() and value.isdecimal()


def _parse_xml(data: bytes, locator: str) -> etree._Element:
    try:
        root = parse_corpus_xml(data)
    except etree.XMLSyntaxError as exc:
        witness = data[:320].decode("utf-8", errors="replace")
        raise RTSourceError("invalid_xml", locator, f"{exc}; response starts {witness!r}") from exc
    if root.getroottree().docinfo.doctype:
        raise RTSourceError("invalid_xml", locator, "document type declarations are not RT source XML")
    return root


def _metadata_values(root: etree._Element, path: str) -> tuple[str, ...]:
    ns = etree.QName(root).namespace
    return tuple((node.text or "").strip() for node in root.findall(f"metaandmed/{path}", {"": ns}))


def act_metadata(root: etree._Element, locator: str, path: str) -> str:
    values = _metadata_values(root, path)
    if len(values) > 1:
        raise RTSourceError("ambiguous_metadata", locator, path)
    return values[0] if values else ""


def _canonical_uuid(value: str) -> bool:
    try:
        return str(UUID(value)) == value
    except ValueError:
        return False


def decode_act_xml(data: bytes, locator: str, revision: str) -> etree._Element:
    root = _parse_xml(data, locator)
    name = etree.QName(root)
    known_namespace = name.namespace in _LEGACY_ACT_NAMESPACES or (
        name.namespace == RT_API_ACT_NAMESPACE and locator == api_act_locator(revision)
    )
    if name.localname != "oigusakt" or not known_namespace:
        raise RTSourceError("invalid_xml", locator, f"expected RT oigusakt, found {name.text}")
    if locator == legacy_act_locator(revision):
        # Held legacy XML uses numeric global IDs (sometimes without a citation,
        # as in 13247639) or a UUID plus a numeric publication reference (129112010003).
        # Copies and exact historical RT links must all agree on the same identity.
        global_ids = _metadata_values(root, "globaalID")
        citations = _metadata_values(root, "avaldamismarge/aktViide")
        global_id = global_ids[0] if global_ids else ""
        same_global_id = all(value == global_id for value in global_ids)
        bound = same_global_id and (global_id == revision or (bool(citations) and _canonical_uuid(global_id))) and all(
            value == revision or rss_act_revision(value) == revision for value in citations
        )
    else:
        global_ids = (act_metadata(root, locator, "globaalID"),)
        citations = (act_metadata(root, locator, "avaldamismarge/aktViide"),)
        bound = global_ids == citations == (revision,)
    if not bound:
        raise RTSourceError("revision_mismatch", locator, f"globaalID={global_ids!r}, aktViide={citations!r}")
    return root


def rss_act_revision(link: str) -> str | None:
    for prefix in (f"{RT_BASE}/akt/", "http://www.riigiteataja.ee/akt/"):
        if link.startswith(prefix):
            revision = link[len(prefix):]
            return revision if _decimal(revision) else None
    return None


def legacy_xml_decoder(archive: RTArchiveReader, locator: str) -> Callable[[bytes], etree._Element]:
    """Select the source format from a supported RT XML route, before transport."""
    revision = locator.removeprefix(f"{RT_BASE}/akt/").removesuffix(".xml")
    if _decimal(revision) and locator == legacy_act_locator(revision):
        return lambda data: decode_act_xml(data, locator, revision)

    url = urlsplit(locator)
    base = f"{url.scheme}://{url.netloc}{url.path}"
    query = parse_qs(url.query, keep_blank_values=True)
    group: str | None = None
    if locator == LEGACY_PUBLICATIONS:
        self_links = (locator,)
    elif base == LEGACY_DAILY and not url.fragment and set(query) == {"kpv", "rtOsaId"} and all(
        len(values) == 1 and values[0] for values in query.values()
    ):
        # The observed legacy day RSS advertises its HTML view as its self link.
        self_links = (locator, f"{LEGACY_DAILY.removesuffix('.xml')}.html?{url.query}")
    elif base == LEGACY_REDACTIONS and not url.fragment and set(query) == {"grupiId"} and (
        len(query["grupiId"]) == 1 and _decimal(query["grupiId"][0])
    ):
        group = query["grupiId"][0]
        self_links = (locator,)
    else:
        raise RTSourceError("unsupported_xml_locator", locator)

    def decode(data: bytes) -> etree._Element:
        root = _parse_xml(data, locator)
        channels = root.findall("channel")
        if root.tag != "rss" or root.get("version") != "2.0" or len(channels) != 1:
            raise RTSourceError("invalid_feed", locator, "expected an RT RSS 2.0 channel")
        channel = channels[0]
        declared = [link.get("href") for link in channel.findall(_ATOM_LINK) if link.get("rel") == "self"]
        if declared:
            if len(declared) != 1 or declared[0] not in self_links:
                raise RTSourceError("feed_identity_mismatch", locator, f"RSS self link {declared!r}")
        elif group is None:
            raise RTSourceError("feed_identity_mismatch", locator, "missing RSS self link")
        if group is not None:
            # Older redaction RSS has no self link. Bind it through independently
            # identified archived acts; an unheld reference remains discovery only.
            witnessed = bool(declared)
            for item in channel.findall("item"):
                rid = rss_act_revision(item.findtext("link", ""))
                if rid is None:
                    raise RTSourceError("invalid_feed", locator, "redaction item has no RT act link")
                try:
                    act = read_rt_act(archive, rid)
                except RTSourceError:
                    continue
                if act_metadata(act.value, act.span.locator, "terviktekstiGrupiID") != group:
                    raise RTSourceError("feed_identity_mismatch", locator, f"revision {rid} does not belong to group {group}")
                witnessed = True
            if not witnessed:
                raise RTSourceError("feed_identity_unverified", locator, "no RSS self link or archived member of this group")
        return channel

    return decode


def read_legacy_rt_xml(archive: RTArchiveReader, locator: str) -> CheckedRTSpan[etree._Element]:
    return read_checked_span(archive, locator, legacy_xml_decoder(archive, locator))


def read_rt_act(archive: RTArchiveReader, revision: str) -> CheckedRTSpan[etree._Element]:
    """Read an exact revision from the API XML lane, then the legacy XML lane."""
    if not _decimal(revision):
        raise RTSourceError("invalid_revision", revision, "expected a numeric aktViide")
    api_url = api_act_locator(revision)
    try:
        return read_checked_span(archive, api_url, lambda data: decode_act_xml(data, api_url, revision))
    except RTSourceError as api_error:
        legacy_url = legacy_act_locator(revision)
        try:
            return read_legacy_rt_xml(archive, legacy_url)
        except RTSourceError as legacy_error:
            if api_error.kind == "missing_source":
                raise legacy_error from api_error
            raise RTSourceError(api_error.kind, api_url, f"{api_error.detail}; legacy: {legacy_error}") from api_error
