"""Loss-preserving cleaning and source-unit partition for House HTML.

The legacy House indexer intentionally returns clean display text.  Replay
needs a different seam: exact response bytes, a declared/detected encoding,
decoded text, and stable character/byte coordinates.  This module owns that
seam and deliberately does not decide what any Japanese sentence means.
"""

from __future__ import annotations

import codecs
import html as html_lib
import hashlib
import re
from collections import Counter
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Literal

from lawvm.core.stage_result import CoverageCertificate, Residual


@dataclass(frozen=True, slots=True)
class JPByteCharMap:
    """Reversible-enough character boundary map for one decoded artifact.

    ``boundaries[i]`` is the raw-byte boundary corresponding to the start of
    decoded character ``i``; the final entry is the end boundary.  Invalid
    sequences are retained as replacement characters and are separately
    recorded as a blocking decoding residual, so a consumer cannot mistake an
    approximate coordinate for an exact legal source span.
    """

    encoding: str
    boundaries: tuple[int, ...]
    exact: bool

    def byte_span(self, start: int, end: int) -> tuple[int, int] | None:
        if start < 0 or end < start or end >= len(self.boundaries):
            return None
        if not self.exact:
            return None
        return (self.boundaries[start], self.boundaries[end])


@dataclass(frozen=True, slots=True)
class JPHouseSourceUnit:
    """A non-overlapping source unit in decoded House text."""

    unit_id: str
    kind: str
    char_start: int
    char_end: int
    text: str

    def as_dict(self) -> dict[str, object]:
        return {
            "unit_id": self.unit_id,
            "kind": self.kind,
            "char_start": self.char_start,
            "char_end": self.char_end,
            "text": self.text,
        }


@dataclass(frozen=True, slots=True)
class JPSourcePartitionAccount:
    """Explicit source partition accounting for one House manifestation.

    Visible decoded characters and ignored HTML/control characters are separate
    units.  This prevents the cleaner from claiming that markup, script/style
    blocks, or a malformed decode were legal source text merely because they
    were not emitted as replay candidates.
    """

    raw_decoded_chars: int
    visible_chars: int
    owned_visible_chars: int
    ignored_source_chars: int
    unowned_visible_chars: int
    unit_count: int
    ignored_markup_chars: int = 0
    ignored_control_chars: int = 0
    ignored_entity_chars: int = 0
    ignored_whitespace_chars: int = 0
    ignored_other_chars: int = 0
    ignored_classification_exact: bool = True
    rule_id: str = "japan.house.partition.visible_vs_ignored.v1"

    @property
    def complete(self) -> bool:
        return (
            self.visible_chars == self.owned_visible_chars
            and self.unowned_visible_chars == 0
            and self.raw_decoded_chars
            == self.visible_chars + self.ignored_source_chars
            and self.ignored_source_chars
            == (
                self.ignored_markup_chars
                + self.ignored_control_chars
                + self.ignored_entity_chars
                + self.ignored_whitespace_chars
                + self.ignored_other_chars
            )
            and self.ignored_classification_exact
        )

    def as_dict(self) -> dict[str, object]:
        return {
            "raw_decoded_chars": self.raw_decoded_chars,
            "visible_chars": self.visible_chars,
            "owned_visible_chars": self.owned_visible_chars,
            "ignored_source_chars": self.ignored_source_chars,
            "ignored_markup_chars": self.ignored_markup_chars,
            "ignored_control_chars": self.ignored_control_chars,
            "ignored_entity_chars": self.ignored_entity_chars,
            "ignored_whitespace_chars": self.ignored_whitespace_chars,
            "ignored_other_chars": self.ignored_other_chars,
            "ignored_classification_exact": self.ignored_classification_exact,
            "unowned_visible_chars": self.unowned_visible_chars,
            "unit_count": self.unit_count,
            "rule_id": self.rule_id,
            "complete": self.complete,
        }


JPSourceSpanCategory = Literal[
    "visible",
    "markup",
    "control",
    "entity",
    "whitespace",
    "other",
]


