"""Shared helpers for Finland consolidated-oracle artifact identity.

These helpers separate:
- locator claim: the finlex:// path we fetched or imported
- embedded identity: what the XML payload says via FRBR metadata

Callers should use the embedded identity to derive canonical versioned aliases,
while retaining the original locator when it is useful as an observation claim.
"""

from dataclasses import dataclass
import datetime as dt
import re
from enum import StrEnum
from collections.abc import Iterable
from lxml import etree

from lawvm.core.named_swallow import build_named_swallow_finding, log_emitter
from lawvm.core.xml_parse import parse_corpus_xml
from lawvm.finland.helpers import _parse_iso_date

_CONSOLIDATED_LOCATOR_RE = re.compile(
    r"^finlex://(?P<namespace>sd-cons|sd-cons-old)/(?P<sid>\d{4}/[^/]+)/(?P<lang>[^@/]+)"
    r"(?:@(?P<version>[^/]+))?/(?P<rest>.+)$"
)
_FRBRTHIS_VERSION_RE = re.compile(r"/(?P<lang>[a-z]{3})@(?P<version>\d{8})/")
_WS_BYTES = b" \t\r\n"
_NAME_START_BYTES = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz_"
_NAME_CONTINUE_BYTES = _NAME_START_BYTES + b"0123456789.-:"
_UTF8_BOM = b"\xef\xbb\xbf"
# XML 1.0 Char, restricted to bytes. Non-ASCII bytes still need a UTF-8 check.
_PERMITTED_XML_BYTES = bytes(byte for byte in range(256) if byte in (9, 10, 13) or byte >= 32)
_UTF_FAMILY_ENCODINGS = frozenset({"utf-8", "utf8", "us-ascii", "ascii"})


@dataclass(frozen=True)
class ConsolidatedLocatorParts:
    namespace: str
    sid: str
    lang: str
    version: str
    rest: str


@dataclass(frozen=True)
class ConsolidatedXmlIdentity:
    embedded_frbrthis: str = ""
    embedded_version_tag: str = ""
    date_consolidated: dt.date | None = None


@dataclass(frozen=True)
class ConsolidatedArtifactRecord:
    locator: str
    namespace: str
    sid: str
    lang: str
    path_version: str
    embedded_version_tag: str
    date_consolidated: dt.date | None


@dataclass(frozen=True, slots=True, order=True)
class ConsolidatedLocatorSortKey:
    """Named ordering key for consolidated-artifact identity selection."""

    embedded_version_score: int
    consolidated_date_score: int
    namespace_score: int
    path_identity_match: int
    path_version_score: int
    locator: str


class ConsolidatedSelectionMode(StrEnum):
    """Explicit selector modes for consolidated-oracle comparison use."""

    EXACT_EMBEDDED_VERSION = "exact_embedded_version"
    LATEST_CACHED_EDITORIAL = "latest_cached_editorial"
    BENCH_COMPARABLE = "bench_comparable"
    DATE_CONSOLIDATED_AT_OR_BEFORE = "date_consolidated_at_or_before"


@dataclass(frozen=True)
class ConsolidatedArtifactSelector:
    """Typed selector for cached consolidated artifacts.

    The selector uses payload identity fields only:
    - embedded_version_tag for amendment/version identity
    - date_consolidated for consolidation cutoffs

    Path suffixes may still be recorded as observations, but they do not
    determine which artifact is authoritative.
    """

    mode: ConsolidatedSelectionMode
    version_tag: str = ""
    date_consolidated: dt.date | None = None

    @classmethod
    def exact_embedded_version(cls, version_tag: str) -> "ConsolidatedArtifactSelector":
        if not version_tag:
            raise ValueError("version_tag is required for exact consolidated selection")
        return cls(
            mode=ConsolidatedSelectionMode.EXACT_EMBEDDED_VERSION,
            version_tag=version_tag,
        )

    @classmethod
    def latest_cached_editorial(cls) -> "ConsolidatedArtifactSelector":
        return cls(mode=ConsolidatedSelectionMode.LATEST_CACHED_EDITORIAL)

    @classmethod
    def bench_comparable(cls) -> "ConsolidatedArtifactSelector":
        """Prefer the latest self-comparable cached editorial artifact.

        Bench comparison wants an oracle artifact whose embedded amendment id is
        actually commensurable with that artifact's ``dateConsolidated``. The
        concrete fallback policy lives in the Finland access layer, not in raw
        path ordering.
        """
        return cls(mode=ConsolidatedSelectionMode.BENCH_COMPARABLE)

    @classmethod
    def date_consolidated_at_or_before(
        cls,
        cutoff: dt.date,
    ) -> "ConsolidatedArtifactSelector":
        return cls(
            mode=ConsolidatedSelectionMode.DATE_CONSOLIDATED_AT_OR_BEFORE,
            date_consolidated=cutoff,
        )


