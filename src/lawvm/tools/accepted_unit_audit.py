"""``accepted_unit_audit`` — the hidden accepted-unit audit harness (roadmap T2.1).

WHY THIS EXISTS
---------------
The mission's HEADLINE honesty invariant is to *carry the corpus error bar*: an accepted
population (units we certified ``ReferenceExact``) is reported with an EXPLICIT upper bound on
its false-accept rate — a hidden audit of a stratified sample of the accepted units, NOT a
"nearly 100 %". This module is the jurisdiction-agnostic MECHANISM: it stratifies the accepted
population, draws a deterministic sample, emits a BLIND adjudication queue (leak-free by
construction), and — only once a human adjudicates that queue — computes a per-stratum
Clopper–Pearson / rule-of-three upper bound.

CRITICAL DISCIPLINE (do not violate)
------------------------------------
* The bound is **REPORT-ONLY**. It characterises the accepted population honestly; it is NEVER
  consumed as a per-unit probability, an acceptance gate, a promotion threshold, or a reliance
  branch. Reliance elsewhere consumes a typed audit FACT ``{n, k, adjudicator, stratum}`` — never
  "α ≤ x". Nothing in this module returns a decision.
* **Fabricate no number.** A stratum with zero valid adjudications reports ``cp_upper = None``
  (``bound_unavailable``) — NEVER 0, "benign", or "nearly 100 %". Zero *adjudicated* failures over
  ``n`` gives the exact rule-of-three bound (``1 - alpha**(1/n)`` ≈ ``3/n`` at 95 %). A foreign /
  duplicate label never counts; a missing / unadjudicated / non-terminal (``AUDIT_UNRESOLVED``)
  outcome BLOCKS the ordinary bound (never silently dropped into a smaller ``n``) AND is a FAILURE:
  it enters BOTH ``n`` and ``k`` of the conservative worst-case bound, so an unresolved outcome can
  only ever WIDEN the reported risk, never understate it by vanishing from the denominator.
* The **blind queue is leak-free**: a :class:`BlindAuditRow` carries ONLY ``audit_id``,
  ``source_locator`` and ``candidate_op`` — never the reference op, the equivalence verdict, or
  the acceptance path / strength. The acceptance stratum lives on the (kept-private)
  :class:`AcceptedAuditUnit` for sampling and bounds, and is STRIPPED from the blind row.

The exact one-sided Clopper–Pearson upper bound is REUSED from
:func:`lawvm.tools.fi_appendix_vision_eval.clopper_pearson_upper` (the stdlib Beta-quantile
solver already in the tree) — not reinvented.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from enum import StrEnum
from typing import Dict, List, Mapping, Sequence, Tuple

from lawvm.tools.fi_appendix_vision_eval import clopper_pearson_upper

__all__ = [
    "Modality",
    "FontClass",
    "ScriptClass",
    "QualityBand",
    "AcceptanceClass",
    "Verdict",
    "BOUND_UNAVAILABLE_SAMPLE_INCOMPLETE",
    "BOUND_UNAVAILABLE_EMPTY_SAMPLE",
    "AuditStratum",
    "AcceptedAuditUnit",
    "BlindAuditRow",
    "Adjudication",
    "StratumBound",
    "stratified_sample",
    "build_blind_queue",
    "compute_stratum_bounds",
    "aggregate_bound",
]


# --------------------------------------------------------------------------- #
# Closed, typed stratum vocabulary.                                            #
# --------------------------------------------------------------------------- #


class Modality(StrEnum):
    """The source MODALITY the accepted unit was read from (closed)."""

    BORN_DIGITAL = "born_digital"
    SCANNED = "scanned"
    SANDWICH = "sandwich"  # scan + hidden-OCR text layer


class FontClass(StrEnum):
    """The FONT class of the source text layer (closed)."""

    LATIN = "latin"
    NONLATIN = "nonlatin"
    CORRUPT = "corrupt"  # broken CMap / control-code glyphs


class ScriptClass(StrEnum):
    """The SCRIPT class of the source content (closed)."""

    LATIN = "latin"
    CYRILLIC = "cyrillic"
    OTHER = "other"


class QualityBand(StrEnum):
    """The reading QUALITY band of the source (closed)."""

    CLEAN = "clean"
    DEGRADED = "degraded"


class AcceptanceClass(StrEnum):
    """The ACCEPTANCE strength under which the unit was certified (closed).

    The STRONGER stratum wins on dedup: a unit that reached an independent two-paths
    ``ReferenceExact`` is ``INDEPENDENT`` (never also counted as ``SHARED_ONLY``).
    This label drives sampling + bounds; it is NEVER placed in the blind queue.
    """

    INDEPENDENT = "independent"
    SHARED_ONLY = "shared_only"


class Verdict(StrEnum):
    """A blind adjudicator's TERMINAL disposition of one queued unit (closed) — review B2.

    Every SELECTED sample unit must reach a terminal disposition; a reviewer may NOT silently
    skip a hard unit (the selective-omission hole B2 closes). The dispositions and their
    predeclared meaning for an ACCEPTED-unit audit:

      * ``VERIFIED_CORRECT``     — TERMINAL, PASS: the blind reviewer confirmed the accepted
                                   reading against the source.
      * ``FALSE_ACCEPT``         — TERMINAL, FAILURE (``k``): the accepted reading is wrong.
      * ``SOURCE_INDETERMINATE`` — TERMINAL, FAILURE (predeclared): the source cannot settle the
                                   reading (illegible / ambiguous). For an ACCEPTED-unit audit
                                   this is an audit FAILURE, NOT a silent exclusion — an accepted
                                   unit we cannot re-verify counts against us.
      * ``REVIEWER_CONFLICT``    — NON-TERMINAL: two reviewers disagree and the conflict is
                                   UNRESOLVED (failure-until-resolved). Blocks the ordinary bound
                                   until re-adjudicated to a terminal verdict.
      * ``PROTOCOL_INVALID``     — NON-TERMINAL: the adjudication violated the protocol (e.g. the
                                   reviewer saw the reference). Invalidates that unit's datum.
      * ``MISSING_SOURCE``       — NON-TERMINAL: the source artifact is missing — the campaign
                                   cannot be completed for this unit (campaign-invalid).

    A SELECTED unit with NO adjudication at all is also ``missing`` (counted, never dropped).
    Only ``VERIFIED_CORRECT`` / ``FALSE_ACCEPT`` / ``SOURCE_INDETERMINATE`` are TERMINAL.
    """

    VERIFIED_CORRECT = "verified_correct"
    FALSE_ACCEPT = "false_accept"
    SOURCE_INDETERMINATE = "source_indeterminate"
    REVIEWER_CONFLICT = "reviewer_conflict"
    PROTOCOL_INVALID = "protocol_invalid"
    MISSING_SOURCE = "missing_source"


#: The TERMINAL dispositions (a selected unit is terminally adjudicated iff its verdict is one of
#: these). ``SOURCE_INDETERMINATE`` is terminal-but-a-FAILURE for an accepted-unit audit.
_TERMINAL_VERDICTS: frozenset[Verdict] = frozenset(
    {Verdict.VERIFIED_CORRECT, Verdict.FALSE_ACCEPT, Verdict.SOURCE_INDETERMINATE}
)

#: The ordinary-bound FAILURE dispositions among the terminal ones (enter ``k`` when the sample is
#: fully terminal): a false accept AND a predeclared source-indeterminate audit failure.
_TERMINAL_FAILURE_VERDICTS: frozenset[Verdict] = frozenset(
    {Verdict.FALSE_ACCEPT, Verdict.SOURCE_INDETERMINATE}
)

#: The reason string a report-only bound carries when it is unavailable because the SELECTED
#: sample is not yet fully terminally adjudicated (review B2 — the selective-omission guard).
BOUND_UNAVAILABLE_SAMPLE_INCOMPLETE = "sample_adjudication_incomplete"

#: The reason a bound is unavailable because NOTHING was sampled in the cell (no datum at all).
BOUND_UNAVAILABLE_EMPTY_SAMPLE = "empty_sample"


@dataclass(frozen=True, slots=True)
class AuditStratum:
    """A closed, typed CONTENT stratum (modality × font × script × quality).

    Jurisdiction-agnostic: a scanned-Cyrillic-degraded unit and a born-digital-latin-clean unit
    have DIFFERENT false-accept regimes and must be bounded separately. The acceptance strength
    is a SEPARATE dimension (:class:`AcceptanceClass`), carried on the unit, not here.
    """

    modality: Modality
    font_class: FontClass
    script_class: ScriptClass
    quality_band: QualityBand

    def key(self) -> str:
        return (
            f"{self.modality.value}/{self.font_class.value}/"
            f"{self.script_class.value}/{self.quality_band.value}"
        )


#: The composite SAMPLING / BOUNDS cell — a content stratum crossed with the acceptance
#: strength. Per-cell bounds are computed and aggregated population-weighted over these.
StratumCell = Tuple[str, str]


@dataclass(frozen=True, slots=True)
class AcceptedAuditUnit:
    """One accepted unit eligible for the hidden audit (kept PRIVATE — never queued as-is).

    ``claim_id`` is a stable CONTENT-ADDRESSED id of the accepted claim; ``candidate_op`` is the
    SOURCE reading a blind auditor confronts against ``source_locator`` (never the reference).
    ``stratum`` + ``acceptance`` drive stratification and bounds and are STRIPPED before the row
    reaches the blind queue.
    """

    claim_id: str
    he_id: str
    source_locator: str
    candidate_op: str
    stratum: AuditStratum
    acceptance: AcceptanceClass

    def cell(self) -> StratumCell:
        """The (content-stratum, acceptance) sampling/bounds cell."""
        return (self.stratum.key(), self.acceptance.value)


@dataclass(frozen=True, slots=True)
class BlindAuditRow:
    """A LEAK-FREE queue row: everything a blind auditor needs and NOTHING that would anchor.

    Carries ONLY ``audit_id`` (a content id that does not reveal the source unit), the
    ``source_locator`` to inspect, and the ``candidate_op`` to confirm. It deliberately carries
    NO reference op, NO equivalence verdict, and NO acceptance path / strength — the blind
    annotator must decide correctness from the source alone.
    """

    audit_id: str
    source_locator: str
    candidate_op: str

    def to_json(self) -> Dict[str, str]:
        # EXACTLY these three keys — the leak-free contract (see test_accepted_unit_audit).
        return {
            "audit_id": self.audit_id,
            "source_locator": self.source_locator,
            "candidate_op": self.candidate_op,
        }


@dataclass(frozen=True, slots=True)
class Adjudication:
    """A blind adjudicator's typed verdict for one queued ``audit_id``."""

    audit_id: str
    verdict: Verdict