@dataclass(frozen=True, slots=True)
class JPSourceSpanInterval:
    """One run-length encoded category in decoded House source text."""

    category: JPSourceSpanCategory
    char_start: int
    char_end: int

    def __post_init__(self) -> None:
        if self.category not in {
            "visible",
            "markup",
            "control",
            "entity",
            "whitespace",
            "other",
        }:
            raise ValueError(f"unknown Japan source-span category: {self.category!r}")
        if (
            type(self.char_start) is not int
            or type(self.char_end) is not int
            or self.char_start < 0
            or self.char_end <= self.char_start
        ):
            raise ValueError("JPSourceSpanInterval must be a non-empty half-open span")

    def as_dict(self) -> dict[str, object]:
        return {
            "category": self.category,
            "char_start": self.char_start,
            "char_end": self.char_end,
        }


@dataclass(frozen=True, slots=True)
class JPSourceSpanLedger:
    """Contiguous source-character ownership account for one manifestation."""

    raw_decoded_chars: int
    intervals: tuple[JPSourceSpanInterval, ...]
    classification_exact: bool = True
    rule_id: str = "japan.house.span_ledger.contiguous.v1"

    def __post_init__(self) -> None:
        if type(self.raw_decoded_chars) is not int or self.raw_decoded_chars < 0:
            raise ValueError("JPSourceSpanLedger.raw_decoded_chars must be non-negative")
        object.__setattr__(self, "intervals", tuple(self.intervals))
        if not all(isinstance(item, JPSourceSpanInterval) for item in self.intervals):
            raise TypeError("JPSourceSpanLedger.intervals must contain typed intervals")
        if type(self.classification_exact) is not bool:
            raise TypeError("JPSourceSpanLedger.classification_exact must be boolean")
        if type(self.rule_id) is not str or not self.rule_id.strip():
            raise ValueError("JPSourceSpanLedger.rule_id must be non-empty text")
        cursor = 0
        for interval in self.intervals:
            if interval.char_start != cursor:
                raise ValueError(
                    "JPSourceSpanLedger.intervals must be contiguous from zero"
                )
            cursor = interval.char_end
        if cursor != self.raw_decoded_chars:
            raise ValueError(
                "JPSourceSpanLedger.intervals must cover the decoded source"
            )

    @property
    def complete(self) -> bool:
        return self.classification_exact and (
            self.raw_decoded_chars == 0 or bool(self.intervals)
        )

    @property
    def category_counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for interval in self.intervals:
            counts[interval.category] = counts.get(interval.category, 0) + (
                interval.char_end - interval.char_start
            )
        return counts

    def as_dict(self) -> dict[str, object]:
        return {
            "raw_decoded_chars": self.raw_decoded_chars,
            "interval_count": len(self.intervals),
            "intervals": [item.as_dict() for item in self.intervals],
            "category_counts": self.category_counts,
            "classification_exact": self.classification_exact,
            "rule_id": self.rule_id,
            "complete": self.complete,
        }


@dataclass(frozen=True, slots=True)
class JPHouseManifestation:
    artifact_id: str
    locator: str
    digest: str
    raw_bytes: bytes
    encoding: str
    decoded_text: str
    byte_char_map: JPByteCharMap
    source_units: tuple[JPHouseSourceUnit, ...]
    partition_account: JPSourcePartitionAccount
    span_ledger: JPSourceSpanLedger
    residuals: tuple[Residual, ...]
    coverage: CoverageCertificate

    def byte_span(self, char_start: int, char_end: int) -> tuple[int, int] | None:
        return self.byte_char_map.byte_span(char_start, char_end)

    def exact_text_byte_span(self, text: str) -> tuple[int, int] | None:
        """Locate one verbatim decoded fragment in the raw response bytes."""
        if not text:
            return None
        try:
            needle = text.encode(self.encoding, errors="strict")
        except UnicodeEncodeError:
            return None
        first = self.raw_bytes.find(needle)
        if first < 0 or self.raw_bytes.find(needle, first + 1) >= 0:
            return None
        return (first, first + len(needle))

    def unit_for_span(self, char_start: int, char_end: int) -> JPHouseSourceUnit | None:
        """Return the one source unit that owns a decoded half-open span.

        A parser may only attach a clause to a unit that contains its complete
        span.  Returning ``None`` is deliberately conservative: crossing a
        heading/table/body boundary is a source-accounting residual, not a
        reason to widen the unit implicitly.
        """
        if char_start < 0 or char_end < char_start:
            return None
        # Source units are emitted as a non-overlapping, monotonically ordered
        # partition.  Resolve the last unit beginning at or before the query
        # without rescanning the whole House manifestation for every clause.
        lower = 0
        upper = len(self.source_units)
        while lower < upper:
            middle = (lower + upper) // 2
            if self.source_units[middle].char_start <= char_start:
                lower = middle + 1
            else:
                upper = middle
        index = lower - 1
        if index < 0:
            return None
        candidate = self.source_units[index]
        if candidate.char_start <= char_start and char_end <= candidate.char_end:
            if index > 0:
                previous = self.source_units[index - 1]
                if previous.char_start <= char_start and char_end <= previous.char_end:
                    return None
            if index + 1 < len(self.source_units):
                following = self.source_units[index + 1]
                if following.char_start <= char_start and char_end <= following.char_end:
                    return None
            return candidate
        return None