def parse_consolidated_locator(locator: str) -> ConsolidatedLocatorParts | None:
    """Return parsed parts for a consolidated finlex:// locator."""
    match = _CONSOLIDATED_LOCATOR_RE.match(locator)
    if match is None:
        return None
    return ConsolidatedLocatorParts(
        namespace=match.group("namespace"),
        sid=match.group("sid"),
        lang=match.group("lang"),
        version=match.group("version") or "",
        rest=match.group("rest"),
    )


def consolidated_family_key(locator: str) -> tuple[str, str, str] | None:
    """Return the source-family key used to keep sibling assets aligned."""
    parts = parse_consolidated_locator(locator)
    if parts is None:
        return None
    return (parts.sid, parts.lang, parts.version)


def _preferred_langs(preferred_lang: str | None) -> tuple[str, ...]:
    ordered: list[str] = []
    if preferred_lang:
        ordered.append(preferred_lang)
    if "fin" not in ordered:
        ordered.append("fin")
    return tuple(ordered)


_PREDEFINED_XML_ENTITIES = {
    "amp": "&",
    "lt": "<",
    "gt": ">",
    "quot": '"',
    "apos": "'",
}
_DECIMAL_DIGITS = "0123456789"
_HEX_DIGITS = "0123456789abcdefABCDEF"


def _xml_char_text(code: int) -> str | None:
    """Return one XML 1.0 Char, or None when libxml rejects the reference."""
    if (
        code in (0x9, 0xA, 0xD)
        or 0x20 <= code <= 0xD7FF
        or 0xE000 <= code <= 0xFFFD
        or 0x10000 <= code <= 0x10FFFF
    ):
        return chr(code)
    return None


def _expand_xml_reference(token: str) -> str | None:
    """Expand one predefined entity or numeric character reference.

    ``&#x`` is hex only with a lowercase ``x``; ``&#X`` is not a character
    reference. None means this token is not proven equal to ``parse_corpus_xml``.
    """
    if not token:
        return None
    if token[0] != "#":
        return _PREDEFINED_XML_ENTITIES.get(token)
    if len(token) < 2:
        return None
    if token[1] == "x":
        digits = token[2:]
        alphabet = _HEX_DIGITS
        base = 16
    elif token[1] in _DECIMAL_DIGITS:
        digits = token[1:]
        alphabet = _DECIMAL_DIGITS
        base = 10
    else:
        return None
    if not digits or any(char not in alphabet for char in digits):
        return None
    return _xml_char_text(int(digits, base))


def _decode_xml_attribute(raw: str) -> str | None:
    """Decode an attribute value the way ``parse_corpus_xml`` does.

    Literal tab, CR, and LF are normalized by the parser and are not decoded
    here. An unproved reference returns None so the caller parses the document
    instead of guessing the identity text.
    """
    parts: list[str] = []
    index = 0
    limit = len(raw)
    while index < limit:
        char = raw[index]
        if char in "\t\r\n":
            return None
        if char != "&":
            parts.append(char)
            index += 1
            continue
        semicolon = raw.find(";", index + 1)
        if semicolon < 0:
            return None
        expanded = _expand_xml_reference(raw[index + 1 : semicolon])
        if expanded is None:
            return None
        parts.append(expanded)
        index = semicolon + 1
    return "".join(parts)


def _select_version_from_candidates(
    candidates: list[tuple[str, str, str]],
    preferred_langs: tuple[str, ...],
) -> tuple[str, str]:
    for lang in preferred_langs:
        for candidate_lang, candidate_version, candidate_value in candidates:
            if candidate_lang == lang:
                return candidate_value, candidate_version
    if candidates:
        _candidate_lang, candidate_version, candidate_value = candidates[0]
        return candidate_value, candidate_version
    return "", ""


@dataclass
class _ExpressionVersion:
    """First descendant language and version inside one FRBRExpression."""

    lang: str | None = None
    version: str | None = None


