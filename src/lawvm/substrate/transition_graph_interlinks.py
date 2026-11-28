"""Interlink projection and rendered-span placement for transition-graph exports.

The viewer consumes precomputed semantic link rows. Citation recognition and
rendered placement both happen in LawVM; JavaScript only paints rows that
already carry rendered address/segment/character coordinates.

Placement v0 (grammar9/grammar10 rulings, source-span occurrence grouping):
A single written reference expression — e.g. a range ``69 d-69 g §:ssä`` or a
coordination ``28 tai 69 c §:ssä`` — is extracted as several flattened per-target
rows that all share one source span. The placement layer merges those rows into
ONE ``ReferenceExpression`` by *source occurrence* (``surface_occurrence_id``,
keyed by canonical source manifestation + locator + EXACT source span +
construction-expression identity — NEVER by surface text alone), places the
occurrence ONCE onto the rendered text via a fail-closed normalized ladder, and
attaches the ``resolution_set`` (the RESOLVED members — a range/coordination
denotation, completeness not proved) plus ``placement_status`` /
``placement_rule_id`` diagnostics. A one-of-K ambiguity (an EU nickname / a
multi-version by-name cite) is carried in a SEPARATE ``candidate_set``, never
mixed into the resolution_set. The viewer then paints ONE anchor per occurrence
and lists every member with its per-member status.

All v0 grouping/placement/resolution metadata rides inside ``detail_json`` under
the frozen grammar10 §9 names. The SQLite/parquet column contract remains
unchanged; its legacy ``confidence`` column is decoded into the typed
``resolution_confidence`` carrier (export-local grouping; no reference
node-identity or extraction-schema migration).
"""
import dataclasses
import hashlib
import json
import re
import unicodedata
from collections.abc import Callable, Iterable
from math import trunc
from typing import Any, cast

from lawvm.core.regex_safety import compile_classifier_regex

from lawvm.core.interlinks import INTERLINK_ROW_COLUMNS
from lawvm.core.ir import IRNode


_LEGACY_INTERLINK_RESOLUTION_CONFIDENCE_COLUMN = "confidence"


@dataclasses.dataclass(frozen=True, slots=True, match_args=False)
class LawvmInterlinkRow:
    interlink_id: str
    source_jurisdiction: str
    source_work_kind: str
    source_local_id: str
    source_work_id: str
    source_locator: str | None
    surface_text: str
    surface_kind: str
    role: str
    target_jurisdiction: str | None
    target_work_kind: str | None
    target_local_id: str | None
    target_work_id: str | None
    target_locator: str | None
    target_url: str | None
    candidate_work_ids: str | None
    resolution_status: str
    resolution_confidence: str
    resolver_id: str
    source_artifact_id: str | None
    source_span_byte_offset: int | None
    source_span_byte_len: int | None
    rendered_statute_id: str | None
    rendered_effective_date: str | None
    rendered_address: str | None
    rendered_segment_index: int | None
    rendered_char_start: int | None
    rendered_char_end: int | None
    valid_at_start: str | None
    valid_at_end: str | None
    detail_json: str

    @classmethod
    def from_mapping(cls, row: dict[str, object]) -> "LawvmInterlinkRow":
        missing = [col for col in INTERLINK_ROW_COLUMNS if col not in row]
        if missing:
            raise ValueError(f"lawvm_interlinks row missing required columns: {missing}")
        return cls(
            interlink_id=_text(row["interlink_id"]),
            source_jurisdiction=_text(row["source_jurisdiction"]),
            source_work_kind=_text(row["source_work_kind"]),
            source_local_id=_text(row["source_local_id"]),
            source_work_id=_text(row["source_work_id"]),
            source_locator=_optional_text(row["source_locator"]),
            surface_text=_text(row["surface_text"]),
            surface_kind=_text(row["surface_kind"]),
            role=_text(row["role"]),
            target_jurisdiction=_optional_text(row["target_jurisdiction"]),
            target_work_kind=_optional_text(row["target_work_kind"]),
            target_local_id=_optional_text(row["target_local_id"]),
            target_work_id=_optional_text(row["target_work_id"]),
            target_locator=_optional_text(row["target_locator"]),
            target_url=_optional_text(row["target_url"]),
            candidate_work_ids=_optional_text(row["candidate_work_ids"]),
            resolution_status=_text(row["resolution_status"]),
            # Compatibility disposition: retain this SQL column until the
            # transition-graph schema migrates; all typed consumers use the
            # owner-qualified carrier above.
            resolution_confidence=_text(row[_LEGACY_INTERLINK_RESOLUTION_CONFIDENCE_COLUMN]),
            resolver_id=_text(row["resolver_id"]),
            source_artifact_id=_optional_text(row["source_artifact_id"]),
            source_span_byte_offset=_optional_int(row["source_span_byte_offset"]),
            source_span_byte_len=_optional_int(row["source_span_byte_len"]),
            rendered_statute_id=_optional_text(row["rendered_statute_id"]),
            rendered_effective_date=_optional_text(row["rendered_effective_date"]),
            rendered_address=_optional_text(row["rendered_address"]),
            rendered_segment_index=_optional_int(row["rendered_segment_index"]),
            rendered_char_start=_optional_int(row["rendered_char_start"]),
            rendered_char_end=_optional_int(row["rendered_char_end"]),
            valid_at_start=_optional_text(row["valid_at_start"]),
            valid_at_end=_optional_text(row["valid_at_end"]),
            detail_json=_text(row["detail_json"] or "{}"),
        )

    def sql_values(self) -> tuple[object, ...]:
        return dataclasses.astuple(self)

    def with_rendered_span(
        self,
        *,
        interlink_id: str,
        statute_id: str,
        effective_date: str,
        address: str,
        segment_index: int,
        char_start: int,
        char_end: int,
    ) -> "LawvmInterlinkRow":
        values = {
            field.name: getattr(self, field.name)
            for field in dataclasses.fields(self)
        }
        values.update(
            {
                "interlink_id": interlink_id,
                "rendered_statute_id": statute_id,
                "rendered_effective_date": effective_date,
                "rendered_address": address,
                "rendered_segment_index": segment_index,
                "rendered_char_start": char_start,
                "rendered_char_end": char_end,
            }
        )
        return LawvmInterlinkRow(**cast(Any, values))

    def with_target_enrichment(
        self,
        *,
        target_url: str | None,
        detail_json: str,
    ) -> "LawvmInterlinkRow":
        values = {
            field.name: getattr(self, field.name)
            for field in dataclasses.fields(self)
        }
        values["target_url"] = target_url
        values["detail_json"] = detail_json
        return LawvmInterlinkRow(**cast(Any, values))

    def with_detail_json(self, detail_json: str) -> "LawvmInterlinkRow":
        values = {
            field.name: getattr(self, field.name)
            for field in dataclasses.fields(self)
        }
        values["detail_json"] = detail_json
        return LawvmInterlinkRow(**cast(Any, values))


@dataclasses.dataclass(frozen=True, slots=True, match_args=False)
class LawvmInterlinkTargetRow:
    target_key: str
    target_jurisdiction: str
    target_work_kind: str
    target_local_id: str
    target_work_id: str | None
    target_locator: str | None
    target_url: str | None
    target_links_json: str
    preview_status: str
    preview_source: str
    title: str
    locator_label: str
    hierarchy_json: str
    preview_text: str
    detail_json: str

    def sql_values(self) -> tuple[object, ...]:
        return dataclasses.astuple(self)


@dataclasses.dataclass(frozen=True, slots=True, match_args=False)
class LawvmInterlinkTargetRef:
    key: str
    jurisdiction: str
    work_kind: str
    local_id: str
    work_id: str | None
    locator: str | None


InterlinkTargetResolver = Callable[[LawvmInterlinkTargetRef], LawvmInterlinkTargetRow]
InterlinkProjector = Callable[[str, object | None], list[LawvmInterlinkRow]]


