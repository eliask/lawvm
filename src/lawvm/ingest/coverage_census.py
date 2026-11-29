"""Deterministic OMISSION census — the coverage-ledger verifier (NEW mechanism).

Every existing ingest mechanism verifies the units it EXTRACTED (garble suspects,
table fallbacks, de-facsimile ledger gates, vision corroboration). NOTHING audits
what was DROPPED: a missing page / column / annex / op emits zero pendings and is
therefore INVISIBLE — a silent hole. Phase A's XML↔PDF reference catches this as
``op_missing``, but phases B/C (born-digital structure, appendix tables) have no
reference. This module is that missing reference, done the cheap deterministic way.

Mechanism (two complementary deterministic checks over ONE page/document):

  * **Ink coverage** — build a ledger of every source INK region (born-digital:
    one region per text-layer line, with its geometry) and verify each is CLAIMED
    by some emitted unit's span (bbox coverage). An unclaimed non-furniture region
    is a silent hole → typed ``pdf.omission_suspect``. Running headers / footers /
    page numbers are distinguished as FURNITURE by GEOMETRY (margin band + a bare
    page number OR cross-page recurrence — the SAME affordances Level-1 uses), not
    guessed away by content; a furniture region left unclaimed is not a false alarm,
    everything else is FLAGGED (a false omission-flag is a typed row to review; a
    missed omission is a silent hole — we err toward flagging).

  * **Sequence continuity** — a gap in the page-number or ``§``/Article ordinal
    sequence (an ordinal present up to N, absent at N+1, present again at N+2) is a
    dropped page/section → typed ``pdf.sequence_gap``. Deterministic over the
    ordinals DERIVED from the source (label DERIVED from the pdf for an off-path
    verify is allowed; the label is never CONSUMED back into extraction).

The interface is PRODUCER-NEUTRAL over WHERE ink comes from: ``InkRegion`` carries
only ``(page, bbox, text, band, is_furniture)``, so a born-digital text-layer
projection and a future SCAN ink-projection (one region per connected component,
``text=""``) satisfy the same contract and the coverage check downstream is
identical. Only ``ink_regions_from_page_elements`` is born-digital-specific.

Discipline: PURE + deterministic (no model, no network); ADDITIVE and OPT-IN — this
is a SEPARATE verify pass that CONSUMES an already-produced simulacrum, so wiring it
in changes NO producer output (the no-ledger path is byte-identical). Findings are
emitted into the EXISTING typed-residual channel
(``lawvm.core.source_document.coverage.Residual`` / ``ResidualFamily``), never a
bespoke stream.
"""
from dataclasses import dataclass
from typing import TYPE_CHECKING
from collections.abc import Iterable, Mapping, Sequence

if TYPE_CHECKING:
    from collections import Counter

from lawvm.core.op_equivalence import DEFAULT_FOLD_PROFILE, FoldProfile
from lawvm.core.source_document.anchors import BBox, SourceAnchor
from lawvm.core.source_document.coverage import (
    RegionOwnership,
    Residual,
    ResidualFamily,
)
from lawvm.core.source_document.ir import SourceDocumentNode
from lawvm.ingest.page_elements import (
    PageElements,
    line_is_bare_page_number,
    line_section_number,
)
from lawvm.ingest.page_level import _is_furniture_candidate, _recurrence_key
from lawvm.ingest.simulacrum import PageSimulacrum

# A source ink region is CLAIMED when this fraction of its area lies inside some
# emitted unit's bbox. A born-digital unit's bbox is the axis-aligned UNION of its
# owned lines, so a genuinely-owned line sits ~fully inside it; 0.5 tolerates minor
# rounding / a marginally-wider neighbour without masking a dropped unit.
_MIN_COVERAGE = 0.5

# A sequence gap wider than this is treated as a STRUCTURAL boundary (a new chapter
# restarting numbering, a large legitimate jump), NOT a dropped unit — flagging
# thousands of "missing" ordinals across such a jump would be noise. A dropped unit
# leaves a gap of exactly 2 (N, N+2), well inside this bound.
_MAX_GAP_SPAN = 4

# Bottom-up unitizer: a vertical gap between two stacked source lines wider than this
# multiple of the local (median) line height starts a NEW connected component (a
# paragraph/block break). This is the SECOND, INDEPENDENT unitization — a
# connected-component grouping of the raw ink that owes NOTHING to the producer's
# top-down segmentation, so where the two DISAGREE the shared-segmentation
# common-cause is broken and the locus is escalated (typed), never silently trusted.
_BOTTOM_UP_GAP_RATIO = 1.8