@dataclass(frozen=True)
class _ScannedConsolidatedMetadata:
    """FRBR fields read from element markup, not from comment or CDATA text."""

    frbrthis_values: tuple[str, ...]
    expression_versions: tuple[tuple[str, str], ...]
    date_consolidated: dt.date | None


def _xml_bytes_are_proven(xml_bytes: bytes) -> bool:
    """Return whether these bytes can be read as UTF-8 XML 1.0 character data."""
    if xml_bytes.translate(None, _PERMITTED_XML_BYTES):
        return False
    # U+FFFE and U+FFFF are valid UTF-8 and illegal XML characters.
    if b"\xef\xbf\xbe" in xml_bytes or b"\xef\xbf\xbf" in xml_bytes:
        return False
    try:
        xml_bytes.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


def _split_qname(qname: str) -> tuple[str, str]:
    if ":" not in qname:
        return "", qname
    prefix, local = qname.split(":", 1)
    return prefix, local


def _read_name(data: bytes, index: int) -> tuple[str, int] | None:
    """Return one ASCII XML Name, or None when the name is not proven."""
    limit = len(data)
    if index >= limit or data[index] not in _NAME_START_BYTES:
        return None
    end = index + 1
    while end < limit and data[end] in _NAME_CONTINUE_BYTES:
        end += 1
    if end < limit and data[end] >= 128:
        return None
    token = data[index:end].decode("ascii")
    if token.startswith(":") or token.endswith(":") or token.count(":") > 1:
        return None
    return token, end


def _read_start_tag(
    data: bytes,
    index: int,
) -> tuple[str, list[tuple[str, str]], int, bool] | None:
    """Return the start tag's name, decoded attributes, end index, and emptiness.

    Attribute values keep quoted ``>`` and character references. ``<`` inside a
    value, an unknown reference, or a duplicate name is not proven equal to
    ``parse_corpus_xml``.
    """
    named = _read_name(data, index + 1)
    if named is None:
        return None
    name, cursor = named
    attrs: list[tuple[str, str]] = []
    seen: set[str] = set()
    limit = len(data)
    while True:
        while cursor < limit and data[cursor] in _WS_BYTES:
            cursor += 1
        if cursor >= limit:
            return None
        if data.startswith(b"/>", cursor):
            return name, attrs, cursor + 2, True
        if data[cursor] == ord(">"):
            return name, attrs, cursor + 1, False
        attr_named = _read_name(data, cursor)
        if attr_named is None:
            return None
        attr_name, cursor = attr_named
        if attr_name in seen:
            return None
        seen.add(attr_name)
        while cursor < limit and data[cursor] in _WS_BYTES:
            cursor += 1
        if cursor >= limit or data[cursor] != ord("="):
            return None
        cursor += 1
        while cursor < limit and data[cursor] in _WS_BYTES:
            cursor += 1
        if cursor >= limit or data[cursor] not in (ord('"'), ord("'")):
            return None
        quote = data[cursor]
        cursor += 1
        value_start = cursor
        while cursor < limit and data[cursor] != quote:
            if data[cursor] == ord("<"):
                return None
            cursor += 1
        if cursor >= limit:
            return None
        try:
            raw_value = data[value_start:cursor].decode("utf-8")
        except UnicodeDecodeError:
            return None
        decoded = _decode_xml_attribute(raw_value)
        if decoded is None:
            return None
        attrs.append((attr_name, decoded))
        cursor += 1


def _read_end_tag(data: bytes, index: int) -> tuple[str, int] | None:
    named = _read_name(data, index + 2)
    if named is None:
        return None
    name, cursor = named
    limit = len(data)
    while cursor < limit and data[cursor] in _WS_BYTES:
        cursor += 1
    if cursor >= limit or data[cursor] != ord(">"):
        return None
    return name, cursor + 1


def _skip_comment(data: bytes, index: int) -> int | None:
    end = data.find(b"-->", index + 4)
    if end < 0 or b"--" in data[index + 4 : end]:
        return None
    return end + 3


def _skip_cdata(data: bytes, index: int) -> int | None:
    end = data.find(b"]]>", index + 9)
    if end < 0:
        return None
    return end + 3


def _skip_pi(data: bytes, index: int) -> tuple[bytes, int] | None:
    end = data.find(b"?>", index + 2)
    if end < 0:
        return None
    return data[index + 2 : end], end + 2