@dataclasses.dataclass(frozen=True, slots=True, match_args=False)
class InterlinkTargetPreviewContext:
    """Neutral context for jurisdiction-owned target preview resolution."""

    source_statute_id: str
    corpus: object | None


@dataclasses.dataclass(slots=True, eq=False, match_args=False)
class InterlinkTargetPreviewCache:
    """Preview read dedup for one export pass over one source statute.

    The caller that owns an ``InterlinkTargetPreviewContext`` owns one instance
    beside it and passes both to the target resolver. Clearing loses only
    acceleration.
    """

    entry_cache: dict[str, object] = dataclasses.field(default_factory=dict)

    def clear(self) -> None:
        self.entry_cache.clear()


InterlinkTargetResolverWithContext = Callable[
    [LawvmInterlinkTargetRef, InterlinkTargetPreviewContext, InterlinkTargetPreviewCache],
    LawvmInterlinkTargetRow,
]


@dataclasses.dataclass(frozen=True, slots=True, match_args=False)
class LawvmInterlinkExportProvider:
    project_interlinks: InterlinkProjector
    resolve_target: InterlinkTargetResolverWithContext | None = None


@dataclasses.dataclass(frozen=True, slots=True, match_args=False)
class RenderedTextSegment:
    date: str
    address: str
    segment_index: int
    text: str


def _text(value: object) -> str:
    return "" if value is None else str(value)


def _optional_text(value: object) -> str | None:
    if value is None:
        return None
    text = str(value)
    return text if text else None


def _optional_int(value: object) -> int | None:
    if value is None:
        return None
    if type(value) is int:
        return value
    if type(value) is str:
        digits = value.strip()
        if not digits:
            return None
        try:
            return int(digits)
        except ValueError:
            return None
    if type(value) is float:
        if not value.is_integer():
            return None
        # Whole-float export cells: trunc yields exact int without int().
        return trunc(value)
    return None


def enrich_lawvm_interlink_targets(
    rows: list[LawvmInterlinkRow],
    *,
    target_resolver: InterlinkTargetResolver | None = None,
) -> tuple[list[LawvmInterlinkRow], list[LawvmInterlinkTargetRow]]:
    """Attach deduplicated target-preview metadata to interlink rows.

    The viewer row remains lightweight: each mention carries a ``target_key`` in
    ``detail_json`` and shared preview/URL material lives in
    ``lawvm_interlink_targets``. Jurisdiction-specific URL and preview logic is
    supplied by ``target_resolver``; this helper only owns neutral dedup wiring.
    """
    target_refs: dict[str, LawvmInterlinkTargetRef] = {}
    for row in rows:
        target_ref = _target_ref_for_row(row)
        if target_ref is not None:
            target_refs.setdefault(target_ref.key, target_ref)

    target_rows_by_key = {
        target_ref.key: (
            target_resolver(target_ref)
            if target_resolver is not None
            else default_interlink_target_row(target_ref)
        )
        for target_ref in sorted(target_refs.values(), key=lambda ref: ref.key)
    }

    enriched_rows: list[LawvmInterlinkRow] = []
    for row in rows:
        target_ref = _target_ref_for_row(row)
        if target_ref is None:
            enriched_rows.append(row)
            continue
        detail = json.loads(row.detail_json or "{}")
        detail["target_key"] = target_ref.key
        target_row = target_rows_by_key[target_ref.key]
        enriched_rows.append(
            row.with_target_enrichment(
                target_url=row.target_url or target_row.target_url,
                detail_json=json.dumps(detail, ensure_ascii=False, sort_keys=True),
            )
        )
    return enriched_rows, list(target_rows_by_key.values())


def default_interlink_target_row(target_ref: LawvmInterlinkTargetRef) -> LawvmInterlinkTargetRow:
    return LawvmInterlinkTargetRow(
        target_key=target_ref.key,
        target_jurisdiction=target_ref.jurisdiction,
        target_work_kind=target_ref.work_kind,
        target_local_id=target_ref.local_id,
        target_work_id=target_ref.work_id,
        target_locator=target_ref.locator,
        target_url=None,
        target_links_json="[]",
        preview_status="unsupported",
        preview_source="",
        title="",
        locator_label=target_ref.locator or "",
        hierarchy_json="[]",
        preview_text="",
        detail_json=json.dumps({"preview_status": "unsupported"}, ensure_ascii=False, sort_keys=True),
    )


def _target_ref_for_row(row: LawvmInterlinkRow) -> LawvmInterlinkTargetRef | None:
    jurisdiction = row.target_jurisdiction or ""
    work_kind = row.target_work_kind or ""
    local_id = row.target_local_id or _local_id_from_work_id(row.target_work_id)
    if not jurisdiction or not work_kind or not local_id:
        return None
    locator = _normalize_interlink_locator(row.target_locator)
    key = "|".join((jurisdiction, work_kind, local_id, locator))
    return LawvmInterlinkTargetRef(
        key=key,
        jurisdiction=jurisdiction,
        work_kind=work_kind,
        local_id=local_id,
        work_id=row.target_work_id,
        locator=locator or None,
    )


def _local_id_from_work_id(work_id: str | None) -> str:
    if not work_id:
        return ""
    parts = work_id.split(":")
    return parts[-1].strip() if parts else ""


_ADDRESSABLE_KINDS = frozenset({
    "part",
    "chapter",
    "section",
    "subsection",
    "paragraph",
    "subparagraph",
})

_PLACEABLE_SURFACE_KINDS = frozenset({
    "prose_ref",
    "xml_ref",
    "preparatory_ref",
    "effect_feed_ref",
    "manual_claim_ref",
})
_SURFACE_PREFILTER_TOKEN_RE = compile_classifier_regex(
    r"[0-9A-Za-zÄÖÅäöå]{3,}",
    classifier_id="substrate.transition_graph_interlinks.surface_prefilter_token",
    enable_prefilter=False,
)
_SURFACE_GROUP_PREFILTER_MIN_SIZE = 4


def _child_text(node: IRNode, kind: str) -> str:
    for child in node.children:
        if str(child.kind) == kind and child.text:
            return child.text.strip()
    return ""


def _node_address_string(path: tuple[tuple[str, str], ...]) -> str:
    return "/".join(f"{kind}:{label}" for kind, label in path)


def _addr_component_for_node(node: IRNode, ordinal: int) -> str:
    label = str(node.label or "").strip()
    if label:
        return re.sub(r"\s+", "", label)
    num = _child_text(node, "num")
    if num:
        cleaned = re.sub(r"[§).]", "", num)
        cleaned = re.sub(r"\s+", "", cleaned.strip())
        if cleaned:
            return cleaned
    return str(ordinal)


def _inline_text_segments_for_node(node: IRNode) -> list[str]:
    segments: list[str] = []
    if node.text and node.text.strip():
        segments.append(node.text.strip())
    for child in node.children:
        kind = str(child.kind)
        if kind in _ADDRESSABLE_KINDS or kind in {"num", "heading"}:
            continue
        if child.text and child.text.strip():
            segments.append(child.text.strip())
    return segments


def rendered_text_segments(
    date: str,
    root: IRNode,
    slice_prefix: str,
) -> list[RenderedTextSegment]:
    segments: list[RenderedTextSegment] = []

    def _in_slice(addr: str) -> bool:
        if not slice_prefix:
            return True
        return addr == slice_prefix or addr.startswith(slice_prefix + "/")

    def _walk(node: IRNode, prefix: tuple[tuple[str, str], ...]) -> None:
        counts: dict[str, int] = {}
        for child in node.children:
            kind = str(child.kind)
            label = child.label or ""
            if kind in _ADDRESSABLE_KINDS and label:
                counts[kind] = counts.get(kind, 0) + 1
                path = prefix + ((kind, _addr_component_for_node(child, counts[kind])),)
                addr = _node_address_string(path)
                if _in_slice(addr):
                    for segment_index, text in enumerate(_inline_text_segments_for_node(child)):
                        segments.append(
                            RenderedTextSegment(
                                date=date,
                                address=addr,
                                segment_index=segment_index,
                                text=text,
                            )
                        )
                _walk(child, path)
            else:
                _walk(child, prefix)

    _walk(root, ())
    return segments


