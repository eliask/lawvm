"""Timeline-integrity break classification for replay-backed query surfaces.

A replayed statute timeline is only as trustworthy as the compile fold that
produced it. When the apply machinery records evidence that an amendment's
effect is missing or was applied against a contradicted precondition, every
downstream answer derived from the timeline at/after that amendment is
UNPROVEN — and the query surfaces (provision-state seam, blame) must surface
that instead of returning clean-looking answers.

This module is the single classifier from replay findings to typed
``TimelineBreak`` records. Two scopes:

- ``scope="statute"`` — the shared-state compile fold itself is unproven from
  the breaking amendment onward. Every query with ``as_of`` at/after the
  break's effective date is unprovable; earlier queries are servable with a
  warning. Classified causes:
    * Targetless ``APPLY.OCCUPANCY_POLICY_VIOLATION`` true violations. Known
      section-target occupancy violations are address-scoped below.
    * any finding whose detail carries ``timeline_fatal: True`` — the
      forward-compatible hook for future timeline-fatal diagnostic classes
      (e.g. a recorded mid-timeline abort). Emitters mark the class once;
      every surface using this module picks it up.

- ``scope="address"`` — one op's effect is missing for a known target, the
  rest of the fold is unaffected. Queries on a matching address at/after the
  break are unprovable; other addresses are untouched (their responses must
  stay byte-identical). Classified causes:
    * ``APPLY.OCCUPANCY_POLICY_VIOLATION`` true violations with a known section
      target (the op's occupancy precondition contradicted that slot state).
      The soft ``allowed_non_primary`` observation is NOT a break.
    * ``APPLY.FAILED_OPERATION`` (a compiled op could not be applied; its
      target's post-amendment state is missing from the timeline).

- ``scope="window"`` — discovery/fallback evidence for a temporary-twin
  window. The document-order compile fold may omit a temporary gap-filler's
  text inside its own in-force window (its slot is held by a
  deferred-commencement twin). ``provision-state`` first attempts to
  materialize a proved legal-time interval from the compiled operation stream;
  if that proof boundary is missing, this break blocks queries on a matching
  address whose ``as_of`` falls INSIDE the window (start-inclusive,
  end-exclusive — the kernel ``expires`` convention). Other addresses and
  other ``as_of`` are untouched. Classified cause:
    * ``APPLY.OCCUPANCY_TEMPORALLY_DISJOINT_INSERT`` → diagnostic code
      ``TEMPORAL.WINDOW_UNMATERIALIZED``.

Deliberately NOT classified as breaks (recorded obligations whose effect is
present and adjudicated): ``APPLY.RELABEL_SKIPPED`` (governed skip),
``APPLY.FALLBACK_WHOLE_SECTION_REPLACE`` (unproven-but-applied fallback),
``TIME.TRIGGER_COVERAGE_INCOMPLETE`` / ``COVERAGE.*`` (compile-path
completeness obligations, not text-state evidence). Widening the class is a
seam-visible semantics change: update the seam spec note when doing so.
"""

from dataclasses import dataclass, replace
from typing import Any, cast
from collections.abc import Iterable, Mapping

from lawvm.core.effect_lifecycle import legal_address_from_wire, legal_address_wire
from lawvm.core.ir import LegalAddress
from lawvm.core.temporal import _validate_optional_iso_date
from lawvm.finland.helpers import _norm_num_token
from lawvm.substrate.canonical_json import JsonValue, canonical_json_bytes


def norm_section_label(s: str) -> str:
    return _norm_num_token(s.replace("*", ""))

OCCUPANCY_VIOLATION_KIND = "APPLY.OCCUPANCY_POLICY_VIOLATION"
FAILED_OPERATION_KIND = "APPLY.FAILED_OPERATION"
DISJOINT_INSERT_KIND = "APPLY.OCCUPANCY_TEMPORALLY_DISJOINT_INSERT"
WINDOW_UNMATERIALIZED_CODE = "TEMPORAL.WINDOW_UNMATERIALIZED"