def _skip_text_reference(data: bytes, index: int) -> int | None:
    semicolon = data.find(b";", index + 1)
    if semicolon < 0:
        return None
    try:
        token = data[index + 1 : semicolon].decode("ascii")
    except UnicodeDecodeError:
        return None
    if _expand_xml_reference(token) is None:
        return None
    return semicolon + 1


def _declaration_encoding_unproved(body: bytes) -> bool:
    parsed = _read_start_tag(b"<x" + body[3:] + b">", 0)
    if parsed is None:
        return True
    _name, attrs, _end, _empty = parsed
    encoding = ""
    for name, value in attrs:
        if name == "encoding":
            encoding = value.strip().lower()
    if not encoding:
        return False
    return encoding not in _UTF_FAMILY_ENCODINGS


def _pi_blocks_fast_path(body: bytes, *, at_document_start: bool) -> bool:
    is_declaration = body.startswith(b"xml") and (len(body) == 3 or body[3] in _WS_BYTES)
    if not is_declaration:
        return False
    if not at_document_start:
        return True
    return _declaration_encoding_unproved(body)


def _bindings_for(parent: set[str], attrs: list[tuple[str, str]]) -> set[str] | None:
    bound = set(parent)
    for name, value in attrs:
        if not name.startswith("xmlns:"):
            continue
        prefix = name[6:]
        if not prefix or prefix in {"xml", "xmlns"} or not value:
            return None
        bound.add(prefix)
    return bound


def _prefixes_are_bound(qname: str, attrs: list[tuple[str, str]], bound: set[str]) -> bool:
    prefix, _local = _split_qname(qname)
    if prefix == "xmlns" or (prefix and prefix not in bound):
        return False
    for name, _value in attrs:
        if name == "xmlns" or name.startswith("xmlns:"):
            continue
        attr_prefix, _attr_local = _split_qname(name)
        if attr_prefix == "xmlns" or (attr_prefix and attr_prefix not in bound):
            return False
    return True


def _plain_attributes(attrs: list[tuple[str, str]]) -> dict[str, str]:
    return {name: value for name, value in attrs if ":" not in name}


def _outside_text_ok(segment: bytes) -> bool:
    return not segment.strip(_WS_BYTES) and b"]]>" not in segment


