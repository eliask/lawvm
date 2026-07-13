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
  ``n`` gives the exact rule-of-three bound (``1 - alpha**(1/n)`` ≈ ``3/n`` at 95 %); a
  ``UNADJUDICABLE`` / missing / duplicate / foreign label NEVER enters ``n``.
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
    """A blind adjudicator's verdict on one queued unit (closed).

    ``UNADJUDICABLE`` (the source is illegible / the row is malformed) is NOT a pass and NOT a
    fail — it NEVER enters the denominator ``n`` of the bound.
    """

    CORRECT = "correct"
    FALSE_ACCEPT = "false_accept"
    UNADJUDICABLE = "unadjudicable"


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
    """The REPORT-ONLY false-accept upper bound for one stratum cell.

    ``population_n`` = accepted units in the cell; ``adjudicated_n`` = valid adjudications
    (``CORRECT`` + ``FALSE_ACCEPT``, i.e. the denominator ``n``); ``false_accepts`` = ``k``;
    ``cp_upper`` = the exact one-sided Clopper–Pearson upper bound at the requested confidence_level, or
    ``None`` when ``adjudicated_n == 0`` (``bound_unavailable`` — NEVER 0 / benign / "nearly 100 %").
    """

    population_n: int
    adjudicated_n: int
    false_accepts: int
    cp_upper: float | None

    @property
    def available(self) -> bool:
        return self.cp_upper is not None

    def to_json(self) -> Dict[str, object]:
        return {
            "population_n": self.population_n,
            "adjudicated_n": self.adjudicated_n,
            "false_accepts": self.false_accepts,
            # Report-only float, never hashed; explicit "bound_unavailable" sentinel when absent.
            "cp_upper": self.cp_upper,
            "bound_status": "available" if self.available else "bound_unavailable",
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
    """Per-cell report-only false-accept upper bounds from a blind adjudication set.

    ``population`` supplies the per-cell ``population_n`` (coverage reporting ONLY). ``sample`` is
    the set of units actually written to the blind queue — the ONLY units whose adjudication may
    enter the count. An adjudication whose ``audit_id`` is NOT in the sampled set is FOREIGN and
    discarded (never enters ``n``), even when it is a known population unit that simply was not
    sampled: validating against the full population instead of the sample would let an UNSAMPLED
    unit inflate the denominator and fabricate a smaller bound. A DUPLICATE id is discarded too,
    and a ``UNADJUDICABLE`` verdict; ``CORRECT`` and ``FALSE_ACCEPT`` form the denominator ``n``
    (sampled + adjudicated only) and ``FALSE_ACCEPT`` the events ``k``. With ``n == 0`` the cell's
    ``cp_upper`` is ``None`` (``bound_unavailable``); with ``k == 0`` the exact bound reduces to
    ``1 - alpha**(1/n)`` (≈ ``3/n`` at 95 %). ``confidence_level`` is the confidence_level LEVEL (e.g. 0.95);
    the bound is solved at ``alpha = 1 - confidence_level`` by the reused Clopper–Pearson solver.
    """
    if not 0.0 < confidence_level < 1.0:
        raise ValueError("confidence_level must be a level in (0, 1), e.g. 0.95")
    alpha = 1.0 - confidence_level

    population_n: Dict[StratumCell, int] = {}
    for u in population:
        population_n[u.cell()] = population_n.get(u.cell(), 0) + 1

    # Only SAMPLED units may enter n — the audit_id→cell map is built from the SAMPLE, so a
    # population-but-not-sampled id is FOREIGN (excluded), never a denominator inflation.
    cell_of: Dict[str, StratumCell] = {}
    for u in sample:
        # First-wins; a content-addressed claim_id should be unique across the sample.
        cell_of.setdefault(u.claim_id, u.cell())

    # Drop DUPLICATE audit_ids entirely (ambiguous → never enter n).
    seen: Dict[str, int] = {}
    for a in adjudications:
        seen[a.audit_id] = seen.get(a.audit_id, 0) + 1
    duplicates = {aid for aid, c in seen.items() if c > 1}

    n_by_cell: Dict[StratumCell, int] = {cell: 0 for cell in population_n}
    k_by_cell: Dict[StratumCell, int] = {cell: 0 for cell in population_n}
    for a in adjudications:
        if a.audit_id in duplicates:
            continue  # duplicate label never enters n
        cell = cell_of.get(a.audit_id)
        if cell is None:
            continue  # foreign / unsampled id never enters n
        if a.verdict is Verdict.UNADJUDICABLE:
            continue  # unadjudicable never enters n
        n_by_cell[cell] = n_by_cell.get(cell, 0) + 1
        if a.verdict is Verdict.FALSE_ACCEPT:
            k_by_cell[cell] = k_by_cell.get(cell, 0) + 1

    bounds: Dict[StratumCell, StratumBound] = {}
    for cell, pop_n in population_n.items():
        n = n_by_cell[cell]
        k = k_by_cell[cell]
        # NEVER fabricate a bound for an unadjudicated cell — report it unavailable.
        cp = clopper_pearson_upper(k, n, alpha) if n > 0 else None
        bounds[cell] = StratumBound(
            population_n=pop_n, adjudicated_n=n, false_accepts=k, cp_upper=cp
        )
    return bounds


def aggregate_bound(bounds: Mapping[StratumCell, StratumBound]) -> StratumBound | None:
    """Conservatively combine per-cell bounds into ONE population-weighted upper bound.

    Population-WEIGHTED (never naive-pooled: pooling all ``k``/``n`` across strata would hide a
    correlated-failure stratum behind the clean bulk). Returns ``None`` when ANY cell with a
    non-empty population is itself unbounded (``cp_upper is None``) — the whole cannot be bounded
    while a stratum is un-adjudicated. The returned ``StratumBound`` aggregates the totals; its
    ``cp_upper`` is the population-share-weighted mean of the per-cell upper bounds.
    """
    total_pop = sum(b.population_n for b in bounds.values())
    if total_pop <= 0:
        return None
    weighted = 0.0
    total_n = total_k = 0
    for b in bounds.values():
        if b.population_n <= 0:
            continue
        if b.cp_upper is None:
            return None  # an unbounded stratum → the aggregate is unavailable
        weighted += (b.population_n / total_pop) * b.cp_upper
        total_n += b.adjudicated_n
        total_k += b.false_accepts
    return StratumBound(
        population_n=total_pop,
        adjudicated_n=total_n,
        false_accepts=total_k,
        cp_upper=weighted,
    )