def _normalize_interlink_locator(locator: str | None) -> str:
    if not locator:
        return ""
    text = locator.strip()
    parts: list[str] = []
    for raw_part in text.split("/"):
        if ":" not in raw_part:
            continue
        kind, value = raw_part.split(":", 1)
        kind = kind.strip()
        if kind == "sec":
            kind = "section"
        normalized_value = re.sub(r"\s+", "", value.strip())
        parts.append(f"{kind}:{normalized_value}")
    return "/".join(parts)


def _has_placeable_surface(row: LawvmInterlinkRow) -> bool:
    """Whether a row's surface text is expected to occur in rendered prose.

    Jurisdiction adapters own sentinel labels such as XML element names or
    metadata edge names. The neutral placer only attempts string placement for
    actual rendered-reference surfaces; other rows remain valid semantic edges
    but are not painted inline unless they already carry explicit rendered
    spans.
    """
    return row.surface_kind in _PLACEABLE_SURFACE_KINDS and bool(row.surface_text.strip())


def _segment_matches_locator(segment_addr: str, locator: str) -> bool:
    if not locator:
        return True
    if segment_addr == locator:
        return True
    return (
        segment_addr.startswith(locator + "/")
        or segment_addr.endswith("/" + locator)
        or f"/{locator}/" in segment_addr
    )


def _place_surface_text_spans_in_segment_groups(
    surface_text: str,
    segment_groups: list[tuple[str, list[RenderedTextSegment]]],
) -> list[tuple[str, RenderedTextSegment, int]]:
    surface = surface_text
    if not surface.strip():
        return []
    by_date: list[tuple[str, RenderedTextSegment, int]] = []
    for date, segments in segment_groups:
        matches: list[tuple[RenderedTextSegment, int]] = []
        for segment in segments:
            start = segment.text.find(surface)
            if start >= 0:
                matches.append((segment, start))
        if len(matches) == 1:
            segment, start = matches[0]
            by_date.append((date, segment, start))
    return by_date


def _required_surface_token(surface_text: str) -> str:
    tokens = _SURFACE_PREFILTER_TOKEN_RE.findall(surface_text.lower())
    if not tokens:
        return ""
    return max(tokens, key=len)


def place_surface_text_spans_many(
    surface_texts: list[str],
    source_locator: str | None,
    segments_by_date: dict[str, list[RenderedTextSegment]],
) -> dict[str, list[tuple[str, RenderedTextSegment, int]]]:
    """Bulk variant of :func:`place_surface_text_spans` for shared locators.

    For each surface, preserves the same contract as the scalar helper: one
    placement per date only when the exact surface occurs in exactly one rendered
    segment for that date. The empty-locator path groups surfaces by a required
    token so each segment is inspected once for the relevant candidate surfaces,
    instead of scanning every segment once per overlay row.
    """
    surfaces = [surface for surface in dict.fromkeys(surface_texts) if surface.strip()]
    if not surfaces:
        return {}
    locator = _normalize_interlink_locator(source_locator)
    if locator:
        placer = SurfaceTextSpanPlacer(segments_by_date)
        return {
            surface: placer.place(surface, locator)
            for surface in surfaces
        }

    token_to_surfaces: dict[str, list[str]] = {}
    fallback_surfaces: list[str] = []
    for surface in surfaces:
        token = _required_surface_token(surface)
        if token:
            token_to_surfaces.setdefault(token, []).append(surface)
        else:
            fallback_surfaces.append(surface)
    surface_group_prefilters: dict[str, re.Pattern[str]] = {}
    for token, token_surfaces in token_to_surfaces.items():
        if len(token_surfaces) < _SURFACE_GROUP_PREFILTER_MIN_SIZE:
            continue
        # Fast negative check only; exact ``str.find(surface)`` below still owns
        # match identity and coordinates.
        surface_group_prefilters[token] = re.compile(
            "|".join(
                re.escape(surface)
                for surface in sorted(token_surfaces, key=len, reverse=True)
            )
        )

    placements: dict[str, list[tuple[str, RenderedTextSegment, int]]] = {
        surface: [] for surface in surfaces
    }
    segments_by_exact_token: dict[str, dict[str, list[RenderedTextSegment]]] = {}
    for date, segments in segments_by_date.items():
        for segment in segments:
            for token in set(_SURFACE_PREFILTER_TOKEN_RE.findall(segment.text.lower())):
                if token in token_to_surfaces:
                    segments_by_exact_token.setdefault(token, {}).setdefault(
                        date,
                        [],
                    ).append(segment)

    for token, token_surfaces in token_to_surfaces.items():
        group_prefilter = surface_group_prefilters.get(token)
        for date, segments in segments_by_exact_token.get(token, {}).items():
            matches_by_surface: dict[str, list[tuple[RenderedTextSegment, int]]] = {}
            for segment in segments:
                segment_text = segment.text
                if group_prefilter is not None and group_prefilter.search(segment_text) is None:
                    continue
                for surface in token_surfaces:
                    start = segment_text.find(surface)
                    if start >= 0:
                        matches_by_surface.setdefault(surface, []).append((segment, start))
            for surface in token_surfaces:
                matches = matches_by_surface.get(surface, [])
                if len(matches) == 1:
                    segment, start = matches[0]
                    placements[surface].append((date, segment, start))

    if fallback_surfaces:
        fallback_prefilter: re.Pattern[str] | None = None
        if len(fallback_surfaces) >= _SURFACE_GROUP_PREFILTER_MIN_SIZE:
            fallback_prefilter = re.compile(
                "|".join(
                    re.escape(surface)
                    for surface in sorted(fallback_surfaces, key=len, reverse=True)
                )
            )
        for date, segments in segments_by_date.items():
            matches_by_surface: dict[str, list[tuple[RenderedTextSegment, int]]] = {}
            for segment in segments:
                if (
                    fallback_prefilter is not None
                    and fallback_prefilter.search(segment.text) is None
                ):
                    continue
                for surface in fallback_surfaces:
                    start = segment.text.find(surface)
                    if start >= 0:
                        matches_by_surface.setdefault(surface, []).append((segment, start))
            for surface, matches in matches_by_surface.items():
                if len(matches) == 1:
                    segment, start = matches[0]
                    placements[surface].append((date, segment, start))
    return placements