def _scan_consolidated_markup(xml_bytes: bytes) -> _ScannedConsolidatedMetadata | None:
    """Read live FRBR elements, skipping comment, CDATA, and PI text.

    None means the byte scan is not proven equivalent to ``parse_corpus_xml``.
    Callers then parse. Comment and CDATA text are never returned as elements.
    """
    if xml_bytes.startswith((b"\xff\xfe", b"\xfe\xff")) or not _xml_bytes_are_proven(xml_bytes):
        return None
    data = xml_bytes
    limit = len(data)
    index = len(_UTF8_BOM) if data.startswith(_UTF8_BOM) else 0
    document_start = index
    stack: list[str] = []
    bound_stack: list[set[str]] = [{"xml"}]
    expr_open: list[_ExpressionVersion] = []
    expr_slots: list[_ExpressionVersion] = []
    frbrthis_values: list[str] = []
    date_consolidated: dt.date | None = None
    seen_consolidated_date = False
    root_done = False
    next_tag = -1

    while index < limit:
        if data[index] not in (ord("<"), ord("&")):
            # Retain the next tag across text references, and search for a
            # reference only before that tag. Neither search revisits a suffix
            # after each intervening tag or entity.
            if next_tag < index:
                next_tag = data.find(b"<", index)
                if next_tag < 0:
                    next_tag = limit
            reference = data.find(b"&", index, next_tag)
            markup = reference if reference >= 0 else next_tag
            segment = data[index:markup]
            if stack:
                if b"]]>" in segment:
                    return None
            elif not _outside_text_ok(segment):
                return None
            index = markup
            continue
        if data[index] == ord("&"):
            if not stack:
                return None
            reference_end = _skip_text_reference(data, index)
            if reference_end is None:
                return None
            index = reference_end
            continue
        if data.startswith(b"<!--", index):
            comment_end = _skip_comment(data, index)
            if comment_end is None:
                return None
            index = comment_end
            continue
        if data.startswith(b"<![CDATA[", index):
            cdata_end = _skip_cdata(data, index)
            if cdata_end is None:
                return None
            index = cdata_end
            continue
        if data.startswith(b"<!", index):
            return None
        if data.startswith(b"<?", index):
            skipped = _skip_pi(data, index)
            if skipped is None:
                return None
            body, pi_end = skipped
            if _pi_blocks_fast_path(body, at_document_start=index == document_start):
                return None
            index = pi_end
            continue
        if data.startswith(b"</", index):
            ended = _read_end_tag(data, index)
            if ended is None or not stack or stack[-1] != ended[0]:
                return None
            qname, index = ended
            stack.pop()
            bound_stack.pop()
            if _split_qname(qname)[1] == "FRBRExpression":
                if not expr_open:
                    return None
                expr_open.pop()
            if not stack:
                root_done = True
            continue

        started = _read_start_tag(data, index)
        if started is None:
            return None
        qname, attrs, index, self_closing = started
        bound = _bindings_for(bound_stack[-1], attrs)
        if bound is None or not _prefixes_are_bound(qname, attrs, bound):
            return None
        if self_closing:
            if not stack:
                if root_done:
                    return None
                root_done = True
        else:
            if not stack and root_done:
                return None
            stack.append(qname)
            bound_stack.append(bound)

        local = _split_qname(qname)[1]
        plain = _plain_attributes(attrs)
        if local == "FRBRExpression" and not self_closing:
            frame = _ExpressionVersion()
            expr_slots.append(frame)
            expr_open.append(frame)
        elif local == "FRBRlanguage":
            lang = (plain.get("language") or "").strip()
            for frame in expr_open:
                if frame.lang is None:
                    frame.lang = lang
        elif local == "FRBRversionNumber":
            version = (plain.get("value") or "").strip()
            for frame in expr_open:
                if frame.version is None:
                    frame.version = version
        elif local == "FRBRthis":
            value = (plain.get("value") or "").strip()
            if value:
                frbrthis_values.append(value)
        elif (
            local == "FRBRdate"
            and not seen_consolidated_date
            and plain.get("name") == "dateConsolidated"
        ):
            seen_consolidated_date = True
            date_consolidated = _parse_iso_date(plain.get("date"))

    if stack:
        return None
    expression_versions = tuple(
        (frame.lang, frame.version)
        for frame in expr_slots
        if frame.lang and frame.version is not None and frame.version.isdigit() and len(frame.version) == 8
    )
    return _ScannedConsolidatedMetadata(
        frbrthis_values=tuple(frbrthis_values),
        expression_versions=expression_versions,
        date_consolidated=date_consolidated,
    )


def _fast_consolidated_xml_identity(
    xml_bytes: bytes,
    *,
    preferred_lang: str | None = None,
) -> ConsolidatedXmlIdentity | None:
    # Every attribute is decoded by the scan, including version fields that do
    # not win selection, so an unproved reference cannot be skipped.
    scanned = _scan_consolidated_markup(xml_bytes)
    if scanned is None:
        return None
    preferred_langs = _preferred_langs(preferred_lang)
    frbrthis_candidates: list[tuple[str, str, str]] = []
    for value in scanned.frbrthis_values:
        match = _FRBRTHIS_VERSION_RE.search(value)
        if match is None:
            continue
        frbrthis_candidates.append((match.group("lang"), match.group("version"), value))
    embedded_frbrthis, embedded_version_tag = _select_version_from_candidates(
        frbrthis_candidates,
        preferred_langs,
    )
    if not embedded_version_tag:
        expression_candidates = [
            (lang, version, "") for lang, version in scanned.expression_versions
        ]
        _frbrthis, embedded_version_tag = _select_version_from_candidates(
            expression_candidates,
            preferred_langs,
        )
    if not (embedded_frbrthis or embedded_version_tag or scanned.date_consolidated):
        return None
    return ConsolidatedXmlIdentity(
        embedded_frbrthis=embedded_frbrthis,
        embedded_version_tag=embedded_version_tag,
        date_consolidated=scanned.date_consolidated,
    )