@dataclass(frozen=True)
class TimelineBreak:
    """Typed record of one timeline-integrity break in a replayed statute."""

    amendment_id: str
    diagnostic_code: str
    scope: str  # "statute | address" | "window"
    target_unit_kind: str = ""
    target_section: str = ""
    target_chapter: str = ""
    effective: str = ""  # ISO date of the breaking amendment; "" = unknown
    reason: str = ""
    # Window-scoped fields (only set for scope="window"). The break governs
    # exactly the interval [window_start, window_end) for the target address.
    # occupant_* identify the deferred-commencement twin holding the slot in
    # document order; rule_id names the apply-policy lane that detected the
    # disjoint insert. Self-evidencing: a consumer can see WHICH temporary
    # act's window is unmaterialized without reading our code.
    window_start: str = ""  # incoming_effective (inclusive first in-force day)
    window_end: str = ""  # incoming_expires (EXCLUSIVE kernel cutoff: first day not in force)
    occupant_source_statute: str = ""
    occupant_effective: str = ""
    rule_id: str = ""
    # The finding can identify the exact address even when its operation
    # cannot be identified. Legacy label-only records cannot prove a splice.
    target_address: LegalAddress | None = None
    op_id: str = ""
    observed_action: str = ""
    occupant_address: LegalAddress | None = None
    occupant_op_id: str = ""
    reconciles_occupancy: bool = False

    def to_wire(self, *, include_identity: bool = False) -> dict[str, Any]:
        wire: dict[str, Any] = {
            "amendment_id": self.amendment_id,
            "diagnostic_code": self.diagnostic_code,
            "scope": self.scope,
            "target_unit_kind": self.target_unit_kind,
            "target_section": self.target_section,
            "target_chapter": self.target_chapter,
            "effective": self.effective,
            "reason": self.reason,
        }
        if self.scope == "window":
            window: dict[str, Any] = {
                "start": self.window_start,
                "end": self.window_end,
                "bounds": "start_inclusive_end_exclusive",
                "source_statute": self.amendment_id,
                "occupant_source_statute": self.occupant_source_statute,
                "occupant_effective": self.occupant_effective,
                "rule_id": self.rule_id,
            }
            if include_identity:
                window["occupant_address"] = legal_address_wire(self.occupant_address)
                window["occupant_op_id"] = self.occupant_op_id or None
            wire["window"] = window
        if include_identity:
            wire["target_address"] = legal_address_wire(self.target_address)
            wire["op_id"] = self.op_id or None
        return wire


def occupancy_address_from_detail(
    detail: Mapping[str, object], member: str = "target_address",
) -> LegalAddress | None:
    value = detail.get(member)
    if value is None:
        return None
    try:
        address = legal_address_from_wire(value)
    except ValueError:
        # A malformed retained witness is unknown scope. It cannot name an
        # operation or authorize a splice, but its finding remains a break.
        return None
    return address if address.leaf_kind() == "section" else None


def occupancy_display_labels(
    detail: Mapping[str, object], address: LegalAddress | None,
) -> tuple[str, str]:
    if address is None:
        return str(detail.get("target_label") or ""), str(detail.get("target_chapter") or "")
    chapter = next((label for kind, label in reversed(address.path) if kind == "chapter"), "")
    return address.leaf_label(), chapter


def _finding_date(value: object) -> str:
    if type(value) is not str:
        return ""
    try:
        _validate_optional_iso_date(value, field="occupancy evidence date")
    except ValueError:
        return ""
    return value


def _finding_operation_id(value: object) -> str:
    return value if type(value) is str and value.strip() == value else ""