@dataclasses.dataclass(slots=True, eq=False, match_args=False)
class SurfaceTextSpanPlacer:
    """Per-export cache for rendered surface-text placement.

    Transition graph export places neutral viewer surfaces after replay. Overlay
    projection often emits many rows with the same ``label`` surface (for
    example repeated semantic roles), and whole-body overlays have no locator.
    Without a per-export cache, each duplicate row rescans every rendered
    segment at every change-date. The cache is keyed by the exact surface text
    and normalized locator and returns the same immutable placement tuples the
    uncached primitive would return.
    """

    segments_by_date: dict[str, list[RenderedTextSegment]]
    known_locators: frozenset[str] | None = None
    _cache: dict[tuple[str, str], list[tuple[str, RenderedTextSegment, int]]] = (
        dataclasses.field(default_factory=dict)
    )
    _segment_groups_cache: dict[str, list[tuple[str, list[RenderedTextSegment]]]] = (
        dataclasses.field(default_factory=dict)
    )
    _surface_scan_groups_cache: dict[
        tuple[str, str],
        list[tuple[str, list[RenderedTextSegment], int]],
    ] = dataclasses.field(default_factory=dict)
    _locator_segment_index: dict[str, list[tuple[str, list[RenderedTextSegment]]]] | None = None
    _token_segment_groups_cache: dict[str, list[tuple[str, list[RenderedTextSegment]]]] = (
        dataclasses.field(default_factory=dict)
    )
    _token_position_index: dict[str, list[tuple[int, int]]] | None = None
    _token_char_index: dict[str, set[str]] | None = None
    _lower_segment_groups: list[
        tuple[str, list[tuple[RenderedTextSegment, str]]]
    ] | None = None
    _normalization_identity_cache: dict[int, bool] = dataclasses.field(
        default_factory=dict
    )
    _non_identity_normalized_segment_cache: dict[int, tuple[str, list[int]]] = (
        dataclasses.field(default_factory=dict)
    )
    _occurrence_cache: dict[
        tuple[str, str, bool],
        list["OccurrencePlacement"],
    ] = dataclasses.field(default_factory=dict)

    def clear(self) -> None:
        """Drop per-export placement memos at an explicit placer lifecycle seam.

        The placer is constructed for one export pass over immutable rendered
        segments. Clearing loses only acceleration; the next placement rebuilds
        from ``segments_by_date``. Does not authorize replay or mutate legal
        state.
        """

        self._cache.clear()
        self._segment_groups_cache.clear()
        self._surface_scan_groups_cache.clear()
        self._token_segment_groups_cache.clear()
        self._normalization_identity_cache.clear()
        self._non_identity_normalized_segment_cache.clear()
        self._occurrence_cache.clear()
        self._locator_segment_index = None
        self._token_position_index = None
        self._token_char_index = None
        self._lower_segment_groups = None

    def _build_lower_segment_groups(
        self,
    ) -> list[tuple[str, list[tuple[RenderedTextSegment, str]]]]:
        return [
            (date, [(segment, segment.text.lower()) for segment in segments])
            for date, segments in self.segments_by_date.items()
        ]

    def _build_token_position_index(self) -> dict[str, list[tuple[int, int]]]:
        if self._lower_segment_groups is None:
            self._lower_segment_groups = self._build_lower_segment_groups()
        index: dict[str, list[tuple[int, int]]] = {}
        for date_index, (_date, segments) in enumerate(self._lower_segment_groups):
            for segment_index, (_segment, lower_text) in enumerate(segments):
                for segment_token in set(_SURFACE_PREFILTER_TOKEN_RE.findall(lower_text)):
                    index.setdefault(segment_token, []).append(
                        (date_index, segment_index)
                    )
        return index

    @staticmethod
    def _build_token_char_index(
        token_position_index: dict[str, list[tuple[int, int]]],
    ) -> dict[str, set[str]]:
        by_char: dict[str, set[str]] = {}
        for segment_token in token_position_index:
            for char in set(segment_token):
                by_char.setdefault(char, set()).add(segment_token)
        return by_char

    def _segment_groups_for_token(
        self,
        token: str,
    ) -> list[tuple[str, list[RenderedTextSegment]]]:
        cached = self._token_segment_groups_cache.get(token)
        if cached is not None:
            return cached
        if self._lower_segment_groups is None:
            self._lower_segment_groups = self._build_lower_segment_groups()
        if self._token_position_index is None:
            self._token_position_index = self._build_token_position_index()
        if self._token_char_index is None:
            self._token_char_index = self._build_token_char_index(
                self._token_position_index,
            )
        token_char_index = self._token_char_index
        candidate_tokens: Iterable[str]
        if token:
            token_chars = set(token)
            if token_chars:
                rarest_char = min(
                    token_chars,
                    key=lambda char: len(token_char_index.get(char, ())),
                )
                candidate_tokens = token_char_index.get(rarest_char, ())
            else:
                candidate_tokens = self._token_position_index.keys()
        else:
            candidate_tokens = self._token_position_index.keys()
        segment_indexes_by_date: dict[int, set[int]] = {}
        for segment_token in candidate_tokens:
            if token not in segment_token:
                continue
            positions = self._token_position_index[segment_token]
            for date_index, segment_index in positions:
                segment_indexes_by_date.setdefault(date_index, set()).add(
                    segment_index
                )
        groups = [
            (
                date,
                [
                    segments[segment_index][0]
                    for segment_index in sorted(
                        segment_indexes_by_date.get(date_index, ())
                    )
                ],
            )
            for date_index, (date, segments) in enumerate(self._lower_segment_groups)
        ]
        self._token_segment_groups_cache[token] = groups
        return groups

    def _build_locator_segment_index(
        self,
    ) -> dict[str, list[tuple[str, list[RenderedTextSegment]]]]:
        by_locator_date: dict[str, dict[str, list[RenderedTextSegment]]] = {}
        if self.known_locators is not None:
            single_part_locators = {
                locator for locator in self.known_locators if locator and "/" not in locator
            }
            multi_part_locators_by_width: dict[int, set[str]] = {}
            for locator in self.known_locators:
                if not locator or "/" not in locator:
                    continue
                width = len(locator.split("/"))
                multi_part_locators_by_width.setdefault(width, set()).add(locator)
            for date, segments in self.segments_by_date.items():
                for segment in segments:
                    parts = segment.address.split("/")
                    for part in parts:
                        if part in single_part_locators:
                            by_locator_date.setdefault(part, {}).setdefault(
                                date, []
                            ).append(segment)
                    for width, locators in multi_part_locators_by_width.items():
                        if width > len(parts):
                            continue
                        for start in range(len(parts) - width + 1):
                            locator = "/".join(parts[start : start + width])
                            if locator in locators:
                                by_locator_date.setdefault(locator, {}).setdefault(
                                    date, []
                                ).append(segment)
            return {
                locator: list(by_date.items())
                for locator, by_date in by_locator_date.items()
            }

        for date, segments in self.segments_by_date.items():
            for segment in segments:
                parts = segment.address.split("/")
                for start in range(len(parts)):
                    for end in range(start + 1, len(parts) + 1):
                        locator = "/".join(parts[start:end])
                        by_locator_date.setdefault(locator, {}).setdefault(date, []).append(
                            segment
                        )
        return {
            locator: list(by_date.items())
            for locator, by_date in by_locator_date.items()
        }

    def _segment_groups_for_locator(
        self,
        locator: str,
    ) -> list[tuple[str, list[RenderedTextSegment]]]:
        cached = self._segment_groups_cache.get(locator)
        if cached is not None:
            return cached
        if not locator:
            groups = list(self.segments_by_date.items())
        else:
            if self._locator_segment_index is None:
                self._locator_segment_index = self._build_locator_segment_index()
            groups = self._locator_segment_index.get(locator, [])
        self._segment_groups_cache[locator] = groups
        return groups

    def _segment_groups_for_surface(
        self,
        surface_text: str,
        locator: str,
    ) -> list[tuple[str, list[RenderedTextSegment]]]:
        token = _required_surface_token(surface_text)
        if not token:
            return self._segment_groups_for_locator(locator)
        if not locator:
            return self._segment_groups_for_token(token)
        return [
            (
                date,
                [
                    segment
                    for segment in segments
                    if token in segment.text.lower()
                ],
            )
            for date, segments in self._segment_groups_for_locator(locator)
        ]

    def scan_groups_for_surface(
        self,
        surface_text: str,
        locator: str,
    ) -> list[tuple[str, list[RenderedTextSegment], int]]:
        token = _required_surface_token(surface_text)
        key = (locator, token)
        cached = self._surface_scan_groups_cache.get(key)
        if cached is not None:
            return cached
        scoped_groups = self._segment_groups_for_locator(locator)
        if not token:
            groups = [
                (date, segments, len(segments))
                for date, segments in scoped_groups
            ]
            self._surface_scan_groups_cache[key] = groups
            return groups
        if not locator:
            token_groups = dict(self._segment_groups_for_token(token))
            groups = [
                (date, token_groups.get(date, []), len(segments))
                for date, segments in scoped_groups
            ]
            self._surface_scan_groups_cache[key] = groups
            return groups
        groups = [
            (
                date,
                [segment for segment in segments if token in segment.text.lower()],
                len(segments),
            )
            for date, segments in scoped_groups
        ]
        self._surface_scan_groups_cache[key] = groups
        return groups

    def segment_normalization_is_identity(self, segment: RenderedTextSegment) -> bool:
        key = id(segment)
        cached = self._normalization_identity_cache.get(key)
        if cached is not None:
            return cached
        is_identity = _surface_normalization_is_identity(segment.text)
        self._normalization_identity_cache[key] = is_identity
        return is_identity

    def non_identity_normalized_segment(
        self,
        segment: RenderedTextSegment,
    ) -> tuple[str, list[int]]:
        key = id(segment)
        cached = self._non_identity_normalized_segment_cache.get(key)
        if cached is not None:
            return cached
        normalized = _normalize_surface_with_map(segment.text)
        self._non_identity_normalized_segment_cache[key] = normalized
        return normalized

    def place(
        self,
        surface_text: str,
        source_locator: str | None,
    ) -> list[tuple[str, RenderedTextSegment, int]]:
        locator = _normalize_interlink_locator(source_locator)
        key = (surface_text, locator)
        cached = self._cache.get(key)
        if cached is not None:
            return cached
        candidates = _place_surface_text_spans_in_segment_groups(
            surface_text,
            self._segment_groups_for_surface(surface_text, locator),
        )
        self._cache[key] = candidates
        return candidates