def extract_consolidated_xml_identity(
    xml_bytes: bytes,
    *,
    preferred_lang: str | None = None,
) -> ConsolidatedXmlIdentity:
    """Extract embedded identity fields from a consolidated main.xml payload."""
    fast_identity = _fast_consolidated_xml_identity(
        xml_bytes,
        preferred_lang=preferred_lang,
    )
    if fast_identity is not None:
        return fast_identity

    # ``etree.fromstring`` can raise two families: malformed-XML parse errors
    # (``etree.XMLSyntaxError``/``etree.ParseError``) which are expected and
    # signal "skip embedded-identity extraction" — these still return the
    # empty ``ConsolidatedXmlIdentity`` default cleanly. Any OTHER exception
    # (encoding error, segfault on huge payloads, allocator error) is an
    # unexpected swallow: previously ``except Exception: return ...`` silently
    # swallowed to empty identity. Now per AGENTS.md §1.10 the non-ParseError
    # branch routes through ``build_named_swallow_finding`` + ``log_emitter``
    # so a typed Finding is logged at WARNING with the offending XML head as
    # ``clause_text`` (truncated 400 chars).
    try:
        root = parse_corpus_xml(xml_bytes)
    except etree.ParseError:
        return ConsolidatedXmlIdentity()
    except Exception as exc:
        # log_emitter sanctioned (iter3 W2 §3.2 STOP-and-report):
        # ``extract_consolidated_xml_identity`` has 5+ production callers
        # (``scripts/backfill_finlex_consolidated_versions.py:110``,
        # ``finlex_api.py:248``, ``import_zip.py:433``, ``consolidated_artifacts.py:547/647``,
        # plus tests). Threading ``findings_out`` would require non-trivial
        # arg-passing through all 5+ call sites, and the production callers
        # themselves have no per-statute findings accumulator in scope (they
        # call from acquisition/import scripts, not the compile fold). Per
        # ``core/named_swallow.py`` docstring's IO/utility-boundary sanctioned
        # use, the swallow stays on log_emitter (stderr WARNING) — Wave-N+1
        # work forwards to ARCHITECTURE_LEAK_LEDGER.
        log_emitter()(
            build_named_swallow_finding(
                rule_id="fi_consolidated_artifacts_extract_identity_fromstring",
                exception=exc,
                op_id=None,
                clause_text=(
                    xml_bytes[:400].decode("utf-8", errors="replace")
                    if xml_bytes
                    else ""
                ),
                jurisdiction="fi",
                source_artifact=None,
            )
        )
        return ConsolidatedXmlIdentity()

    embedded_frbrthis = ""
    embedded_version_tag = ""
    date_consolidated: dt.date | None = None
    preferred_langs = _preferred_langs(preferred_lang)

    frbrthis_candidates: list[tuple[str, str, str]] = []
    for element in root.findall(".//{*}FRBRthis"):
        value = (element.get("value") or "").strip()
        if not value:
            continue
        match = _FRBRTHIS_VERSION_RE.search(value)
        if match is None:
            continue
        frbrthis_candidates.append((match.group("lang"), match.group("version"), value))

    for lang in preferred_langs:
        for candidate_lang, candidate_version, candidate_value in frbrthis_candidates:
            if candidate_lang == lang:
                embedded_frbrthis = candidate_value
                embedded_version_tag = candidate_version
                break
        if embedded_version_tag:
            break

    if not embedded_version_tag and frbrthis_candidates:
        candidate_lang, candidate_version, candidate_value = frbrthis_candidates[0]
        del candidate_lang
        embedded_frbrthis = candidate_value
        embedded_version_tag = candidate_version

    if not embedded_version_tag:
        expression_candidates: list[tuple[str, str]] = []
        for expression in root.findall(".//{*}FRBRExpression"):
            lang_el = expression.find(".//{*}FRBRlanguage")
            version_el = expression.find(".//{*}FRBRversionNumber")
            if lang_el is None or version_el is None:
                continue
            lang = (lang_el.get("language") or "").strip()
            value = (version_el.get("value") or "").strip()
            if not (lang and value.isdigit() and len(value) == 8):
                continue
            expression_candidates.append((lang, value))

        for lang in preferred_langs:
            for candidate_lang, candidate_version in expression_candidates:
                if candidate_lang == lang:
                    embedded_version_tag = candidate_version
                    break
            if embedded_version_tag:
                break

        if not embedded_version_tag and expression_candidates:
            embedded_version_tag = expression_candidates[0][1]

    for element in root.findall(".//{*}FRBRdate"):
        if element.get("name") != "dateConsolidated":
            continue
        date_consolidated = _parse_iso_date(element.get("date"))
        break

    return ConsolidatedXmlIdentity(
        embedded_frbrthis=embedded_frbrthis,
        embedded_version_tag=embedded_version_tag,
        date_consolidated=date_consolidated,
    )