@dataclass(frozen=True, slots=True)
class StratumBound:
    """The REPORT-ONLY false-accept bounds for one stratum cell (review B2).

    The ORDINARY bound (``cp_upper``) is available ONLY when the WHOLE SELECTED sample is
    terminally adjudicated with no missing / protocol-invalid unit — the selective-omission
    guard: a reviewer who quietly skipped the hard units may not report a bound over only the
    easy ones. When unavailable, ``cp_upper is None`` and ``bound_unavailable_reason`` names why
    (``sample_adjudication_incomplete`` / ``empty_sample``) — NEVER 0 / benign / "nearly 100 %".

    A CONSERVATIVE worst-case bound (``conservative_upper``) is ALSO exposed whenever anything was
    sampled: it treats every non-``VERIFIED_CORRECT`` selected unit as a failure
    (``n_eff = selected_sample_n``, ``k_eff = selected_sample_n - verified_correct_n``), so a
    partially-adjudicated campaign still has a defensible upper bound that can only IMPROVE as
    units terminate. It is NEVER the favourable ``k/terminal`` ratio dressed up as a population
    bound.

    Per-cell counts are tracked separately (never collapsed): ``population_n`` (accepted units in
    the cell), ``selected_sample_n`` (units written to the blind queue), ``terminal_n``, and the
    per-disposition tallies.
    """

    population_n: int
    selected_sample_n: int
    terminal_n: int
    verified_correct_n: int
    false_accept_n: int
    source_indeterminate_n: int
    reviewer_conflict_n: int
    missing_n: int
    protocol_invalid_n: int
    #: The ordinary report-only Clopper–Pearson upper bound over the FULLY-TERMINAL sample, or
    #: ``None`` (with a reason) when the sample is not fully terminal. Report-only, never hashed.
    cp_upper: float | None
    bound_unavailable_reason: str | None
    #: The conservative worst-case upper bound (nonterminal ≡ failure); ``None`` iff nothing sampled.
    conservative_upper: float | None

    @property
    def available(self) -> bool:
        return self.cp_upper is not None

    #: ``k`` under the ordinary bound (false accepts + predeclared source-indeterminate failures).
    @property
    def false_accepts(self) -> int:
        return self.false_accept_n + self.source_indeterminate_n

    def to_json(self) -> Dict[str, object]:
        return {
            "population_n": self.population_n,
            "selected_sample_n": self.selected_sample_n,
            "terminal_n": self.terminal_n,
            "verified_correct_n": self.verified_correct_n,
            "false_accept_n": self.false_accept_n,
            "source_indeterminate_n": self.source_indeterminate_n,
            "reviewer_conflict_n": self.reviewer_conflict_n,
            "missing_n": self.missing_n,
            "protocol_invalid_n": self.protocol_invalid_n,
            # Report-only floats, never hashed; explicit sentinel + reason when the ordinary bound
            # is unavailable. The favourable bound is NEVER reported as a population bound while
            # the sample is non-terminal.
            "cp_upper": self.cp_upper,
            "bound_status": "available" if self.available else "bound_unavailable",
            "bound_unavailable_reason": self.bound_unavailable_reason,
            "conservative_missing_as_failure_upper_bound": self.conservative_upper,
        }