class _TextCollector(HTMLParser):
    """Collect visible text and non-overlapping structural source pieces.

    HTML layout is presentation, so unit identity is derived from the decoded
    visible block content rather than element ordinals.  The parser still
    records every block transition, which gives the source parser a stable
    heading/body/table boundary without making any legal interpretation.
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.visible_data_parts: list[str] = []
        self.pieces: list[tuple[str, str]] = []
        self._skip_depth = 0
        self._active_kind = "body"
        self._active_text: list[str] = []
        self._stack: list[tuple[str, str, list[str]]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        normalized = tag.lower()
        if normalized in {"script", "style", "head"}:
            self._skip_depth += 1
            return
        kind = _BLOCK_KINDS.get(normalized)
        if kind is not None:
            self._flush_active()
            self._stack.append((normalized, self._active_kind, self._active_text))
            self._active_kind = kind
            self._active_text = []

    def handle_endtag(self, tag: str) -> None:
        normalized = tag.lower()
        if normalized in {"script", "style", "head"} and self._skip_depth:
            self._skip_depth -= 1
            return
        if _BLOCK_KINDS.get(normalized) is not None:
            self._flush_active()
            # HTML is frequently imperfect.  Pop the nearest matching block
            # rather than allowing malformed markup to lose later text.
            for index in range(len(self._stack) - 1, -1, -1):
                if self._stack[index][0] == normalized:
                    _tag, parent_kind, parent_text = self._stack[index]
                    del self._stack[index:]
                    self._active_kind = parent_kind
                    self._active_text = parent_text
                    break

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0:
            self.parts.append(data)
            self.visible_data_parts.append(data)
            self._active_text.append(data)

    def close(self) -> None:
        super().close()
        self._flush_active()

    def _flush_active(self) -> None:
        if self._active_text:
            self.pieces.append((self._active_kind, "".join(self._active_text)))
            self._active_text = []


_BLOCK_KINDS: dict[str, str] = {
    "h1": "heading",
    "h2": "heading",
    "h3": "heading",
    "h4": "heading",
    "h5": "heading",
    "h6": "heading",
    "caption": "heading",
    "p": "body",
    "div": "body",
    "section": "body",
    "article": "body",
    "blockquote": "body",
    "pre": "body",
    "li": "body",
    "dt": "body",
    "dd": "body",
    "table": "table",
    "thead": "table_header",
    "tbody": "table_body",
    "tfoot": "table_footer",
    "tr": "table_row",
    "th": "table_header_cell",
    "td": "table_cell",
    "figure": "figure",
    "figcaption": "heading",
    "form": "form",
}


def parse_house_manifestation(
    raw: bytes,
    *,
    locator: str,
    artifact_id: str,
) -> JPHouseManifestation:
    """Decode one House HTML response and partition its text losslessly."""

    encoding, declared = _declared_encoding(raw)
    residuals: list[Residual] = []
    try:
        decoded = raw.decode(encoding, errors="strict")
        exact = True
    except UnicodeDecodeError as exc:
        decoded = raw.decode(encoding, errors="replace")
        exact = False
        residuals.append(
            Residual(
                kind="japan_house_decode_unresolved",
                reason=(
                    "House bytes contain an invalid sequence for the declared "
                    f"encoding {encoding!r}: {exc}"
                ),
                scope=artifact_id,
                source_unit_id=locator,
                text=raw[max(0, exc.start - 80) : exc.end + 80].decode(
                    encoding, errors="replace"
                ),
                blocking=True,
            )
        )
    if declared is None:
        residuals.append(
            Residual(
                kind="japan_house_encoding_undecidable",
                reason="House HTML has no declared charset; UTF-8 was used as an explicit acquisition rule",
                scope=artifact_id,
                source_unit_id=locator,
                blocking=False,
            )
        )

    collector = _TextCollector()
    collector.feed(decoded)
    collector.close()
    text = "".join(collector.parts)
    visible_parts = tuple(collector.visible_data_parts)
    visible_spans = _visible_character_spans(decoded, visible_parts)
    ignored_html_ranges = _ignored_html_ranges(decoded)
    source_units = _partition_units(collector.pieces, text, artifact_id)
    partition_account = _partition_account(
        raw=raw,
        encoding=encoding,
        visible_text=text,
        visible_parts=visible_parts,
        source_units=source_units,
        visible_spans=visible_spans,
        ignored_ranges=ignored_html_ranges,
    )
    span_ledger = _build_span_ledger(
        decoded,
        visible_parts,
        visible_spans=visible_spans,
        ignored_ranges=ignored_html_ranges,
    )
    if not span_ledger.complete:
        residuals.append(
            Residual(
                kind="japan_house_source_span_ledger_unresolved",
                reason=(
                    "decoded House source characters could not be classified into "
                    "one contiguous visible/ignored span ledger"
                ),
                scope=artifact_id,
                source_unit_id=locator,
                text=decoded[:400],
                blocking=True,
            )
        )
    if not partition_account.complete:
        residuals.append(
            Residual(
                kind="japan_house_source_partition_unresolved",
                reason=(
                    "decoded House source characters were not fully owned by "
                    "the non-overlapping source-unit partition"
                ),
                scope=artifact_id,
                source_unit_id=locator,
                text=text[:400],
                blocking=True,
            )
        )
    boundaries = _visible_byte_boundaries(
        decoded,
        encoding,
        raw,
        visible_parts,
        text,
        visible_spans=visible_spans,
    )
    if boundaries is None:
        exact = False
        residuals.append(
            Residual(
                kind="japan_house_byte_map_unresolved",
                reason=(
                    "visible decoded characters could not be mapped back to "
                    "non-overlapping raw-byte spans through the HTML source"
                ),
                scope=artifact_id,
                source_unit_id=locator,
                text=decoded[:400],
                blocking=True,
            )
        )
        boundaries = tuple(range(len(text) + 1))
    byte_map = JPByteCharMap(encoding=encoding, boundaries=boundaries, exact=exact)
    total = len(text)
    coverage = CoverageCertificate(
        unit="house_decoded_characters",
        total=total,
        owned=partition_account.owned_visible_chars,
        residual=partition_account.unowned_visible_chars,
        violation=0,
        totality_claimed=True,
    )
    return JPHouseManifestation(
        artifact_id=artifact_id,
        locator=locator,
        digest=hashlib.sha256(raw).hexdigest(),
        raw_bytes=raw,
        encoding=encoding,
        decoded_text=text,
        byte_char_map=byte_map,
        source_units=source_units,
        partition_account=partition_account,
        span_ledger=span_ledger,
        residuals=tuple(residuals),
        coverage=coverage,
    )


def _declared_encoding(raw: bytes) -> tuple[str, str | None]:
    match = re.search(
        br"charset\s*=\s*[\"']?([A-Za-z0-9._-]+)", raw[:8192], re.IGNORECASE
    )
    if match is None:
        return "utf-8", None
    declared = match.group(1).decode("ascii", errors="ignore").lower()
    if declared in {"shift_jis", "sjis", "x-sjis"}:
        return "cp932", declared
    try:
        codecs.lookup(declared)
    except LookupError:
        return "utf-8", declared
    return declared, declared


def _visible_byte_boundaries(
    raw_decoded: str,
    encoding: str,
    raw: bytes,
    visible_parts: tuple[str, ...],
    visible_text: str,
    *,
    visible_spans: tuple[tuple[int, int], ...] | None = None,
) -> tuple[int, ...] | None:
    """Map visible decoded characters back through HTML to raw byte spans.

    ``HTMLParser`` exposes visible data but not its raw offsets.  The scanner
    below walks the decoded response in the same order, skips markup/control
    blocks, and expands entities such as ``&amp;`` to the raw span that
    produced one visible character.  Ordinary tagged House HTML therefore
    retains exact byte footing instead of becoming wholly non-addressable.
    """

    raw_boundaries = _raw_character_boundaries(raw_decoded, encoding, raw)
    if raw_boundaries is None or "".join(visible_parts) != visible_text:
        return None
    spans = (
        visible_spans
        if visible_spans is not None
        else _visible_character_spans(raw_decoded, visible_parts)
    )
    if spans is None or len(spans) != len(visible_text):
        return None
    if not spans:
        return (0,)
    boundaries = [raw_boundaries[start] for start, _end in spans]
    boundaries.append(raw_boundaries[spans[-1][1]])
    return tuple(boundaries)


def _raw_character_boundaries(
    raw_decoded: str, encoding: str, raw: bytes
) -> tuple[int, ...] | None:
    """Build raw-decoded-character boundaries and reject non-roundtrips."""
    boundaries = [0]
    cursor = 0
    for char in raw_decoded:
        try:
            encoded = char.encode(encoding, errors="strict")
        except UnicodeEncodeError:
            return None
        cursor += len(encoded)
        boundaries.append(cursor)
    if cursor != len(raw):
        return None
    return tuple(boundaries)


def _visible_character_spans(
    raw_decoded: str, visible_parts: tuple[str, ...]
) -> tuple[tuple[int, int], ...] | None:
    """Map the collector's visible stream in one monotone source pass.

    The previous implementation called ``_find_visible_character`` once per
    decoded character.  Although its cursor was monotone, that created nearly
    one million Python calls for the real M5 House witness and repeated the
    same tag/entity checks in each downstream accounting pass.  This scanner
    keeps the same conservative matching rules while owning the source cursor
    and target cursor in one linear walk.
    """

    expected = "".join(visible_parts)
    if not expected:
        return ()
    spans: list[tuple[int, int]] = []
    cursor = 0
    target_index = 0
    lowered = raw_decoded.lower()

    while cursor < len(raw_decoded) and target_index < len(expected):
        if raw_decoded.startswith("<!--", cursor):
            comment_end = raw_decoded.find("-->", cursor + 4)
            if comment_end < 0:
                return None
            cursor = comment_end + 3
            continue
        if raw_decoded.startswith("<![CDATA[", cursor):
            cdata_end = raw_decoded.find("]]>", cursor + 9)
            if cdata_end < 0:
                return None
            cursor = cdata_end + 3
            continue
        if raw_decoded[cursor] == "<":
            tag_end = raw_decoded.find(">", cursor + 1)
            if tag_end < 0:
                return None
            raw_tag = raw_decoded[cursor + 1 : tag_end]
            tag_name = _html_tag_name(raw_tag)
            if tag_name in {"head", "script", "style"} and not raw_tag.lstrip().startswith("/"):
                close_start = lowered.find(f"</{tag_name}", tag_end + 1)
                if close_start < 0:
                    return None
                close_end = raw_decoded.find(">", close_start + 2)
                if close_end < 0:
                    return None
                cursor = close_end + 1
            else:
                cursor = tag_end + 1
            continue

        target = expected[target_index]
        if raw_decoded[cursor] == "&":
            entity_end = raw_decoded.find(";", cursor + 1)
            if entity_end >= 0:
                entity = raw_decoded[cursor : entity_end + 1]
                if html_lib.unescape(entity) == target:
                    spans.append((cursor, entity_end + 1))
                    target_index += 1
                    cursor = entity_end + 1
                    continue
        if raw_decoded[cursor] == target:
            spans.append((cursor, cursor + 1))
            target_index += 1
        cursor += 1
    if target_index != len(expected):
        return None
    return tuple(spans)


def _find_visible_character(
    raw_decoded: str, lowered: str, cursor: int, target: str
) -> tuple[int, int] | None:
    """Find one visible character while skipping tags and control blocks."""
    while cursor < len(raw_decoded):
        if raw_decoded.startswith("<!--", cursor):
            comment_end = raw_decoded.find("-->", cursor + 4)
            if comment_end < 0:
                return None
            cursor = comment_end + 3
            continue
        if raw_decoded.startswith("<![CDATA[", cursor):
            cdata_end = raw_decoded.find("]]>", cursor + 9)
            if cdata_end < 0:
                return None
            cursor = cdata_end + 3
            continue
        if raw_decoded[cursor] == "<":
            tag_end = raw_decoded.find(">", cursor + 1)
            if tag_end < 0:
                return None
            raw_tag = raw_decoded[cursor + 1 : tag_end]
            tag_name = _html_tag_name(raw_tag)
            if tag_name in {"head", "script", "style"} and not raw_tag.lstrip().startswith("/"):
                close_start = lowered.find(f"</{tag_name}", tag_end + 1)
                if close_start < 0:
                    return None
                close_end = raw_decoded.find(">", close_start + 2)
                if close_end < 0:
                    return None
                cursor = close_end + 1
            else:
                cursor = tag_end + 1
            continue
        if raw_decoded[cursor] == "&":
            entity_end = raw_decoded.find(";", cursor + 1)
            if entity_end >= 0:
                entity = raw_decoded[cursor : entity_end + 1]
                if html_lib.unescape(entity) == target:
                    return cursor, entity_end + 1
        if raw_decoded[cursor] == target:
            return cursor, cursor + 1
        cursor += 1
    return None


def _html_tag_name(raw_tag: str) -> str:
    value = raw_tag.lstrip()
    if value.startswith("/"):
        value = value[1:].lstrip()
    return value.split(None, 1)[0].rstrip("/").lower() if value else ""


def _partition_units(
    pieces: list[tuple[str, str]], text: str, artifact_id: str
) -> tuple[JPHouseSourceUnit, ...]:
    if not text:
        return (
            JPHouseSourceUnit(
                unit_id=f"{artifact_id}:body:0",
                kind="body",
                char_start=0,
                char_end=0,
                text="",
            ),
        )
    if not pieces:
        pieces = [("body", text)]
    # The collector's pieces concatenate to the decoded text.  If malformed
    # HTML caused a discrepancy, preserve the full decoded text as one named
    # residual-shaped body unit rather than silently dropping characters.
    if "".join(value for _kind, value in pieces) != text:
        pieces = [("body", text)]
    seen: Counter[tuple[str, str]] = Counter()
    units: list[JPHouseSourceUnit] = []
    cursor = 0
    for kind, value in pieces:
        if not value:
            continue
        digest = hashlib.sha256(value.encode("utf-8")).hexdigest()[:24]
        key = (kind, digest)
        ordinal = seen[key]
        seen[key] += 1
        end = cursor + len(value)
        units.append(
            JPHouseSourceUnit(
                unit_id=f"{artifact_id}:block:{kind}:{digest}:{ordinal}",
                kind=kind,
                char_start=cursor,
                char_end=end,
                text=value,
            )
        )
        cursor = end
    if cursor != len(text):
        raise ValueError(
            "japan_house_source_partition_not_total: decoded character spans "
            "do not cover the manifestation"
        )
    return tuple(units)


def _partition_account(
    *,
    raw: bytes,
    encoding: str,
    visible_text: str,
    visible_parts: tuple[str, ...],
    source_units: tuple[JPHouseSourceUnit, ...],
    visible_spans: tuple[tuple[int, int], ...] | None = None,
    ignored_ranges: _IgnoredHtmlRanges | None = None,
) -> JPSourcePartitionAccount:
    """Account decoded bytes into visible text, ignored markup, and residuals."""
    raw_decoded = raw.decode(encoding, errors="replace")
    ignored_account = _ignored_character_account(
        raw_decoded,
        visible_parts,
        visible_spans=visible_spans,
        ignored_ranges=ignored_ranges,
    )
    owned = sum(unit.char_end - unit.char_start for unit in source_units)
    return JPSourcePartitionAccount(
        raw_decoded_chars=len(raw_decoded),
        visible_chars=len(visible_text),
        owned_visible_chars=owned,
        ignored_source_chars=ignored_account.total,
        unowned_visible_chars=max(0, len(visible_text) - owned),
        unit_count=len(source_units),
        ignored_markup_chars=ignored_account.markup,
        ignored_control_chars=ignored_account.control,
        ignored_entity_chars=ignored_account.entity,
        ignored_whitespace_chars=ignored_account.whitespace,
        ignored_other_chars=ignored_account.other,
        ignored_classification_exact=ignored_account.exact,
    )


def _build_span_ledger(
    raw_decoded: str,
    visible_parts: tuple[str, ...],
    *,
    visible_spans: tuple[tuple[int, int], ...] | None = None,
    ignored_ranges: _IgnoredHtmlRanges | None = None,
) -> JPSourceSpanLedger:
    """Build a contiguous, typed category ledger in one source pass."""

    spans = (
        visible_spans
        if visible_spans is not None
        else _visible_character_spans(raw_decoded, visible_parts)
    )
    if spans is None:
        intervals = (
            (JPSourceSpanInterval("other", 0, len(raw_decoded)),)
            if raw_decoded
            else ()
        )
        return JPSourceSpanLedger(
            raw_decoded_chars=len(raw_decoded),
            intervals=intervals,
            classification_exact=False,
        )

    ranges = (
        ignored_ranges
        if ignored_ranges is not None
        else _ignored_html_ranges(raw_decoded)
    )
    markup_ranges = ranges.markup
    control_ranges = ranges.control
    markup_index = 0
    control_index = 0
    span_index = 0
    active_entity_end = 0
    intervals: list[JPSourceSpanInterval] = []
    previous_category: JPSourceSpanCategory | None = None
    category_start = 0

    def append_category(category: JPSourceSpanCategory, end: int) -> None:
        nonlocal category_start, previous_category
        if previous_category is None:
            previous_category = category
            category_start = end - 1
            return
        if category != previous_category:
            intervals.append(
                JPSourceSpanInterval(previous_category, category_start, end - 1)
            )
            previous_category = category
            category_start = end - 1

    for index in range(len(raw_decoded)):
        while (
            markup_index < len(markup_ranges)
            and markup_ranges[markup_index][1] <= index
        ):
            markup_index += 1
        while (
            control_index < len(control_ranges)
            and control_ranges[control_index][1] <= index
        ):
            control_index += 1

        if index < active_entity_end:
            category: JPSourceSpanCategory = "entity"
        elif span_index < len(spans) and spans[span_index][0] == index:
            _start, active_entity_end = spans[span_index]
            span_index += 1
            category = "visible"
        elif (
            control_index < len(control_ranges)
            and control_ranges[control_index][0] <= index
            < control_ranges[control_index][1]
        ):
            category = "control"
        elif (
            markup_index < len(markup_ranges)
            and markup_ranges[markup_index][0] <= index
            < markup_ranges[markup_index][1]
        ):
            category = "markup"
        elif raw_decoded[index].isspace():
            category = "whitespace"
        else:
            category = "other"
        append_category(category, index + 1)

    if previous_category is not None:
        intervals.append(
            JPSourceSpanInterval(previous_category, category_start, len(raw_decoded))
        )
    exact = (
        span_index == len(spans)
        and sum(item.char_end - item.char_start for item in intervals)
        == len(raw_decoded)
    )
    return JPSourceSpanLedger(
        raw_decoded_chars=len(raw_decoded),
        intervals=tuple(intervals),
        classification_exact=exact,
    )


@dataclass(frozen=True, slots=True)
class _IgnoredCharacterAccount:
    """Typed accounting for raw decoded characters outside visible text."""

    total: int
    markup: int
    control: int
    entity: int
    whitespace: int
    other: int
    exact: bool


def _ignored_character_account(
    raw_decoded: str,
    visible_parts: tuple[str, ...],
    *,
    visible_spans: tuple[tuple[int, int], ...] | None = None,
    ignored_ranges: _IgnoredHtmlRanges | None = None,
) -> _IgnoredCharacterAccount:
    """Classify every non-visible decoded character in one linear pass.

    HTML entity spellings are source syntax for one visible character: the
    first character of the decoded span is owned by the visible text and the
    remaining spelling characters are explicitly accounted as ``entity``.
    Tags/comments are ``markup``; skipped ``head``/``script``/``style`` and
    CDATA payloads are ``control``.  If the same conservative scanner cannot
    reproduce the collector's visible stream, the result remains accounted as
    ``other`` but is marked inexact so the partition cannot authorize a source
    unit.
    """
    spans = (
        visible_spans
        if visible_spans is not None
        else _visible_character_spans(raw_decoded, visible_parts)
    )
    if spans is None:
        ignored = max(0, len(raw_decoded) - len("".join(visible_parts)))
        return _IgnoredCharacterAccount(
            total=ignored,
            markup=0,
            control=0,
            entity=0,
            whitespace=0,
            other=ignored,
            exact=False,
        )

    ranges = (
        ignored_ranges
        if ignored_ranges is not None
        else _ignored_html_ranges(raw_decoded)
    )
    markup_ranges = ranges.markup
    control_ranges = ranges.control
    markup_index = 0
    control_index = 0
    span_index = 0
    markup = control = entity = whitespace = other = 0
    index = 0
    while index < len(raw_decoded):
        while (
            markup_index < len(markup_ranges)
            and markup_ranges[markup_index][1] <= index
        ):
            markup_index += 1
        while (
            control_index < len(control_ranges)
            and control_ranges[control_index][1] <= index
        ):
            control_index += 1
        while span_index < len(spans) and spans[span_index][1] <= index:
            span_index += 1
        if span_index < len(spans) and spans[span_index][0] == index:
            start, end = spans[span_index]
            # One rendered character owns the full raw span.  Extra bytes are
            # the entity spelling and must not disappear from the account.
            if end - start > 1:
                entity += end - start - 1
            index = end
            span_index += 1
            continue
        if (
            control_index < len(control_ranges)
            and control_ranges[control_index][0] <= index
            < control_ranges[control_index][1]
        ):
            control += 1
            index += 1
            continue
        if (
            markup_index < len(markup_ranges)
            and markup_ranges[markup_index][0] <= index
            < markup_ranges[markup_index][1]
        ):
            markup += 1
            index += 1
            continue
        if raw_decoded[index] == "&":
            end = raw_decoded.find(";", index + 1)
            if end >= 0 and html_lib.unescape(raw_decoded[index : end + 1]) != raw_decoded[
                index : end + 1
            ]:
                entity += end + 1 - index
                index = end + 1
                continue
        if raw_decoded[index].isspace():
            whitespace += 1
        else:
            other += 1
        index += 1

    total = markup + control + entity + whitespace + other
    expected = len(raw_decoded) - len("".join(visible_parts))
    return _IgnoredCharacterAccount(
        total=total,
        markup=markup,
        control=control,
        entity=entity,
        whitespace=whitespace,
        other=other,
        exact=total == expected,
    )


@dataclass(frozen=True, slots=True)
class _IgnoredHtmlRanges:
    """Reusable typed ranges for one decoded House manifestation."""

    markup: tuple[tuple[int, int], ...]
    control: tuple[tuple[int, int], ...]


def _ignored_html_ranges(raw_decoded: str) -> _IgnoredHtmlRanges:
    """Return non-overlapping markup and skipped-control ranges."""
    lowered = raw_decoded.lower()
    markup: list[tuple[int, int]] = []
    control: list[tuple[int, int]] = []
    cursor = 0
    while cursor < len(raw_decoded):
        if raw_decoded.startswith("<!--", cursor):
            end = raw_decoded.find("-->", cursor + 4)
            end = len(raw_decoded) if end < 0 else end + 3
            markup.append((cursor, end))
            cursor = end
            continue
        if raw_decoded.startswith("<![CDATA[", cursor):
            end = raw_decoded.find("]]>", cursor + 9)
            end = len(raw_decoded) if end < 0 else end + 3
            control.append((cursor, end))
            cursor = end
            continue
        if raw_decoded[cursor] != "<":
            cursor += 1
            continue
        tag_end = raw_decoded.find(">", cursor + 1)
        if tag_end < 0:
            markup.append((cursor, len(raw_decoded)))
            break
        raw_tag = raw_decoded[cursor + 1 : tag_end]
        tag_name = _html_tag_name(raw_tag)
        opening = not raw_tag.lstrip().startswith("/")
        if opening and tag_name in {"head", "script", "style"}:
            close_start = lowered.find(f"</{tag_name}", tag_end + 1)
            if close_start < 0:
                control.append((cursor, len(raw_decoded)))
                break
            close_end = raw_decoded.find(">", close_start + 2)
            end = len(raw_decoded) if close_end < 0 else close_end + 1
            control.append((cursor, end))
            cursor = end
            continue
        markup.append((cursor, tag_end + 1))
        cursor = tag_end + 1
    return _IgnoredHtmlRanges(markup=tuple(markup), control=tuple(control))


__all__ = [
    "JPByteCharMap",
    "JPHouseManifestation",
    "JPHouseSourceUnit",
    "JPSourcePartitionAccount",
    "JPSourceSpanCategory",
    "JPSourceSpanInterval",
    "JPSourceSpanLedger",
    "parse_house_manifestation",
]