def canonical_consolidated_locator(
    locator: str,
    *,
    version_tag: str,
) -> str:
    """Return the canonical versioned sd-cons locator for a consolidated artifact."""
    parts = parse_consolidated_locator(locator)
    if parts is None:
        raise ValueError(f"not a consolidated finlex locator: {locator}")
    if not version_tag:
        raise ValueError(f"missing consolidated embedded version for locator: {locator}")
    return build_canonical_consolidated_locator(
        sid=parts.sid,
        lang=parts.lang,
        version_tag=version_tag,
        rest=parts.rest,
    )


def build_canonical_consolidated_locator(
    *,
    sid: str,
    lang: str,
    version_tag: str,
    rest: str,
) -> str:
    """Build a canonical versioned sd-cons locator for a consolidated artifact."""
    if not version_tag:
        raise ValueError(f"missing consolidated embedded version for {sid}")
    return f"finlex://sd-cons/{sid}/{lang}@{version_tag}/{rest}"


def build_consolidated_main_locator(
    *,
    sid: str,
    lang: str,
    version_tag: str,
) -> str:
    """Build a canonical versioned consolidated main.xml locator."""
    return build_canonical_consolidated_locator(
        sid=sid,
        lang=lang,
        version_tag=version_tag,
        rest="main.xml",
    )


def build_consolidated_corrigendum_locator(
    *,
    sid: str,
    lang: str,
    version_tag: str,
    filename: str,
) -> str:
    """Build a canonical versioned consolidated corrigendum-media locator."""
    return build_canonical_consolidated_locator(
        sid=sid,
        lang=lang,
        version_tag=version_tag,
        rest=f"media/corrigenda/{filename}",
    )


def build_consolidated_family_glob(
    *,
    namespace: str = "sd-cons",
    sid: str | None = None,
) -> str:
    """Build a glob for one consolidated namespace or statute family."""
    prefix = f"finlex://{namespace}/{sid}" if sid else f"finlex://{namespace}"
    return f"{prefix}/%"


def build_versioned_consolidated_main_glob(
    *,
    namespace: str = "sd-cons",
    sid: str | None = None,
    lang: str = "fin",
) -> str:
    """Build a glob for versioned consolidated main.xml locators."""
    sid_part = sid if sid is not None else "%"
    return f"finlex://{namespace}/{sid_part}/{lang}@%/main.xml"


def build_versioned_consolidated_corrigendum_glob(
    *,
    namespace: str = "sd-cons",
    sid: str,
    lang: str = "fin",
    filename: str,
) -> str:
    """Build a glob for versioned consolidated corrigendum-media locators."""
    return (
        f"finlex://{namespace}/{sid}/{lang}@%/media/corrigenda/{filename}"
    )


def build_missing_consolidated_locator(
    *,
    sid: str,
    lang: str = "fin",
) -> str:
    """Build the negative-cache locator for a missing consolidated artifact."""
    return f"finlex://missing/sd-cons/{sid}/{lang}/main.xml"


def build_consolidated_listing_locator(sid: str) -> str:
    """Build the cache locator for one statute's consolidated PIT listing."""
    year, num = sid.split("/", 1)
    return f"finlex://sd-cons/{year}/{num}/pit-listing"


def parse_versioned_consolidated_main_locator(
    locator: str,
    *,
    namespace: str = "sd-cons",
    lang: str | None = None,
) -> ConsolidatedLocatorParts | None:
    """Parse a canonical versioned consolidated main.xml locator."""
    parts = parse_consolidated_locator(locator)
    if parts is None:
        return None
    if parts.namespace != namespace or parts.rest != "main.xml" or not parts.version:
        return None
    if lang is not None and parts.lang != lang:
        return None
    return parts


def parse_consolidated_corrigendum_locator(
    locator: str,
    *,
    namespace: str = "sd-cons",
    lang: str | None = None,
    filename: str | None = None,
) -> ConsolidatedLocatorParts | None:
    """Parse a canonical consolidated corrigendum-media locator."""
    parts = parse_consolidated_locator(locator)
    if parts is None or parts.namespace != namespace or not parts.version:
        return None
    if lang is not None and parts.lang != lang:
        return None
    if not parts.rest.startswith("media/corrigenda/"):
        return None
    if filename is not None and parts.rest != f"media/corrigenda/{filename}":
        return None
    return parts