# ── Placement v0: surface normalization + offset map ───────────────────────
#
# Normalization collapses the differences between a source-extracted surface and
# its rendered image that are not semantically meaningful: NBSP↔space, runs of
# whitespace, and the dash class (hyphen / en-dash / em-dash / minus). We never
# paint normalized coordinates — every normalized run carries an offset map back
# to the original rendered character offsets so the painted span is exact.

_DASH_CHARS = "-‐‑‒–—―−"
_DASH_CHAR_SET = frozenset(_DASH_CHARS)
_WS_RE = compile_classifier_regex(
    r"\s+",
    classifier_id="substrate.transition_graph_interlinks.whitespace",
    enable_prefilter=False,
)
_NON_ASCII_DASH_CHARS = _DASH_CHARS.replace("-", "")
_SURFACE_NORMALIZATION_CHANGE_RE = compile_classifier_regex(
    rf"[^\S ]|\s{{2,}}|[{re.escape(_NON_ASCII_DASH_CHARS)}]",
    classifier_id="substrate.transition_graph_interlinks.surface_normalization_change",
    enable_prefilter=True,
)
PLACEMENT_NORMALIZATION_ID = "fi.viewer_place.norm.nbsp_ws_dash.v1"


def _normalize_surface_with_map(text: str) -> tuple[str, list[int]]:
    """Normalize a surface for placement and return ``(normalized, offset_map)``.

    ``offset_map[i]`` is the original char offset that normalized char ``i`` came
    from; ``offset_map[len(normalized)]`` is ``len(text)`` (the end sentinel), so a
    normalized match ``[n0:n1]`` maps to original ``[offset_map[n0]:offset_map[n1]]``.
    Whitespace runs collapse to a single space; the dash class normalizes to ``-``.
    """
    norm_chars: list[str] = []
    offset_map: list[int] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch.isspace() or ch == "\xa0":
            norm_chars.append(" ")
            offset_map.append(i)
            i += 1
            while i < n and (text[i].isspace() or text[i] == "\xa0"):
                i += 1
            continue
        if ch in _DASH_CHAR_SET:
            norm_chars.append("-")
        elif ord(ch) < 128:
            norm_chars.append(ch)
        else:
            norm_chars.append(unicodedata.normalize("NFC", ch))
        offset_map.append(i)
        i += 1
    offset_map.append(n)
    return "".join(norm_chars), offset_map


def _normalize_surface(text: str) -> str:
    if _surface_normalization_is_identity(text):
        return text
    normalized, _ = _normalize_surface_with_map(text)
    return normalized


def _surface_normalization_is_identity(text: str) -> bool:
    return (
        _SURFACE_NORMALIZATION_CHANGE_RE.search(text) is None
        and unicodedata.is_normalized("NFC", text)
    )


def _find_all(haystack: str, needle: str) -> list[int]:
    starts: list[int] = []
    if not needle:
        return starts
    pos = haystack.find(needle)
    while pos >= 0:
        starts.append(pos)
        pos = haystack.find(needle, pos + 1)
    return starts


# Placement status / rule-id vocabulary (grammar9 §3). placed_* statuses paint;
# unplaced_* do not. ``placed_ordinal_experimental`` is gated behind an explicit
# flag and is NOT the default ladder path.
PLACEMENT_STATUSES = (
    "placed_exact_unique",
    "placed_normalized_unique",
    "placed_context_unique",
    "placed_ordinal_experimental",
    "unplaced_absent",
    "unplaced_ambiguous",
    "unplaced_unsupported",
)

@dataclasses.dataclass(frozen=True, slots=True, match_args=False)
class OccurrencePlacement:
    """A single per-date placement of one surface occurrence."""

    date: str
    address: str
    segment_index: int
    char_start: int
    char_end: int
    placement_status: str
    rule_id: str
    diagnostic: dict[str, object]