def timeline_break_from_finding(
    kind: str, source_statute: str, detail: Mapping[str, object],
) -> TimelineBreak | None:
    """Project the retained finding at its exact scope, before lineage dating."""
    if kind == OCCUPANCY_VIOLATION_KIND:
        if detail.get("allowed_non_primary") is True:
            # Allowed-but-non-primary occupancy note: legitimate lane
            # (e.g. reenactment onto a tombstone), not a break.
            return None
        address = occupancy_address_from_detail(detail)
        target_section, target_chapter = occupancy_display_labels(detail, address)
        named_source = detail.get("incoming_source_statute", source_statute)
        return TimelineBreak(
            amendment_id=source_statute,
            diagnostic_code=kind,
            scope="address" if address is not None or target_section else "statute",
            target_unit_kind="section",
            target_section=target_section,
            target_chapter=target_chapter,
            effective=(
                _finding_date(detail.get("incoming_effective"))
                if named_source == source_statute else ""
            ),
            reason=str(detail.get("current_occupancy") or ""),
            target_address=address,
            op_id=(
                _finding_operation_id(detail.get("op_id"))
                if named_source == source_statute else ""
            ),
            observed_action=str(detail.get("legacy_action") or ""),
        )
    elif kind == FAILED_OPERATION_KIND:
        return TimelineBreak(
            amendment_id=str(detail.get("amendment_id") or source_statute),
            diagnostic_code=kind,
            scope="address",
            target_unit_kind=str(detail.get("target_unit_kind") or ""),
            target_section=str(detail.get("target_section") or ""),
            target_chapter=str(detail.get("target_chapter") or ""),
            reason=str(detail.get("reason_code") or ""),
        )
    elif kind == DISJOINT_INSERT_KIND:
        # Discovery/fallback evidence for a temporary-twin window. The
        # provision-state scheduler may consume this break by proving the
        # exact temporary op payload/bounds/occupant; otherwise it remains
        # a fail-loud window+address block.
        # ``effective`` is seeded to the window start so the break sorts
        # and dedups like any other; window blocking uses the half-open
        # interval below, not this one-sided date.
        window_start = _finding_date(detail.get("incoming_effective"))
        window_end = _finding_date(detail.get("incoming_expires"))
        if window_start and window_end and window_start >= window_end:
            window_end = ""
        address = occupancy_address_from_detail(detail)
        target_section, target_chapter = occupancy_display_labels(detail, address)
        named_source = detail.get("incoming_source_statute", source_statute)
        return TimelineBreak(
            amendment_id=source_statute,
            diagnostic_code=WINDOW_UNMATERIALIZED_CODE,
            scope="window",
            target_unit_kind="section",
            target_section=target_section,
            target_chapter=target_chapter,
            effective=window_start,
            reason=str(detail.get("rule_id") or ""),
            window_start=window_start,
            window_end=window_end,
            occupant_source_statute=str(detail.get("occupant_source_statute") or ""),
            occupant_effective=_finding_date(detail.get("occupant_effective")),
            rule_id=str(detail.get("rule_id") or ""),
            target_address=address,
            op_id=(
                _finding_operation_id(detail.get("op_id"))
                if named_source == source_statute else ""
            ),
            occupant_address=occupancy_address_from_detail(detail, "occupant_address"),
            occupant_op_id=_finding_operation_id(detail.get("occupant_op_id")),
            reconciles_occupancy=detail.get("reconciles_finding") == OCCUPANCY_VIOLATION_KIND,
        )
    elif detail.get("timeline_fatal") is True:
        return TimelineBreak(
            amendment_id=str(detail.get("amendment_id") or source_statute),
            diagnostic_code=kind,
            scope="statute",
            reason=str(detail.get("reason_code") or ""),
        )
    return None


def timeline_breaks_from_findings(findings: Iterable[Any]) -> tuple[TimelineBreak, ...]:
    """Classify replay findings into typed timeline breaks (dates unfilled)."""
    breaks: list[TimelineBreak] = []
    for finding in findings:
        item = timeline_break_from_finding(
            str(getattr(finding, "kind", "") or ""),
            str(getattr(finding, "source_statute", "") or ""),
            getattr(finding, "detail", None) or {},
        )
        if item is not None:
            breaks.append(item)
    return tuple(breaks)


def attach_effective_dates(
    breaks: Iterable[TimelineBreak],
    lineage_records: Iterable[Mapping[str, Any]],
    *,
    occupancy_date_from_lineage: bool = True,
) -> tuple[TimelineBreak, ...]:
    """Date lineage-owned breaks and preserve the historical occupancy projection."""
    effective_by_id = {
        str(record.get("statute_id") or ""): str(record.get("effective_date") or "")
        for record in lineage_records
    }
    return tuple(
        replace(item, effective=effective_by_id.get(item.amendment_id, ""))
        if item.scope != "window" and (
            occupancy_date_from_lineage
            if item.diagnostic_code == OCCUPANCY_VIOLATION_KIND else not item.effective
        )
        else item
        for item in breaks
    )