# --------------------------------------------------------------------------- #
# Deterministic stratified sampling.                                          #
# --------------------------------------------------------------------------- #


def _selection_rank(seed: int, claim_id: str) -> str:
    """A stable, row-order-INDEPENDENT sort rank for a unit under ``seed``.

    A pure function of ``(seed, claim_id)`` — so the sample is identical under ANY permutation of
    the input units and stable across runs; a different seed re-draws.
    """
    return hashlib.blake2b(
        f"{seed}\x00{claim_id}".encode("utf-8"), digest_size=16
    ).hexdigest()


def stratified_sample(
    units: Sequence[AcceptedAuditUnit],
    per_stratum_sizes: Mapping[StratumCell, int],
    *,
    seed: int,
) -> Tuple[AcceptedAuditUnit, ...]:
    """Draw a deterministic per-cell sample of the accepted units.

    Groups ``units`` by :meth:`AcceptedAuditUnit.cell`, and from each cell selects the
    ``per_stratum_sizes[cell]`` units of lowest ``(seed, claim_id)`` hash rank (row-order
    independent; a size ≥ the cell population takes the whole cell). Cells absent from
    ``per_stratum_sizes`` contribute nothing. The result is returned sorted by
    ``(cell, claim_id)`` so the queue bytes are stable regardless of input order.
    """
    by_cell: Dict[StratumCell, List[AcceptedAuditUnit]] = {}
    for u in units:
        by_cell.setdefault(u.cell(), []).append(u)
    chosen: List[AcceptedAuditUnit] = []
    for cell, members in by_cell.items():
        k = per_stratum_sizes.get(cell, 0)
        if k <= 0:
            continue
        ranked = sorted(members, key=lambda u: _selection_rank(seed, u.claim_id))
        chosen.extend(ranked[:k])
    chosen.sort(key=lambda u: (u.cell(), u.claim_id))
    return tuple(chosen)