def place_occurrence_spans(
    surface_text: str,
    source_locator: str | None,
    segments_by_date: dict[str, list[RenderedTextSegment]],
    *,
    enable_ordinal_experimental: bool = False,
    placer: "SurfaceTextSpanPlacer | None" = None,
) -> list[OccurrencePlacement]:
    """Place one surface occurrence onto each change-date's rendered text.

    Fail-closed ladder (grammar9 §3): exact_unique -> normalized_unique ->
    normalized_context_unique -> (ordinal only behind an explicit experimental
    flag). >1 normalized match with no context-unique winner -> unplaced_ambiguous
    (not painted). 0 matches on a date -> no placement for that date (per-date
    surface absence is preserved). All normalized matches map back through the
    offset map to exact original rendered coordinates — normalized coordinates are
    never painted.
    """
    if not surface_text.strip():
        return []
    locator = _normalize_interlink_locator(source_locator)
    cache_key: tuple[str, str | None, bool] | None = None
    if placer is not None:
        cache_key = (surface_text, locator, enable_ordinal_experimental)
        cached = placer._occurrence_cache.get(cache_key)
        if cached is not None:
            return cached
    norm_surface = _normalize_surface(surface_text)
    placements: list[OccurrencePlacement] = []
    # Scope to the segments under the source locator. When a reusable per-export
    # placer is supplied, take its locator index (equivalent to the inline
    # ``_segment_matches_locator`` filter — both match the locator as a contiguous
    # part-window of the address — but cached across rows); else filter inline.
    if placer is not None:
        scan_groups = placer.scan_groups_for_surface(surface_text, locator)
    else:
        scoped_groups = [
            (date, [s for s in segments if _segment_matches_locator(s.address, locator)])
            for date, segments in segments_by_date.items()
        ]
        required_token = _required_surface_token(surface_text)
        scan_groups = []
        for date, scoped in scoped_groups:
            if required_token:
                scan_scoped = [
                    segment for segment in scoped if required_token in segment.text.lower()
                ]
            else:
                scan_scoped = scoped
            scan_groups.append((date, scan_scoped, len(scoped)))
    for date, scan_scoped, candidate_segment_count in scan_groups:
        # 1. exact_unique — exact surface occurs exactly once across scoped segments.
        exact_hits: list[tuple[RenderedTextSegment, int]] = []
        for segment in scan_scoped:
            for start in _find_all(segment.text, surface_text):
                exact_hits.append((segment, start))
        if len(exact_hits) == 1:
            segment, start = exact_hits[0]
            placements.append(
                OccurrencePlacement(
                    date=date,
                    address=segment.address,
                    segment_index=segment.segment_index,
                    char_start=start,
                    char_end=start + len(surface_text),
                    placement_status="placed_exact_unique",
                    rule_id="lawvm.viewer_place.exact_unique.v1",
                    diagnostic={
                        "match_count": 1,
                        "candidate_segment_count": candidate_segment_count,
                    },
                )
            )
            continue
        if norm_surface == surface_text and all(
            placer.segment_normalization_is_identity(segment)
            if placer is not None
            else _surface_normalization_is_identity(segment.text)
            for segment in scan_scoped
        ):
            if not exact_hits:
                continue
            ordinal_used = False
            if enable_ordinal_experimental:
                segment, start = exact_hits[0]
                placements.append(
                    OccurrencePlacement(
                        date=date,
                        address=segment.address,
                        segment_index=segment.segment_index,
                        char_start=start,
                        char_end=start + len(surface_text),
                        placement_status="placed_ordinal_experimental",
                        rule_id="lawvm.viewer_place.ordinal_experimental.v1",
                        diagnostic={
                            "match_count": len(exact_hits),
                            "candidate_segment_count": candidate_segment_count,
                            "normalization_id": PLACEMENT_NORMALIZATION_ID,
                            "source_occurrence_ordinal": 0,
                        },
                    )
                )
                ordinal_used = True
            if not ordinal_used:
                placements.append(
                    OccurrencePlacement(
                        date=date,
                        address=exact_hits[0][0].address,
                        segment_index=exact_hits[0][0].segment_index,
                        char_start=-1,
                        char_end=-1,
                        placement_status="unplaced_ambiguous",
                        rule_id="lawvm.viewer_place.ambiguous.v1",
                        diagnostic={
                            "match_count": len(exact_hits),
                            "candidate_segment_count": candidate_segment_count,
                            "normalization_id": PLACEMENT_NORMALIZATION_ID,
                        },
                    )
                )
            continue
        # 2/3. normalized matches with offset map back to exact rendered coords.
        norm_hits: list[tuple[RenderedTextSegment, int, int, list[int] | None]] = []
        for segment in scan_scoped:
            if (
                placer.segment_normalization_is_identity(segment)
                if placer is not None
                else _surface_normalization_is_identity(segment.text)
            ):
                norm_text = segment.text
                offset_map = None
            else:
                if placer is not None:
                    norm_text, offset_map = placer.non_identity_normalized_segment(segment)
                else:
                    norm_text, offset_map = _normalize_surface_with_map(segment.text)
            for nstart in _find_all(norm_text, norm_surface):
                nend = nstart + len(norm_surface)
                norm_hits.append((segment, nstart, nend, offset_map))
        if not norm_hits and not exact_hits:
            # Per-date surface absence: do not paint.
            continue
        if len(norm_hits) == 1:
            segment, nstart, nend, offset_map = norm_hits[0]
            placements.append(
                OccurrencePlacement(
                    date=date,
                    address=segment.address,
                    segment_index=segment.segment_index,
                    char_start=offset_map[nstart] if offset_map is not None else nstart,
                    char_end=offset_map[nend] if offset_map is not None else nend,
                    placement_status="placed_normalized_unique",
                    rule_id="lawvm.viewer_place.normalized_unique.v1",
                    diagnostic={
                        "match_count": 1,
                        "candidate_segment_count": candidate_segment_count,
                        "normalization_id": PLACEMENT_NORMALIZATION_ID,
                    },
                )
            )
            continue
        if len(norm_hits) > 1:
            # 3. normalized_context_unique (ladder rung 3) requires a stored
            #    source-side left/right context window to PREFER one candidate; the
            #    extraction schema does not carry one in v0, so we cannot break the
            #    tie by context here (the rendered-side context fingerprint alone is
            #    not a preference signal). Fail-closed: ambiguous unless the caller
            #    explicitly opts into the experimental scoped-ordinal fallback.
            ordinal_used = False
            if enable_ordinal_experimental:
                segment, nstart, nend, offset_map = norm_hits[0]
                placements.append(
                    OccurrencePlacement(
                        date=date,
                        address=segment.address,
                        segment_index=segment.segment_index,
                        char_start=offset_map[nstart] if offset_map is not None else nstart,
                        char_end=offset_map[nend] if offset_map is not None else nend,
                        placement_status="placed_ordinal_experimental",
                        rule_id="lawvm.viewer_place.ordinal_experimental.v1",
                        diagnostic={
                            "match_count": len(norm_hits),
                            "candidate_segment_count": candidate_segment_count,
                            "normalization_id": PLACEMENT_NORMALIZATION_ID,
                            "source_occurrence_ordinal": 0,
                        },
                    )
                )
                ordinal_used = True
            if not ordinal_used:
                placements.append(
                    OccurrencePlacement(
                        date=date,
                        address=norm_hits[0][0].address,
                        segment_index=norm_hits[0][0].segment_index,
                        char_start=-1,
                        char_end=-1,
                        placement_status="unplaced_ambiguous",
                        rule_id="lawvm.viewer_place.ambiguous.v1",
                        diagnostic={
                            "match_count": len(norm_hits),
                            "candidate_segment_count": candidate_segment_count,
                            "normalization_id": PLACEMENT_NORMALIZATION_ID,
                        },
                    )
                )
    if placer is not None and cache_key is not None:
        placer._occurrence_cache[cache_key] = placements
    return placements


# Backward-compat shim: the overlay placer and a few callers still consume the
# simpler ``(date, segment, char_start)`` exactly-once primitive. Express it on
# top of the v0 ladder (only placed_* spans count; ambiguous/unplaced drop).
def place_surface_text_spans(
    surface_text: str,
    source_locator: str | None,
    segments_by_date: dict[str, list[RenderedTextSegment]],
) -> list[tuple[str, RenderedTextSegment, int]]:
    """Locate a surface string in the rendered text, one placed span per date.

    The neutral span-placement primitive shared by viewer surfaces that paint
    inline over the rendered body. Returns ``(date, segment, char_start)`` for
    each date the occurrence places onto via the v0 ladder (exact_unique or
    normalized_unique). Ambiguous/absent dates yield no placement — the caller
    keeps the row unplaced rather than guessing a span.
    """
    out: list[tuple[str, RenderedTextSegment, int]] = []
    placements = place_occurrence_spans(surface_text, source_locator, segments_by_date)
    by_addr_seg: dict[tuple[str, str, int], RenderedTextSegment] = {}
    for date, segments in segments_by_date.items():
        for segment in segments:
            by_addr_seg[(date, segment.address, segment.segment_index)] = segment
    for placement in placements:
        if not placement.placement_status.startswith("placed_"):
            continue
        segment = by_addr_seg.get(
            (placement.date, placement.address, placement.segment_index)
        )
        if segment is None:
            continue
        out.append((placement.date, segment, placement.char_start))
    return out


# ── Placement v0: source-occurrence grouping + resolution_set ──────────────