def _sort_key(item: TimelineBreak) -> tuple[str, str, str]:
    # Unknown effective dates sort FIRST: an undatable break must be treated
    # as governing every as_of (conservative), so it is the earliest.
    return (item.effective or "0000-00-00", item.amendment_id, item.diagnostic_code)


def break_wire_sort_key(
    wire: Mapping[str, object], *, include_identity: bool,
) -> tuple[str, ...]:
    key = (
        str(wire["effective"] or "0000-00-00"),
        str(wire["amendment_id"]),
        str(wire["diagnostic_code"]),
    )
    return (*key, canonical_json_bytes(cast(JsonValue, wire)).decode()) if include_identity else key


def sorted_breaks(
    breaks: Iterable[TimelineBreak], *, include_identity: bool = False,
) -> tuple[TimelineBreak, ...]:
    """Sort breaks chronologically and drop exact duplicates."""
    if include_identity:
        by_wire = {
            break_wire_sort_key(item.to_wire(include_identity=True), include_identity=True): item
            for item in breaks
        }
        return tuple(by_wire[key] for key in sorted(by_wire))
    return tuple(sorted(set(breaks), key=_sort_key))


def break_governs_as_of(item: TimelineBreak, as_of: str) -> bool:
    """True when ``as_of`` is governed by the break.

    Statute/address breaks govern every ``as_of`` at/after their effective date
    (and undatable breaks govern always). Window breaks govern ONLY inside
    ``[window_start, window_end)`` — outside the window the timeline is
    materialized normally and the answer is provable.
    """
    if item.scope == "window":
        # window_end carries the kernel's EXCLUSIVE expires cutoff (first day
        # NOT in force): on window_end itself the deferred twin commences and
        # the fold-materialized permanent text is correct, so the guard lifts
        # exactly there. An undatable window (missing either bound) governs
        # always (conservative).
        if not item.window_start or not item.window_end or item.window_start >= item.window_end:
            return True
        return item.window_start <= as_of < item.window_end
    if not item.effective:
        return True
    return item.effective <= as_of


def break_matches_section(
    item: TimelineBreak,
    *,
    section_label: str,
    chapter_label: str = "",
) -> bool:
    """True when an address/window-scoped break targets the queried section."""
    if item.scope not in ("address", "window"):
        return False
    if item.target_unit_kind in ("chapter", "part"):
        # Container-scoped failed op: match when the queried chapter is the
        # failed container (unknown query chapter = conservative match).
        if not item.target_chapter and not item.target_section:
            return False
        container = item.target_chapter or item.target_section
        if not chapter_label:
            return True
        return norm_section_label(chapter_label) == norm_section_label(container)
    if not item.target_section or not section_label:
        return False
    if norm_section_label(item.target_section) != norm_section_label(section_label):
        return False
    if item.target_chapter and chapter_label:
        return norm_section_label(item.target_chapter) == norm_section_label(chapter_label)
    return True


def break_matches_address(
    item: TimelineBreak, address: LegalAddress | None, *, unresolved_suffix: bool = False,
) -> bool:
    if address is None:
        return False
    if item.target_address is not None:
        if address.has_prefix(item.target_address):
            return True
        if not unresolved_suffix or address.root is not None or address.ordinals:
            return False
        # A request without a resolved candidate may omit enclosing units.
        # Compare its section suffix without inventing an exact match.
        section_depth = next(
            (depth for depth, (kind, _) in enumerate(address.path, 1) if kind == "section"),
            0,
        )
        return bool(section_depth) and item.target_address.path[-section_depth:] == address.path[:section_depth]
    section = next((label for kind, label in reversed(address.path) if kind == "section"), "")
    chapter = next((label for kind, label in reversed(address.path) if kind == "chapter"), "")
    return break_matches_section(item, section_label=section, chapter_label=chapter)


__all__ = [
    "TimelineBreak",
    "WINDOW_UNMATERIALIZED_CODE",
    "DISJOINT_INSERT_KIND",
    "timeline_breaks_from_findings",
    "attach_effective_dates",
    "sorted_breaks",
    "break_governs_as_of",
    "break_matches_section",
    "break_matches_address",
]