# --------------------------------------------------------------------------- #
# Producer-neutral ink-region interface.                                        #
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True)
class InkRegion:
    """One source ink/content region the census must see ACCOUNTED for.

    Producer-neutral: a born-digital page projects one region per text-layer line
    (``text`` populated); a future scan page projects one region per connected ink
    component (``text=""``). ``is_furniture`` is the DETERMINISTIC geometry verdict
    (margin band + bare-page-number / recurrence) — an unclaimed furniture region is
    not an omission alarm, an unclaimed content region is.
    """

    page_num: int
    bbox: BBox
    text: str = ""
    band: str | None = None
    is_furniture: bool = False


@dataclass(frozen=True, slots=True)
class PageCensus:
    """Per-page coverage accounting (the compass; residuals carry the holes)."""

    page_num: int
    ink_total: int
    ink_furniture: int
    claimed: int
    unclaimed_content: int
    coverage_ratio: float
    residuals: tuple[Residual, ...]


@dataclass(frozen=True, slots=True)
class CensusLedger:
    """Whole-document census: per-page coverage + document-level sequence gaps.

    ``hierarchy_residuals`` roll a fully-dropped UNIT (a whole page, or a bottom-up
    block of lines claimed by nothing) up to its COARSEST level and type it
    ``pdf.omission_suspect`` with the level named in the detail (the line-level
    findings are already on ``pages[].residuals``); ``reconciliation_residuals`` type
    a parent↔child text-conservation mismatch (a unit whose emitted text does not
    reconcile with the raw source lines its bbox CLAIMS — a dropped intra-unit span or
    an over-claim); ``unitizer_residuals`` type a top-down/bottom-up unit-boundary
    CROSSING (the two independent unitizations disagree → common-cause segmentation
    escalation, ``pdf.reading_order_ambiguous``). All are ADDITIVE typed rows on the
    same residual channel — never a mutation of any producer output.
    """

    pages: tuple[PageCensus, ...]
    sequence_residuals: tuple[Residual, ...]
    hierarchy_residuals: tuple[Residual, ...] = ()
    reconciliation_residuals: tuple[Residual, ...] = ()
    unitizer_residuals: tuple[Residual, ...] = ()

    @property
    def residuals(self) -> tuple[Residual, ...]:
        """All typed omission findings (per-page unclaimed ink + sequence + hierarchy)."""
        out: list[Residual] = []
        for pc in self.pages:
            out.extend(pc.residuals)
        out.extend(self.sequence_residuals)
        out.extend(self.hierarchy_residuals)
        out.extend(self.reconciliation_residuals)
        out.extend(self.unitizer_residuals)
        return tuple(out)

    @property
    def omission_count(self) -> int:
        return sum(pc.unclaimed_content for pc in self.pages)


# --------------------------------------------------------------------------- #
# Born-digital ink projection (the one producer-specific adapter).              #
# --------------------------------------------------------------------------- #


def ink_regions_from_page_elements(
    page_elements: PageElements,
    *,
    recurrence: Mapping[str, int] | None = None,
    page_count: int = 1,
) -> tuple[InkRegion, ...]:
    """Project a born-digital page's text-layer lines into ``InkRegion``s.

    One region per line that carries geometry (a line without a bbox cannot be
    covered-checked, so it is skipped — the census is a GEOMETRY verifier). Furniture
    is the deterministic Level-1 verdict (``_is_furniture_candidate``): a bare page
    number OR a line recurring at the same margin band across pages.
    """
    rec = recurrence if recurrence is not None else {}
    out: list[InkRegion] = []
    for line in page_elements.page_lines:
        if line.bbox is None or not line.text.strip():
            continue
        rk = _recurrence_key(line.text, line)
        band_count = rec.get(rk) if rk is not None else None
        furniture = _is_furniture_candidate(line.text, line, band_count, page_count)
        out.append(
            InkRegion(
                page_num=page_elements.page_num,
                bbox=line.bbox,
                text=line.text,
                band=line.band,
                is_furniture=furniture,
            )
        )
    return tuple(out)


# --------------------------------------------------------------------------- #
# Claimed spans (from an already-produced simulacrum).                          #
# --------------------------------------------------------------------------- #


def _walk_nodes(nodes: Iterable[SourceDocumentNode]) -> Iterable[SourceDocumentNode]:
    for n in nodes:
        yield n
        yield from _walk_nodes(n.children)