def surface_occurrence_id(
    *,
    work_id: str,
    source_locator: str | None,
    source_span_byte_offset: int | None,
    source_span_byte_len: int | None,
    surface_text: str,
    source_artifact_id: str | None = None,
    construction_expression_id: str | None = None,
    fallback_ordinal: int | None = None,
) -> str:
    """Stable id for one written reference occurrence (adversarial merge contract merge key).

    Two extraction rows merge into ONE export-side ``ReferenceExpression`` only
    when they denote the SAME occurrence, established by ONE of two honest
    anchors: (a) a KNOWN canonical source manifestation (``source_artifact_id``)
    plus ``source_locator`` plus the EXACT source span (``span_offset:span_len``)
    — a byte span is a physical position that is only meaningful RELATIVE to a
    manifestation, so it may anchor a merge only when the manifestation is known;
    or (b) an extraction-supplied ``construction_expression_id``, a
    manifestation-independent identity the extractor minted to assert
    same-construction (an honest merge without a byte span). The merge is NEVER
    by normalized ``surface_text`` alone (``surface_text`` is kept in the
    signature only for caller back-compat) — a correction to the earlier
    grammar9 key, which folded normalized surface text into the hash.

    Anchor precedence (fail-closed): a manifestation-anchored EXACT byte span
    anchors the occurrence; else an ``construction_expression_id`` anchors it;
    else the per-row extraction ``fallback_ordinal`` keeps distinct rows apart
    (no merge). Crucially, an ABSENT/empty ``source_artifact_id`` must NOT let a
    manifestation-less byte span collapse distinct rows: with no known
    manifestation, ``empty == empty`` is not a shared physical occurrence, so we
    fall back to the per-row ordinal exactly as the no-span path does.
    """
    manifestation = (source_artifact_id or "").strip()
    if (
        manifestation
        and source_span_byte_offset is not None
        and source_span_byte_len is not None
    ):
        # A byte span is a physical position on a manifestation; it may anchor a
        # merge ONLY when that manifestation (source_artifact_id) is known.
        anchor = f"span:{source_span_byte_offset}:{source_span_byte_len}"
    elif construction_expression_id:
        # Manifestation-independent explicit same-construction identity.
        anchor = f"constr:{construction_expression_id}"
    else:
        # No manifestation-anchored span and no construction identity: keep rows
        # DISTINCT by their per-row ordinal (never merge empty==empty).
        anchor = f"ord:{fallback_ordinal if fallback_ordinal is not None else ''}"
    # A construction-expression id, when present, is ALWAYS folded in — even
    # alongside an exact span — so two distinct constructions can never collapse
    # onto one occurrence merely for sharing a byte window.
    if construction_expression_id and not anchor.startswith("constr:"):
        anchor = f"{anchor}|constr:{construction_expression_id}"
    payload = "␟".join(
        (
            work_id or "",
            source_artifact_id or "",
            _normalize_interlink_locator(source_locator),
            anchor,
        )
    )
    digest = hashlib.sha1(payload.encode("utf-8")).hexdigest()[:16]
    return f"occ_{digest}"


def _resolution_kind_for_group(rows: list[LawvmInterlinkRow]) -> str:
    """Classify a same-occurrence group's denotation (adversarial merge contract).

    ``singleton`` for one resolved member; ``resolved_members`` for an explicitly
    enumerated set (a range or coordination) of more than one distinct resolved
    target; ``open`` when no member carries a resolved target (a vague /
    non-enumerable surface, or a one-of-K ambiguity whose alternatives live in the
    SEPARATE candidate_set — no fake target is invented). The value is deliberately
    ``resolved_members`` and NOT "all-valid targets": completeness of the set is
    not proved by extraction, only that these members were resolved.
    """
    members_with_target = [r for r in rows if (r.target_locator or r.target_work_id)]
    if not members_with_target:
        return "open"
    # Distinct member denotations within the occurrence.
    distinct = {(r.target_work_id, r.target_locator) for r in members_with_target}
    if len(distinct) <= 1:
        return "singleton"
    return "resolved_members"


def _construction_for_group(rows: list[LawvmInterlinkRow], kind: str) -> str:
    """The typed construction of the merged reference expression (adversarial merge contract).

    Range expansion, coordination, and a bare enumeration are DISTINCT typed
    facts and must be preserved as such — never guessed. When extraction tags a
    row with ``reference_construction`` in ``detail_json`` (``range`` /
    ``coordination`` / ``enumeration``), that typed fact is carried through
    verbatim. Absent an extraction tag, a multi-member set is reported as the
    honest generic ``enumerated`` (sub-kind unknown, NOT inferred to be a range or
    a coordination); a one-member set is ``singleton``; an empty set ``open``.
    """
    tagged = {
        str(json.loads(r.detail_json or "{}").get("reference_construction") or "")
        for r in rows
    }
    tagged.discard("")
    if len(tagged) == 1:
        return next(iter(tagged))
    if kind == "singleton":
        return "singleton"
    if kind == "open":
        return "open"
    return "enumerated"


def _resolution_member(row: LawvmInterlinkRow) -> dict[str, object]:
    # Time and branch ride on the member as DISTINCT typed facts (adversarial merge contract): a
    # member resolved only within a time window, or on a specific amendment
    # branch, keeps that qualifier rather than being flattened into a bare target.
    member: dict[str, object] = {
        "target_locator": row.target_locator,
        "target_work_id": row.target_work_id,
        "member_status": row.resolution_status,
    }
    if row.valid_at_start:
        member["valid_at_start"] = row.valid_at_start
    if row.valid_at_end:
        member["valid_at_end"] = row.valid_at_end
    detail = json.loads(row.detail_json or "{}")
    branch = detail.get("branch")
    if branch:
        member["branch"] = branch
    target_key = detail.get("target_key")
    if target_key:
        member["target_key"] = target_key
    return member


def _resolution_set_json(rows: list[LawvmInterlinkRow], kind: str, construction: str) -> str:
    members = [_resolution_member(row) for row in rows if (row.target_locator or row.target_work_id)]
    # Deduplicate members preserving order. The dedup key includes the SEMANTIC
    # discriminators (time window, amendment branch, resolution status) alongside
    # the target: two members at the SAME target but under a different
    # ``valid_at_start``/``valid_at_end`` time window, a different amendment
    # ``branch``, or a different ``member_status`` are DISTINCT typed facts and
    # must be preserved — collapsing on (target_work_id, target_locator) alone
    # would drop them first-wins (a Python-order semantic loss). A member is a
    # true duplicate only when ALL of these coincide.
    seen: set[tuple[object, ...]] = set()
    unique_members: list[dict[str, object]] = []
    for member in members:
        key = (
            member.get("target_work_id"),
            member.get("target_locator"),
            member.get("valid_at_start"),
            member.get("valid_at_end"),
            member.get("branch"),
            member.get("member_status"),
        )
        if key in seen:
            continue
        seen.add(key)
        unique_members.append(member)
    return json.dumps(
        {
            "kind": kind,
            "construction": construction,
            # These are the members extraction RESOLVED for this occurrence — not a
            # certified-complete "all valid targets" set (completeness unproved).
            "completeness": "not_proved",
            "members": unique_members,
        },
        ensure_ascii=False,
        sort_keys=True,
    )


def _candidate_set_json(rows: list[LawvmInterlinkRow]) -> str | None:
    """The one-of-K ambiguity candidate set, kept SEPARATE from resolution_set.

    An AMBIGUOUS member carries the small discrete alternative set the resolver
    refused to pick among (``candidate_work_ids``). That is a fundamentally
    different fact from a range/coordination member (exactly one alternative is
    meant, we do not know which) and MUST NOT be mixed into the resolution_set.
    Returns ``None`` when the occurrence has no ambiguity (no candidate entries).
    """
    entries: list[dict[str, object]] = []
    seen: set[tuple[object, ...]] = set()
    for row in rows:
        if str(row.resolution_status) != "ambiguous":
            continue
        raw = (row.candidate_work_ids or "").strip()
        candidates = tuple(c for c in raw.split("|") if c) if raw else ()
        if not candidates:
            continue
        key = (row.target_locator, candidates)
        if key in seen:
            continue
        seen.add(key)
        entries.append(
            {
                # Which member of the surface this ambiguity disambiguates (a
                # coordination member may itself be ambiguous), never invented.
                "disambiguates": {"target_locator": row.target_locator},
                "candidate_work_ids": list(candidates),
                "status": "ambiguous",
            }
        )
    if not entries:
        return None
    return json.dumps({"members": entries}, ensure_ascii=False, sort_keys=True)