def build_blind_queue(sample: Sequence[AcceptedAuditUnit]) -> Tuple[BlindAuditRow, ...]:
    """Project a sample into the LEAK-FREE blind queue (audit_id == claim_id).

    The row keeps ONLY the source locator + candidate op; the acceptance strength and the
    content stratum are DROPPED (a blind annotator must not see the acceptance path). Sorted by
    ``audit_id`` so the queue bytes are input-order independent.
    """
    rows = [
        BlindAuditRow(
            audit_id=u.claim_id,
            source_locator=u.source_locator,
            candidate_op=u.candidate_op,
        )
        for u in sample
    ]
    rows.sort(key=lambda r: r.audit_id)
    return tuple(rows)


# --------------------------------------------------------------------------- #
# Report-only bounds (Clopper–Pearson reused).                                #
# --------------------------------------------------------------------------- #


def compute_stratum_bounds(
    population: Sequence[AcceptedAuditUnit],
    sample: Sequence[AcceptedAuditUnit],
    adjudications: Sequence[Adjudication],
    *,
    confidence_level: float,
) -> Dict[StratumCell, StratumBound]:
    """Per-cell report-only false-accept bounds from a blind adjudication set (review B2).

    ``population`` supplies the per-cell ``population_n`` (coverage reporting ONLY). ``sample`` is
    the set of units actually written to the blind queue — the ``selected_sample_n`` and the ONLY
    units whose adjudication may count. An adjudication whose ``audit_id`` is NOT in the sampled
    set is FOREIGN and discarded (validating against the full population would let an UNSAMPLED
    unit inflate the denominator and fabricate a smaller bound). A DUPLICATE audit_id is ambiguous
    and does NOT terminally adjudicate its unit — the unit falls to ``missing`` (never silently
    dropped into a smaller bound).

    THE ORDINARY BOUND IS AVAILABLE ONLY WHEN THE WHOLE SELECTED SAMPLE IS TERMINAL — B2's
    selective-omission guard: ``terminal_n == selected_sample_n AND missing_n == 0 AND
    protocol_invalid_n == 0``. Terminal = ``VERIFIED_CORRECT`` | ``FALSE_ACCEPT`` |
    ``SOURCE_INDETERMINATE``; a ``REVIEWER_CONFLICT`` / ``PROTOCOL_INVALID`` / ``MISSING_SOURCE``
    verdict, or a sampled unit with no adjudication at all, is NON-terminal and blocks the bound
    (``bound_unavailable_reason = sample_adjudication_incomplete``). When available, ``n`` is the
    full ``selected_sample_n`` and ``k`` the predeclared failures (``false_accept_n +
    source_indeterminate_n``); with ``k == 0`` the exact bound reduces to ``1 - alpha**(1/n)``
    (≈ ``3/n`` at 95 %).

    A CONSERVATIVE worst-case bound (``conservative_upper``) is also computed whenever the cell was
    sampled: ``k_eff = selected_sample_n - verified_correct_n`` over ``n_eff = selected_sample_n``
    (every non-verified-correct unit — false accept, indeterminate, conflict, missing, protocol —
    treated as a failure). It only ever OVER-states the risk, so it is safe to publish before the
    campaign terminates. ``confidence_level`` is the level (e.g. 0.95); bounds are solved at
    ``alpha = 1 - confidence_level`` by the reused Clopper–Pearson solver. α stays report-only.
    """
    # lawvm-confidence-control: report-only validation; no legal-state control.
    if not 0.0 < confidence_level < 1.0:
        raise ValueError("confidence_level must be a level in (0, 1), e.g. 0.95")
    alpha = 1.0 - confidence_level

    population_n: Dict[StratumCell, int] = {}
    for u in population:
        population_n[u.cell()] = population_n.get(u.cell(), 0) + 1

    # Only SAMPLED units may count — the audit_id→cell map is built from the SAMPLE, so a
    # population-but-not-sampled id is FOREIGN (excluded), never a denominator inflation.
    cell_of: Dict[str, StratumCell] = {}
    for u in sample:
        cell_of.setdefault(u.claim_id, u.cell())  # first-wins; claim_id is content-addressed
    selected_by_cell: Dict[StratumCell, int] = {cell: 0 for cell in population_n}
    for cell in cell_of.values():
        selected_by_cell[cell] = selected_by_cell.get(cell, 0) + 1

    # A DUPLICATE audit_id is ambiguous → it does NOT terminally adjudicate its unit (the unit
    # stays "missing"); a single valid adjudication per sampled id is the terminal datum.
    seen: Dict[str, int] = {}
    for a in adjudications:
        seen[a.audit_id] = seen.get(a.audit_id, 0) + 1
    duplicates = {aid for aid, c in seen.items() if c > 1}

    # Per-cell per-disposition tallies over the SAMPLED, non-duplicate adjudications.
    tally: Dict[StratumCell, Dict[Verdict, int]] = {
        cell: {v: 0 for v in Verdict} for cell in population_n
    }
    adjudicated_ids: Dict[StratumCell, set] = {cell: set() for cell in population_n}
    for a in adjudications:
        if a.audit_id in duplicates:
            continue  # ambiguous → not a terminal datum; the unit falls to "missing"
        cell = cell_of.get(a.audit_id)
        if cell is None:
            continue  # foreign / unsampled id never counts
        tally[cell][a.verdict] = tally[cell].get(a.verdict, 0) + 1
        adjudicated_ids[cell].add(a.audit_id)

    bounds: Dict[StratumCell, StratumBound] = {}
    for cell, pop_n in population_n.items():
        sel = selected_by_cell.get(cell, 0)
        t = tally[cell]
        verified = t[Verdict.VERIFIED_CORRECT]
        false_accept = t[Verdict.FALSE_ACCEPT]
        indeterminate = t[Verdict.SOURCE_INDETERMINATE]
        reviewer_conflict = t[Verdict.REVIEWER_CONFLICT]
        protocol_invalid = t[Verdict.PROTOCOL_INVALID]
        # "missing" = sampled units with NO valid (non-duplicate) adjudication + explicit
        # missing-source verdicts. Every selected unit is accounted; none is silently skipped.
        missing_source_verdict = t[Verdict.MISSING_SOURCE]
        unadjudicated = sel - len(adjudicated_ids[cell])
        missing = unadjudicated + missing_source_verdict
        terminal = verified + false_accept + indeterminate

        # Ordinary bound: available ONLY when the WHOLE sample is terminal (B2 predicate).
        if sel == 0:
            cp: float | None = None
            reason: str | None = BOUND_UNAVAILABLE_EMPTY_SAMPLE
        elif terminal == sel and missing == 0 and protocol_invalid == 0:
            k = false_accept + indeterminate
            cp = clopper_pearson_upper(k, sel, alpha)
            reason = None
        else:
            cp = None
            reason = BOUND_UNAVAILABLE_SAMPLE_INCOMPLETE

        # Conservative worst-case bound: every non-verified-correct selected unit is a failure.
        conservative = (
            clopper_pearson_upper(sel - verified, sel, alpha) if sel > 0 else None
        )

        bounds[cell] = StratumBound(
            population_n=pop_n,
            selected_sample_n=sel,
            terminal_n=terminal,
            verified_correct_n=verified,
            false_accept_n=false_accept,
            source_indeterminate_n=indeterminate,
            reviewer_conflict_n=reviewer_conflict,
            missing_n=missing,
            protocol_invalid_n=protocol_invalid,
            cp_upper=cp,
            bound_unavailable_reason=reason,
            conservative_upper=conservative,
        )
    return bounds