def claimed_boxes(simulacrum: PageSimulacrum) -> tuple[BBox, ...]:
    """Every emitted unit's claimed bbox on this page (walks nested children).

    A node without geometry (``anchor.bbox is None``) claims no region — it is
    silently absent from the ledger of claims, so any ink it should have covered
    stays unclaimed and is FLAGGED (err toward flagging, never toward assuming).
    """
    boxes: list[BBox] = []
    for node in _walk_nodes(simulacrum.nodes):
        if node.anchor.bbox is not None:
            boxes.append(node.anchor.bbox)
    return tuple(boxes)


# --------------------------------------------------------------------------- #
# Coverage geometry.                                                            #
# --------------------------------------------------------------------------- #


def _coverage_fraction(ink: BBox, claim: BBox) -> float:
    """Fraction of ``ink``'s area contained inside ``claim`` (axis-aligned)."""
    ix0 = max(ink.x0, claim.x0)
    iy0 = max(ink.y0, claim.y0)
    ix1 = min(ink.x1, claim.x1)
    iy1 = min(ink.y1, claim.y1)
    if ix1 <= ix0 or iy1 <= iy0:
        return 0.0
    inter = (ix1 - ix0) * (iy1 - iy0)
    area = (ink.x1 - ink.x0) * (ink.y1 - ink.y0)
    if area <= 0.0:
        return 0.0
    return inter / area


def _is_claimed(ink: BBox, claims: Sequence[BBox], min_coverage: float) -> bool:
    return any(_coverage_fraction(ink, c) >= min_coverage for c in claims)


def page_census(
    ink_regions: Sequence[InkRegion],
    claims: Sequence[BBox],
    *,
    artifact_digest: str,
    page_num: int,
    min_coverage: float = _MIN_COVERAGE,
) -> PageCensus:
    """Account for every ink region against the claimed spans on one page.

    An unclaimed non-furniture region → a ``pdf.omission_suspect`` residual carrying
    the offending snippet + its geometry. Furniture left unclaimed is recorded but
    NOT flagged (distinguished by geometry, never dropped silently). Coverage ratio
    counts furniture as content-neutral (ratio over the CONTENT regions).
    """
    residuals: list[Residual] = []
    ink_total = len(ink_regions)
    ink_furniture = sum(1 for r in ink_regions if r.is_furniture)
    claimed = 0
    unclaimed_content = 0
    for region in ink_regions:
        if _is_claimed(region.bbox, claims, min_coverage):
            claimed += 1
            continue
        if region.is_furniture:
            # Distinguished as furniture by GEOMETRY (band + bare-page/recurrence);
            # an unclaimed running header is not a dropped op. Recorded, not flagged.
            continue
        unclaimed_content += 1
        b = region.bbox
        anchor = SourceAnchor(
            artifact_digest=artifact_digest,
            locator=f"page={page_num};bbox={b.x0},{b.y0},{b.x1},{b.y1}",
            page_num=page_num,
            bbox=b,
        )
        residuals.append(
            Residual(
                family=ResidualFamily.PDF_OMISSION_SUSPECT,
                ownership=RegionOwnership.RESIDUAL,
                anchor=anchor,
                snippet=region.text,
                detail=(
                    "source ink region is not claimed by any emitted unit "
                    "(silent-drop suspect) [level=line]"
                ),
            )
        )
    # Coverage ratio is over CONTENT regions (furniture is content-neutral): a
    # claimed furniture header should neither help nor hurt the content-coverage
    # score, so subtract claimed furniture from ``claimed`` before the ratio.
    content_total = ink_total - ink_furniture
    claimed_content = claimed - sum(
        1
        for r in ink_regions
        if r.is_furniture and _is_claimed(r.bbox, claims, min_coverage)
    )
    ratio = claimed_content / content_total if content_total > 0 else 1.0
    return PageCensus(
        page_num=page_num,
        ink_total=ink_total,
        ink_furniture=ink_furniture,
        claimed=claimed,
        unclaimed_content=unclaimed_content,
        coverage_ratio=ratio,
        residuals=tuple(residuals),
    )


# --------------------------------------------------------------------------- #
# Sequence continuity.                                                          #
# --------------------------------------------------------------------------- #


def _leading_int(label: str) -> int | None:
    """First maximal digit run in a label (``"4 §"``→4, ``"§ 5"``→5, ``"Art. 5"``→5)."""
    digits = ""
    for ch in label:
        if ch.isdigit():
            digits += ch
        elif digits:
            break
    return int(digits) if digits else None