def _merge_detail(
    row: LawvmInterlinkRow,
    extra: dict[str, object],
) -> str:
    detail = json.loads(row.detail_json or "{}")
    detail.update(extra)
    return json.dumps(detail, ensure_ascii=False, sort_keys=True)


def _placement_candidates(
    row: LawvmInterlinkRow,
    placer: SurfaceTextSpanPlacer,
) -> list[OccurrencePlacement]:
    if not _has_placeable_surface(row):
        return []
    return place_occurrence_spans(
        row.surface_text,
        row.source_locator,
        placer.segments_by_date,
        placer=placer,
    )


def place_lawvm_interlinks(
    rows: list[LawvmInterlinkRow],
    *,
    statute_id: str,
    segments_by_date: dict[str, list[RenderedTextSegment]],
) -> list[LawvmInterlinkRow]:
    """Group flattened rows by source occurrence, then place each occurrence once.

    Per adversarial merge contract (export-LOCAL): rows that share a source occurrence are merged into
    one ReferenceExpression; the occurrence is placed ONCE via the fail-closed
    ladder; the ``resolution_set`` (the resolved members) plus a SEPARATE
    ``candidate_set`` (one-of-K ambiguity) plus placement diagnostics are attached
    (inside ``detail_json``), and ONE placed row per (occurrence, date) is emitted
    — collapsing the old N_targets x N_dates fan-out to 1 x N_dates. The viewer
    renders ONE anchor per ``surface_occurrence_id`` and lists every member from
    the resolution_set. When an occurrence does NOT place, its per-target member
    rows pass through (unplaced) so analytics retain every target; pre-placed and
    non-placeable rows likewise pass through, all annotated with grouping metadata.
    """
    # 1. Assign surface_occurrence_id to every row (placeable or not).
    groups: dict[str, list[LawvmInterlinkRow]] = {}
    group_order: list[str] = []
    occ_fields: dict[str, dict[str, object]] = {}
    for ordinal, row in enumerate(rows):
        detail = json.loads(row.detail_json or "{}")
        construction_expression_id = detail.get("construction_expression_id")
        occ_id = surface_occurrence_id(
            work_id=row.source_work_id,
            source_artifact_id=row.source_artifact_id,
            source_locator=row.source_locator,
            source_span_byte_offset=row.source_span_byte_offset,
            source_span_byte_len=row.source_span_byte_len,
            surface_text=row.surface_text,
            construction_expression_id=(
                str(construction_expression_id) if construction_expression_id else None
            ),
            fallback_ordinal=ordinal,
        )
        if occ_id not in groups:
            groups[occ_id] = []
            group_order.append(occ_id)
        groups[occ_id].append(row)

    for occ_id in group_order:
        members = groups[occ_id]
        kind = _resolution_kind_for_group(members)
        construction = _construction_for_group(members, kind)
        fields: dict[str, object] = {
            "surface_occurrence_id": occ_id,
            "resolution_kind": kind,
            "reference_construction": construction,
            "resolution_set_json": _resolution_set_json(members, kind, construction),
            "resolution_set_size": len({
                (m.target_work_id, m.target_locator)
                for m in members
                if (m.target_locator or m.target_work_id)
            }),
        }
        # The one-of-K ambiguity candidate set (if any) rides in a SEPARATE field,
        # never merged into the resolution_set.
        candidate_set = _candidate_set_json(members)
        if candidate_set is not None:
            fields["candidate_set_json"] = candidate_set
            fields["candidate_set_size"] = len(
                json.loads(candidate_set).get("members", [])
            )
        occ_fields[occ_id] = fields

    placed: list[LawvmInterlinkRow] = []
    # One reusable per-export placer over only the queried locators (sibling perf
    # index), threaded through the v0 occurrence-grouping ladder.
    known_locators = frozenset(
        _normalize_interlink_locator(row.source_locator)
        for row in rows
        if not row.rendered_address and _has_placeable_surface(row)
    )
    placer = SurfaceTextSpanPlacer(segments_by_date, known_locators=known_locators)
    for occ_id in group_order:
        members = groups[occ_id]
        base_extra = occ_fields[occ_id]
        representative = members[0]

        # Pre-placed rows: keep them, just annotate with grouping metadata.
        if representative.rendered_address:
            for member in members:
                placed.append(member.with_detail_json(_merge_detail(member, dict(base_extra))))
            continue

        candidates = _placement_candidates(representative, placer)
        if not candidates:
            # No placement candidate on any date. Distinguish a placeable surface
            # that simply did not appear in the rendered text (unplaced_absent —
            # counted in the summary) from a non-placeable edge (e.g. metadata),
            # which carries no placement_status at all.
            placeable = _has_placeable_surface(representative)
            for member in members:
                extra = dict(base_extra)
                if placeable:
                    extra["placement_status"] = "unplaced_absent"
                placed.append(member.with_detail_json(_merge_detail(member, extra)))
            continue

        # Emit ONE placed row per (occurrence, date) when the occurrence places.
        # The full resolution_set rides in detail_json, so the per-target member
        # rows are NOT duplicated here (that is the fan-out collapse that fixes the
        # range/coordination defect).
        placed_outputs: list[LawvmInterlinkRow] = []
        for index, placement in enumerate(candidates):
            if not placement.placement_status.startswith("placed_"):
                continue
            extra = dict(base_extra)
            extra["placement_status"] = placement.placement_status
            extra["placement_rule_id"] = placement.rule_id
            extra["placement_diagnostic_json"] = json.dumps(
                placement.diagnostic, ensure_ascii=False, sort_keys=True
            )
            placed_outputs.append(
                representative.with_rendered_span(
                    interlink_id=f"{occ_id}:rendered:{index}",
                    statute_id=statute_id,
                    effective_date=placement.date,
                    address=placement.address,
                    segment_index=placement.segment_index,
                    char_start=placement.char_start,
                    char_end=placement.char_end,
                ).with_detail_json(
                    _merge_detail(representative, extra)
                )
            )

        if placed_outputs:
            placed.extend(placed_outputs)
            continue

        # Occurrence did not place on any date: pass through the per-target member
        # rows (unplaced) so analytics retain every target, annotated with the
        # grouping metadata + the (ambiguous/absent) status diagnostic.
        unplaced_status = next(
            (
                p.placement_status
                for p in candidates
                if not p.placement_status.startswith("placed_")
            ),
            "unplaced_absent",
        )
        for member in members:
            extra = dict(base_extra)
            extra["placement_status"] = unplaced_status
            placed.append(member.with_detail_json(_merge_detail(member, extra)))
    return placed


def placement_summary(rows: list[LawvmInterlinkRow]) -> dict[str, int]:
    """Aggregate placement outcomes by status — a regression signal.

    Counts distinct surface occurrences by their best (placed) status, plus the
    total occurrence count. Reads grouping/placement fields from ``detail_json``.
    """
    best_status: dict[str, str] = {}
    for row in rows:
        detail = json.loads(row.detail_json or "{}")
        occ_id = detail.get("surface_occurrence_id")
        if not occ_id:
            continue
        status = str(detail.get("placement_status") or "")
        if not status:
            continue
        current = best_status.get(occ_id)
        if current is None:
            best_status[occ_id] = status
        elif status.startswith("placed_") and not current.startswith("placed_"):
            best_status[occ_id] = status
    summary: dict[str, int] = {status: 0 for status in PLACEMENT_STATUSES}
    summary["total_occurrences"] = len(best_status)
    for status in best_status.values():
        summary[status] = summary.get(status, 0) + 1
    return summary