def aggregate_bound(bounds: Mapping[StratumCell, StratumBound]) -> StratumBound | None:
    """Conservatively combine per-cell bounds into ONE population-weighted upper bound.

    Population-WEIGHTED (never naive-pooled: pooling all ``k``/``n`` across strata would hide a
    correlated-failure stratum behind the clean bulk). Returns ``None`` when ANY cell with a
    non-empty population is itself unbounded (``cp_upper is None``) — the whole cannot be bounded
    while a stratum's SAMPLE is not fully terminally adjudicated (B2). The returned ``StratumBound``
    aggregates the per-disposition totals; its ``cp_upper`` is the population-share-weighted mean of
    the per-cell ordinary bounds, and ``conservative_upper`` the weighted mean of the per-cell
    conservative bounds (``None`` if any populated cell had no sample to bound conservatively).
    """
    total_pop = sum(b.population_n for b in bounds.values())
    if total_pop <= 0:
        return None
    weighted = 0.0
    weighted_cons = 0.0
    cons_available = True
    agg = {
        "selected_sample_n": 0, "terminal_n": 0, "verified_correct_n": 0,
        "false_accept_n": 0, "source_indeterminate_n": 0, "reviewer_conflict_n": 0,
        "missing_n": 0, "protocol_invalid_n": 0,
    }
    for b in bounds.values():
        if b.population_n <= 0:
            continue
        if b.cp_upper is None:
            return None  # an unbounded stratum → the aggregate ordinary bound is unavailable
        weighted += (b.population_n / total_pop) * b.cp_upper
        if b.conservative_upper is None:
            cons_available = False
        else:
            weighted_cons += (b.population_n / total_pop) * b.conservative_upper
        agg["selected_sample_n"] += b.selected_sample_n
        agg["terminal_n"] += b.terminal_n
        agg["verified_correct_n"] += b.verified_correct_n
        agg["false_accept_n"] += b.false_accept_n
        agg["source_indeterminate_n"] += b.source_indeterminate_n
        agg["reviewer_conflict_n"] += b.reviewer_conflict_n
        agg["missing_n"] += b.missing_n
        agg["protocol_invalid_n"] += b.protocol_invalid_n
    return StratumBound(
        population_n=total_pop,
        cp_upper=weighted,
        bound_unavailable_reason=None,
        conservative_upper=weighted_cons if cons_available else None,
        **agg,
    )