def section_ordinals(
    simulacra: Sequence[PageSimulacrum],
) -> tuple[tuple[int, int], ...]:
    """``(ordinal, page_num)`` for every emitted unit whose head is a ``§``/Article label.

    Derived from the EMITTED units (the claimed stream), in document order. A dropped
    section leaves a hole in this ordinal run that ``sequence_gap_residuals`` reports.
    """
    out: list[tuple[int, int]] = []
    for sim in simulacra:
        for node in _walk_nodes(sim.nodes):
            head = node.text.split("\n", 1)[0] if node.text else ""
            label = line_section_number(head)
            if label is None:
                continue
            val = _leading_int(label)
            if val is not None:
                out.append((val, sim.page_num))
    return tuple(out)


def page_ordinals(
    page_elements: Sequence[PageElements],
) -> tuple[tuple[int, int], ...]:
    """``(printed_page_number, page_index)`` from bare-page-number furniture lines.

    A gap in the PRINTED page-number run (10, 11, 13) is a physically dropped page —
    a source-completeness omission, detected on the ink itself.
    """
    out: list[tuple[int, int]] = []
    for pe in page_elements:
        for line in pe.page_lines:
            if line_is_bare_page_number(line.text):
                val = _leading_int(line.text)
                if val is not None:
                    out.append((val, pe.page_num))
                    break  # one page number per physical page
    return tuple(out)


def sequence_gap_residuals(
    ordinals: Sequence[tuple[int, int]],
    *,
    artifact_digest: str,
    kind: str,
    max_gap_span: int = _MAX_GAP_SPAN,
) -> tuple[Residual, ...]:
    """Typed ``pdf.sequence_gap`` residuals for holes in an ascending ordinal run.

    ``ordinals`` is ``(value, page_num)``. For each pair of consecutive DISTINCT
    present values ``a < b`` with ``1 < b - a <= max_gap_span``, every missing integer
    in ``(a, b)`` is a dropped page/section. A gap wider than ``max_gap_span`` is a
    structural boundary (chapter renumber), not a drop, and is left unflagged.
    """
    present = sorted({v for v, _ in ordinals})
    page_of = {v: p for v, p in ordinals}
    residuals: list[Residual] = []
    for a, b in zip(present, present[1:], strict=False):
        span = b - a
        if span <= 1 or span > max_gap_span:
            continue
        for missing in range(a + 1, b):
            page = page_of.get(a, 0)
            anchor = SourceAnchor(
                artifact_digest=artifact_digest,
                locator=f"page={page};seq_gap={kind}={missing}",
                page_num=page if page > 0 else None,
            )
            residuals.append(
                Residual(
                    family=ResidualFamily.PDF_SEQUENCE_GAP,
                    ownership=RegionOwnership.RESIDUAL,
                    anchor=anchor,
                    snippet=str(missing),
                    detail=(
                        f"{kind} ordinal {missing} is missing between {a} and {b} "
                        "(dropped page/section suspect)"
                    ),
                )
            )
    return tuple(residuals)


# --------------------------------------------------------------------------- #
# Hierarchical conservation (doc→page→block→line) + two-unitizer escalation.    #
# --------------------------------------------------------------------------- #


def _content_indexes(ink_regions: Sequence[InkRegion]) -> tuple[int, ...]:
    """Indexes of the CONTENT (non-furniture) ink regions — the census universe."""
    return tuple(i for i, r in enumerate(ink_regions) if not r.is_furniture)


def _line_owner(
    ink: BBox,
    claims: Sequence[BBox],
    *,
    min_coverage: float,
) -> int | None:
    """ONE-TO-ONE ownership: the claim index that covers ``ink`` the MOST (≥ threshold).

    A source line is owned by AT MOST ONE emitted unit — the one whose bbox contains it
    most tightly (argmax coverage). This is the "ownership tightening": a large parent
    bbox that merely GRAZES a line another unit tightly holds does NOT claim it, so a
    loose union bbox cannot appropriate a neighbour's / another column's text. Ties
    (equal coverage) resolve to the lowest index (deterministic). ``None`` when no claim
    reaches ``min_coverage`` — the line is then unclaimed (an omission).
    """
    best_idx: int | None = None
    best_cov = 0.0
    for ci, claim in enumerate(claims):
        cov = _coverage_fraction(ink, claim)
        if cov > best_cov:
            best_cov = cov
            best_idx = ci
    return best_idx if best_cov >= min_coverage else None