def path_version_tag(locator: str) -> str:
    parts = parse_consolidated_locator(locator)
    if parts is None:
        return ""
    return parts.version


def artifact_record(locator: str, xml_bytes: bytes) -> ConsolidatedArtifactRecord:
    parts = parse_consolidated_locator(locator)
    identity = extract_consolidated_xml_identity(
        xml_bytes,
        preferred_lang=parts.lang if parts is not None else None,
    )
    return ConsolidatedArtifactRecord(
        locator=locator,
        namespace=parts.namespace if parts is not None else "",
        sid=parts.sid if parts is not None else "",
        lang=parts.lang if parts is not None else "",
        path_version=parts.version if parts is not None else "",
        embedded_version_tag=identity.embedded_version_tag,
        date_consolidated=identity.date_consolidated,
    )


def _selection_sort_key(
    record: ConsolidatedArtifactRecord,
    selector: ConsolidatedArtifactSelector,
) -> tuple[int, int, int, str]:
    """Return an ordering key for a record under an explicit selector."""
    namespace_score = int(record.namespace == "sd-cons")
    version_score = _version_score(record.embedded_version_tag)
    date_score = _date_score(record.date_consolidated)

    if selector.mode == ConsolidatedSelectionMode.EXACT_EMBEDDED_VERSION:
        return (date_score, namespace_score, version_score, record.locator)

    if selector.mode == ConsolidatedSelectionMode.DATE_CONSOLIDATED_AT_OR_BEFORE:
        return (date_score, version_score, namespace_score, record.locator)

    if selector.mode == ConsolidatedSelectionMode.BENCH_COMPARABLE:
        return (version_score, date_score, namespace_score, record.locator)

    return (version_score, date_score, namespace_score, record.locator)


def record_matches_selector(
    record: ConsolidatedArtifactRecord,
    selector: ConsolidatedArtifactSelector,
) -> bool:
    """Return True when the record is eligible for the explicit selector."""
    if selector.mode == ConsolidatedSelectionMode.EXACT_EMBEDDED_VERSION:
        return record.embedded_version_tag == selector.version_tag
    if selector.mode == ConsolidatedSelectionMode.DATE_CONSOLIDATED_AT_OR_BEFORE:
        return (
            record.date_consolidated is not None
            and selector.date_consolidated is not None
            and record.date_consolidated <= selector.date_consolidated
        )
    if selector.mode == ConsolidatedSelectionMode.BENCH_COMPARABLE:
        return bool(record.embedded_version_tag)
    return bool(record.embedded_version_tag)


def select_consolidated_record(
    records: Iterable[ConsolidatedArtifactRecord],
    selector: ConsolidatedArtifactSelector | None = None,
) -> ConsolidatedArtifactRecord | None:
    """Select one consolidated record by explicit authority rules."""
    selector = selector or ConsolidatedArtifactSelector.latest_cached_editorial()
    best: ConsolidatedArtifactRecord | None = None
    best_key: tuple[int, int, int, str] | None = None
    for record in records:
        if not record_matches_selector(record, selector):
            continue
        key = _selection_sort_key(record, selector)
        if best_key is None or key > best_key:
            best_key = key
            best = record
    return best


def _version_score(version: str) -> int:
    return int(version) if version.isdigit() else -1


def _date_score(date_value: dt.date | None) -> int:
    return date_value.toordinal() if date_value is not None else -1


def consolidated_locator_sort_key(
    locator: str,
    xml_bytes: bytes | None,
) -> ConsolidatedLocatorSortKey:
    """Sort consolidated artifacts by parsed identity and consolidation metadata."""
    record = artifact_record(locator, xml_bytes or b"")
    namespace_score = int(record.namespace == "sd-cons")
    path_matches_identity = int(
        bool(record.embedded_version_tag)
        and record.path_version == record.embedded_version_tag
    )
    return ConsolidatedLocatorSortKey(
        embedded_version_score=_version_score(record.embedded_version_tag),
        consolidated_date_score=_date_score(record.date_consolidated),
        namespace_score=namespace_score,
        path_identity_match=path_matches_identity,
        path_version_score=_version_score(record.path_version),
        locator=locator,
    )


def preferred_version_tag(locator: str, xml_bytes: bytes | None) -> str:
    if xml_bytes is not None:
        embedded_version = extract_consolidated_xml_identity(xml_bytes).embedded_version_tag
        if embedded_version:
            return embedded_version
    return ""