def bottom_up_units(
    ink_regions: Sequence[InkRegion],
    *,
    page_width: float = 0.0,
    gap_ratio: float = _BOTTOM_UP_GAP_RATIO,
) -> tuple[tuple[int, ...], ...]:
    """SECOND, independent unitization: connected components of the raw ink.

    Groups CONTENT ink regions bottom-up by vertical adjacency (a gap wider than
    ``gap_ratio`` × the local median line height starts a new block), split by a
    coarse column band (x-midpoint vs ``page_width``/2 when known) so a two-column
    page is not spuriously interleaved. Owes NOTHING to the producer's top-down
    segmentation — that independence is the whole point (shared segmentation is a
    common-cause failure; a genuine second witness is not). Returns blocks of ink
    indexes in deterministic (column, top→down) order. Producer-neutral: a scan
    ink-projection's connected components satisfy the same contract.
    """
    content = _content_indexes(ink_regions)
    if not content:
        return ()

    def _col(i: int) -> int:
        b = ink_regions[i].bbox
        if page_width > 0.0 and (b.x0 + b.x1) / 2.0 > page_width / 2.0:
            return 1
        return 0

    heights = [
        ink_regions[i].bbox.y1 - ink_regions[i].bbox.y0
        for i in content
        if ink_regions[i].bbox.y1 > ink_regions[i].bbox.y0
    ]
    median_h = sorted(heights)[len(heights) // 2] if heights else 0.0
    threshold = gap_ratio * median_h if median_h > 0.0 else 0.0

    blocks: list[tuple[int, ...]] = []
    for col in sorted({_col(i) for i in content}):
        # Top-first: larger y is higher on the page (PDF origin bottom-left).
        col_idx = sorted(
            (i for i in content if _col(i) == col),
            key=lambda i: -ink_regions[i].bbox.y1,
        )
        cur: list[int] = []
        prev_bottom: float | None = None
        for i in col_idx:
            b = ink_regions[i].bbox
            if prev_bottom is not None and threshold > 0.0:
                gap = prev_bottom - b.y1
                if gap > threshold:
                    blocks.append(tuple(cur))
                    cur = []
            cur.append(i)
            prev_bottom = b.y0
        if cur:
            blocks.append(tuple(cur))
    return tuple(blocks)


def _is_multicolumn_page(
    ink_regions: Sequence[InkRegion], page_width: float, *, min_per_column: int = 3
) -> bool:
    """Both x-centre halves substantially populated → a multi-column page.

    The deterministic bottom-up unitizer groups by vertical adjacency within a column;
    it CANNOT adjudicate multi-column READING ORDER (which column-run continues which —
    a genuinely hard, separate problem). On such a page the bottom-up blocks and the
    producer's column-major reading order systematically differ for reasons that are NOT
    a segmentation defect, so a unit-boundary "crossing" there is uninformative (it fires
    on nearly every multi-column page). The escalation is therefore SCOPED to pages where
    the deterministic unitizer is trustworthy (single-column); multi-column reading-order
    disagreement is out of this deterministic pass's scope, not silently trusted.
    """
    if page_width <= 0.0:
        return False
    left = right = 0
    for i in _content_indexes(ink_regions):
        b = ink_regions[i].bbox
        if (b.x0 + b.x1) / 2.0 > page_width / 2.0:
            right += 1
        else:
            left += 1
    return left >= min_per_column and right >= min_per_column


def top_down_units(
    ink_regions: Sequence[InkRegion],
    claims: Sequence[BBox],
    *,
    min_coverage: float = _MIN_COVERAGE,
) -> tuple[tuple[int, ...], ...]:
    """FIRST unitization: partition content ink by the claim bbox that owns it.

    Each content ink index is assigned to the claim that owns it ONE-TO-ONE (argmax
    coverage, :func:`_line_owner`); an unclaimed index is its own singleton. The
    partition universe is exactly ``bottom_up_units``' universe, so the two are directly
    comparable. Using argmax (not first-cover) keeps overlapping union bboxes from
    fragmenting the partition — a line lands with its tightest owner, not the first that
    grazes it.
    """
    content = _content_indexes(ink_regions)
    by_claim: dict[int, list[int]] = {}
    singletons: list[tuple[int, ...]] = []
    for i in content:
        owner = _line_owner(ink_regions[i].bbox, claims, min_coverage=min_coverage)
        if owner is None:
            singletons.append((i,))
        else:
            by_claim.setdefault(owner, []).append(i)
    units = [tuple(v) for _, v in sorted(by_claim.items())]
    return tuple(units + singletons)


def _crossing_units(
    top_down: Sequence[tuple[int, ...]],
    bottom_up: Sequence[tuple[int, ...]],
) -> tuple[tuple[int, ...], ...]:
    """Top-down units that CROSS a bottom-up boundary (mutual, non-nested disagreement).

    A unit is a crossing iff it draws content from ≥2 bottom-up blocks AND at least one
    of those blocks STRADDLES the unit (has a member outside it). A pure refinement
    (one unitizer strictly finer than the other) is NOT a crossing — every unit then
    touches one block, or wholly contains the blocks it touches — so a clean document
    escalates nothing; only a genuine mutual boundary conflict does.
    """
    b_of: dict[int, int] = {}
    for bid, blk in enumerate(bottom_up):
        for i in blk:
            b_of[i] = bid
    out: list[tuple[int, ...]] = []
    for unit in top_down:
        members = set(unit)
        bids = {b_of[i] for i in unit if i in b_of}
        if len(bids) < 2:
            continue
        straddles = any(
            any(m not in members for m in bottom_up[bid]) for bid in bids
        )
        if straddles:
            out.append(unit)
    return tuple(out)


def _snippet_of(ink_regions: Sequence[InkRegion], idxs: Sequence[int]) -> str:
    ordered = sorted(idxs, key=lambda i: -ink_regions[i].bbox.y1)
    return "\n".join(ink_regions[i].text for i in ordered if ink_regions[i].text)


def unitizer_disagreement_residuals(
    top_down: Sequence[tuple[int, ...]],
    bottom_up: Sequence[tuple[int, ...]],
    ink_regions: Sequence[InkRegion],
    *,
    artifact_digest: str,
    page_num: int,
) -> tuple[Residual, ...]:
    """Typed escalation for each locus where the two unitizations mutually disagree."""
    residuals: list[Residual] = []
    for unit in _crossing_units(top_down, bottom_up):
        bbox = _union_bbox([ink_regions[i].bbox for i in unit])
        anchor = SourceAnchor(
            artifact_digest=artifact_digest,
            locator=f"page={page_num};unitizer_crossing={','.join(str(i) for i in unit)}",
            page_num=page_num,
            bbox=bbox,
        )
        residuals.append(
            Residual(
                family=ResidualFamily.PDF_READING_ORDER_AMBIGUOUS,
                ownership=RegionOwnership.RESIDUAL,
                anchor=anchor,
                snippet=_snippet_of(ink_regions, unit),
                detail=(
                    "top-down and bottom-up unitizers disagree on this unit's "
                    "boundary (independent segmentation crossing — escalate)"
                ),
            )
        )
    return tuple(residuals)


def _union_bbox(boxes: Sequence[BBox]) -> BBox | None:
    if not boxes:
        return None
    return BBox(
        x0=min(b.x0 for b in boxes),
        y0=min(b.y0 for b in boxes),
        x1=max(b.x1 for b in boxes),
        y1=max(b.y1 for b in boxes),
    )


def hierarchy_omission_residuals(
    ink_regions: Sequence[InkRegion],
    claims: Sequence[BBox],
    bottom_up: Sequence[tuple[int, ...]],
    *,
    artifact_digest: str,
    page_num: int,
    min_coverage: float = _MIN_COVERAGE,
) -> tuple[Residual, ...]:
    """Roll a fully-dropped UNIT up to its coarsest level and type it (page / block).

    The line level is already covered by :func:`page_census`; this adds the COARSE
    levels: a page whose every content region is unclaimed → one ``level=page``
    omission; else each bottom-up block claimed by nothing → one ``level=block``
    omission. A dropped unit at ANY level is a typed ``pdf.omission_suspect``, never a
    silent hole; erring toward flagging (a false flag is a review row, a miss is a hole).
    """
    content = _content_indexes(ink_regions)
    if not content:
        return ()
    claimed = {
        i
        for i in content
        if any(
            _coverage_fraction(ink_regions[i].bbox, c) >= min_coverage for c in claims
        )
    }

    def _residual(idxs: Sequence[int], level: str) -> Residual:
        bbox = _union_bbox([ink_regions[i].bbox for i in idxs])
        loc = f"page={page_num};omission_{level}"
        if bbox is not None:
            loc += f";bbox={bbox.x0},{bbox.y0},{bbox.x1},{bbox.y1}"
        return Residual(
            family=ResidualFamily.PDF_OMISSION_SUSPECT,
            ownership=RegionOwnership.RESIDUAL,
            anchor=SourceAnchor(
                artifact_digest=artifact_digest,
                locator=loc,
                page_num=page_num,
                bbox=bbox,
            ),
            snippet=_snippet_of(ink_regions, idxs),
            detail=(
                f"an entire {level}'s worth of source ink is claimed by no emitted "
                f"unit (silent-drop suspect) [level={level}]"
            ),
        )

    if not (claimed & set(content)):
        # Whole page dropped — the coarsest level; do not also emit per-block noise.
        return (_residual(content, "page"),)
    residuals: list[Residual] = []
    for blk in bottom_up:
        members = [i for i in blk if not ink_regions[i].is_furniture]
        if members and all(i not in claimed for i in members):
            residuals.append(_residual(members, "block"))
    return tuple(residuals)


def _content_bag(text: str, fold_profile: FoldProfile) -> "Counter[str]":
    """Order-independent conservation key: the token multiset of a text, folded.

    Whitespace-tokenized and each token reduced to its inert-encoding canonical form
    (the SAME quotient :func:`text_equivalence` uses — hyphenation / punctuation /
    separator whitespace), so a genuine DROPPED word registers but a reflow / reading-
    order shuffle / whitespace jitter does NOT. Conservation (was the CONTENT preserved)
    is the parent↔child question; the ORDERING question is the unitizer's, kept separate
    so a two-column reflow is not miscounted as an omission.
    """
    from collections import Counter

    from lawvm.core.op_equivalence import text_equivalence

    bag: "Counter[str]" = Counter()
    for tok in text.split():
        # Canonicalize the lone token via the shared kernel (compare against itself is a
        # no-op that returns the folded left form); cheap + reuses the audited folds.
        canon = text_equivalence(tok, tok, fold_profile).left_canon or tok
        if canon:
            bag[canon] += 1
    return bag


def _leaf_texts(nodes: Iterable[SourceDocumentNode]) -> list[str]:
    """Emitted LEAF texts (a parent's content is carried by its children — count once)."""
    out: list[str] = []
    for n in nodes:
        if n.children:
            out.extend(_leaf_texts(n.children))
        elif n.text.strip():
            out.append(n.text)
    return out


def parent_child_reconciliation_residuals(
    simulacrum: PageSimulacrum,
    ink_regions: Sequence[InkRegion],
    *,
    artifact_digest: str,
    page_num: int,
    min_coverage: float = _MIN_COVERAGE,
    fold_profile: FoldProfile = DEFAULT_FOLD_PROFILE,
) -> tuple[Residual, ...]:
    """Type a parent↔child text-CONSERVATION mismatch (a real drop, not a reflow).

    Two SOUND reconciliations that need no geometric guess of which line each unit
    emitted (that re-derivation is unsound when adjacent unit bboxes overlap):

      * **page ↔ its source lines** — the token multiset the page EMITS (all leaf node
        texts) must contain every token the source CONTENT lines carry. A source token
        present in NO emitted unit is dropped content (a hole). Order-independent (a
        two-column reflow is not a false omission) and asymmetric (only SOURCE-only
        tokens flag, so a legitimately-added furniture/running-head token on the emitted
        side is not miscounted).
      * **tree parent ↔ concatenated children** — where a producer nests units, a parent
        whose token multiset is not conserved by its children's is typed (a drop /
        over-claim in the producer's OWN hierarchy; born-digital is flat → this is inert).

    Reuses the audited inert-fold kernel via :func:`_content_bag`; a false flag is a
    review row, a miss is a silent hole (err toward flagging).
    """
    from collections import Counter

    residuals: list[Residual] = []

    # (1) page ↔ source-line conservation (the doc→page→line spine).
    emitted_bag: "Counter[str]" = Counter()
    for txt in _leaf_texts(simulacrum.nodes):
        emitted_bag += _content_bag(txt, fold_profile)
    source_bag: "Counter[str]" = Counter()
    for i in _content_indexes(ink_regions):
        source_bag += _content_bag(ink_regions[i].text, fold_profile)
    source_only = source_bag - emitted_bag
    if source_only:
        missing = " ".join(sorted(source_only.elements()))
        residuals.append(
            Residual(
                family=ResidualFamily.PDF_OMISSION_SUSPECT,
                ownership=RegionOwnership.RESIDUAL,
                anchor=SourceAnchor(
                    artifact_digest=artifact_digest,
                    locator=f"page={page_num};reconcile_page",
                    page_num=page_num,
                ),
                snippet=missing[:2000],
                detail=(
                    "source content tokens are carried by NO emitted unit — the page "
                    "read does not conserve its source lines (dropped span) "
                    "[level=parent_child]"
                ),
            )
        )

    # (2) tree parent ↔ children conservation (producer's own nesting; inert if flat).
    for node in _walk_nodes(simulacrum.nodes):
        if not node.children or not node.text.strip():
            continue
        parent_bag = _content_bag(node.text, fold_profile)
        child_bag: "Counter[str]" = Counter()
        for txt in _leaf_texts(node.children):
            child_bag += _content_bag(txt, fold_profile)
        if parent_bag == child_bag:
            continue
        residuals.append(
            Residual(
                family=ResidualFamily.PDF_OMISSION_SUSPECT,
                ownership=RegionOwnership.RESIDUAL,
                anchor=node.anchor,
                snippet=node.text[:2000],
                detail=(
                    "a parent unit's text is not conserved by its children "
                    "(dropped intra-unit span or over-claim) [level=parent_child]"
                ),
            )
        )
    return tuple(residuals)


# --------------------------------------------------------------------------- #
# Whole-document convenience.                                                   #
# --------------------------------------------------------------------------- #


def run_census(
    page_elements: Sequence[PageElements],
    simulacra: Sequence[PageSimulacrum | None],
    *,
    artifact_digest: str,
    recurrence: Mapping[str, int] | None = None,
    min_coverage: float = _MIN_COVERAGE,
    max_gap_span: int = _MAX_GAP_SPAN,
    fold_profile: FoldProfile = DEFAULT_FOLD_PROFILE,
) -> CensusLedger:
    """Run the full coverage census over a document's pages + produced simulacra.

    ``simulacra[i]`` is the emitted page tree for ``page_elements[i]`` (``None`` when
    that page was not born-digital / not produced — its ink is then fully unclaimed
    and every content region is flagged, the honest degrade). Pure + deterministic.
    """
    from lawvm.ingest.page_level import band_recurrence_map

    rec = recurrence if recurrence is not None else band_recurrence_map(page_elements)
    pages: list[PageCensus] = []
    produced: list[PageSimulacrum] = []
    hierarchy: list[Residual] = []
    reconciliation: list[Residual] = []
    unitizer: list[Residual] = []
    for i, pe in enumerate(page_elements):
        sim = simulacra[i] if i < len(simulacra) else None
        claims = claimed_boxes(sim) if sim is not None else ()
        if sim is not None:
            produced.append(sim)
        ink = ink_regions_from_page_elements(
            pe, recurrence=rec, page_count=len(page_elements)
        )
        pages.append(
            page_census(
                ink,
                claims,
                artifact_digest=artifact_digest,
                page_num=pe.page_num,
                min_coverage=min_coverage,
            )
        )
        # Hierarchical conservation over the SAME page: coarse-level drops, a second
        # independent (bottom-up) unitization vs the top-down claim partition, and a
        # parent↔child text reconciliation. All ADDITIVE typed rows; no mutation.
        bottom_up = bottom_up_units(ink, page_width=pe.page_width)
        top_down = top_down_units(ink, claims, min_coverage=min_coverage)
        hierarchy.extend(
            hierarchy_omission_residuals(
                ink,
                claims,
                bottom_up,
                artifact_digest=artifact_digest,
                page_num=pe.page_num,
                min_coverage=min_coverage,
            )
        )
        # The two-unitizer escalation is SCOPED to single-column pages, where the
        # deterministic bottom-up unitizer is trustworthy; on a multi-column page the
        # column-major reading order and the vertical connected components differ for
        # reasons that are not a segmentation defect (see ``_is_multicolumn_page``).
        if not _is_multicolumn_page(ink, pe.page_width):
            unitizer.extend(
                unitizer_disagreement_residuals(
                    top_down,
                    bottom_up,
                    ink,
                    artifact_digest=artifact_digest,
                    page_num=pe.page_num,
                )
            )
        if sim is not None:
            reconciliation.extend(
                parent_child_reconciliation_residuals(
                    sim,
                    ink,
                    artifact_digest=artifact_digest,
                    page_num=pe.page_num,
                    min_coverage=min_coverage,
                    fold_profile=fold_profile,
                )
            )
    seq: list[Residual] = []
    seq.extend(
        sequence_gap_residuals(
            section_ordinals(produced),
            artifact_digest=artifact_digest,
            kind="section",
            max_gap_span=max_gap_span,
        )
    )
    seq.extend(
        sequence_gap_residuals(
            page_ordinals(page_elements),
            artifact_digest=artifact_digest,
            kind="page",
            max_gap_span=max_gap_span,
        )
    )
    return CensusLedger(
        pages=tuple(pages),
        sequence_residuals=tuple(seq),
        hierarchy_residuals=tuple(hierarchy),
        reconciliation_residuals=tuple(reconciliation),
        unitizer_residuals=tuple(unitizer),
    )


__all__ = [
    "CensusLedger",
    "InkRegion",
    "PageCensus",
    "bottom_up_units",
    "claimed_boxes",
    "hierarchy_omission_residuals",
    "ink_regions_from_page_elements",
    "page_census",
    "page_ordinals",
    "parent_child_reconciliation_residuals",
    "run_census",
    "section_ordinals",
    "sequence_gap_residuals",
    "top_down_units",
    "unitizer_disagreement_residuals",
]
