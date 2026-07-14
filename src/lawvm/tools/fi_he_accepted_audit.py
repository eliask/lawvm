"""``fi_he_accepted_audit`` — the FI HE projection of the accepted-unit audit (roadmap T2.1).

Projects the FI HE proposed-op ACCEPTED units (the payload / independent ``ReferenceExact``
population the ``fi-he-ir-corpus`` sweep certifies) into the jurisdiction-agnostic harness in
:mod:`lawvm.tools.accepted_unit_audit`, and writes the audit artifacts:

* ``manifest.json`` — the accepted population by stratum cell, the sampling params, the sample
  coverage, and the content-addressed manifest hash (provenance). ALWAYS written.
* ``queue.jsonl`` — the LEAK-FREE blind adjudication queue (one :class:`BlindAuditRow` per line).
  ALWAYS written.
* ``bounds.json`` — the per-stratum + aggregate REPORT-ONLY Clopper–Pearson upper bounds. Written
  ONLY once a human's adjudications are imported; with none, the manifest records the bounds as
  ``bound_unavailable`` (NEVER 0 / benign / "nearly 100 %").

STRATA
------
An HE is born-digital Finnish prose, so every accepted unit shares the SAME content stratum
(``born_digital / latin / latin / clean``). The AUDITED accepted population is EXACTLY the
reliance-grade wire ``ReferenceExact`` cells — the ``independent`` two-paths ``ReferenceExact``
units. A ``shared_only`` unit (agreement reached through the SHARED parser ALONE) is NOT reliance-
grade and is EXCLUDED from the audited population: a shared-parser-only agreement never certifies a
wire ``ReferenceExact``, so it must not be sampled as if it were. The exclusion is COUNTED (never
silent) — the manifest diagnostic ``accepted_unit_shared_only_excluded`` surfaces how many shared-
parser-only units were dropped, so a non-zero value is visible rather than a hidden dilution.
(Measured on ``--sample 60``: independent=156 reliance-grade units audited; the ~431 shared_only
units are EXCLUDED, not sampled. The 156 independent count includes 9 body-less repeal ops that
never enter the 578 payload census.)
"""
from __future__ import annotations

import hashlib
import json
import os
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

from lawvm.tools.accepted_unit_audit import (
    AcceptanceClass,
    AcceptedAuditUnit,
    Adjudication,
    AuditStratum,
    FontClass,
    Modality,
    QualityBand,
    ScriptClass,
    StratumCell,
    Verdict,
    aggregate_bound,
    build_blind_queue,
    compute_stratum_bounds,
    stratified_sample,
)
from lawvm.tools.fi_he_ir_compare import AcceptedPayloadUnit

#: The single CONTENT stratum every FI HE accepted unit shares (born-digital Finnish prose).
FI_HE_CONTENT_STRATUM = AuditStratum(
    modality=Modality.BORN_DIGITAL,
    font_class=FontClass.LATIN,
    script_class=ScriptClass.LATIN,
    quality_band=QualityBand.CLEAN,
)

#: The conventional confidence_level LEVEL (matches the existing ``clopper_pearson_upper`` default
#: alpha=0.05). It is a report knob, not a gate; the publication confidence_level is the owner's call.
_DEFAULT_CONFIDENCE = 0.95


def _claim_id(unit: AcceptedPayloadUnit) -> str:
    """A stable CONTENT-ADDRESSED id for an accepted FI HE op.

    A pure function of the op's identity + candidate reading — row-order independent, stable
    across runs, and re-keyed if the source reading changes. No floats enter the hash.
    """
    h = hashlib.sha256()
    for part in (unit.he_id, unit.target_ref, unit.action, unit.candidate_body):
        h.update(part.encode("utf-8"))
        h.update(b"\x00")
    return h.hexdigest()


def _candidate_op(unit: AcceptedPayloadUnit) -> str:
    """The SOURCE-reading candidate op a blind auditor confirms (never the XML reference).

    ``<action> <target_ref>`` for a body-less structural op (repeal / commencement / expiry);
    the proposed body is appended for a replace / insert op so the auditor can check the text.
    """
    head = f"{unit.action} {unit.target_ref}"
    return f"{head}\n{unit.candidate_body}" if unit.candidate_body else head


def _partition_accepted(
    accepted: Sequence[AcceptedPayloadUnit],
) -> Tuple[Tuple[AcceptedAuditUnit, ...], int]:
    """Split accepted ops into the RELIANCE-GRADE audit units + the shared_only excluded count.

    Only an ``independent`` unit (it promoted to an INDEPENDENT two-paths ``ReferenceExact`` — the
    validator-accepted wire ``ReferenceExact``) enters the audited accepted population. A
    ``shared_only`` unit (``u.independent`` is False — agreement reached through the SHARED parser
    ALONE) is NOT reliance-grade and is EXCLUDED; the exclusion is COUNTED (never silently dropped)
    so a non-zero value surfaces as a manifest diagnostic. De-dup is by content-addressed
    ``claim_id`` (a defensive guard against an accidental repeat; the corpus surfaces each op once).
    """
    seen: set[str] = set()
    kept: List[AcceptedAuditUnit] = []
    excluded: set[str] = set()
    for u in accepted:
        cid = _claim_id(u)
        if cid in seen:
            continue
        seen.add(cid)
        if not u.independent:
            # A shared-parser-only agreement is NOT reliance-grade wire ReferenceExact — it must
            # never be sampled as an accepted RX cell. Counted, not silently discarded.
            excluded.add(cid)
            continue
        kept.append(
            AcceptedAuditUnit(
                claim_id=cid,
                he_id=u.he_id,
                source_locator=u.source_locator,
                candidate_op=_candidate_op(u),
                stratum=FI_HE_CONTENT_STRATUM,
                acceptance=AcceptanceClass.INDEPENDENT,
            )
        )
    return tuple(kept), len(excluded)


def project_units(
    accepted: Sequence[AcceptedPayloadUnit],
) -> Tuple[AcceptedAuditUnit, ...]:
    """Project the RELIANCE-GRADE accepted ops into audit units (independent RX only, deduped).

    The audited accepted population is EXACTLY the validator-accepted wire ``ReferenceExact`` cells
    — the units that promoted to an INDEPENDENT two-paths ``ReferenceExact`` (``u.independent``). A
    ``shared_only`` unit (shared-parser-only agreement) is NOT reliance-grade and is EXCLUDED here
    (it never enters the sampled accepted population); its count is surfaced separately via
    :func:`shared_only_excluded_count`.
    """
    return _partition_accepted(accepted)[0]


def shared_only_excluded_count(accepted: Sequence[AcceptedPayloadUnit]) -> int:
    """Count of shared-parser-only (non-reliance-grade) units EXCLUDED from the audited population.

    Surfaced as the manifest diagnostic ``accepted_unit_shared_only_excluded`` so the exclusion of
    non-reliance-grade agreement is visible, never a silent dilution of the accepted RX census.
    """
    return _partition_accepted(accepted)[1]


def population_by_cell(units: Sequence[AcceptedAuditUnit]) -> Dict[StratumCell, int]:
    """Accepted-population size per (content-stratum, acceptance) cell."""
    counts: Dict[StratumCell, int] = {}
    for u in units:
        counts[u.cell()] = counts.get(u.cell(), 0) + 1
    return counts


def _manifest_hash(units: Sequence[AcceptedAuditUnit]) -> str:
    """A content id of the accepted population (sorted claim_ids) for deterministic provenance."""
    h = hashlib.sha256()
    for cid in sorted(u.claim_id for u in units):
        h.update(cid.encode("utf-8"))
        h.update(b"\x00")
    return h.hexdigest()


def _cell_json(cell: StratumCell) -> Dict[str, str]:
    stratum, acceptance = cell
    return {"content_stratum": stratum, "acceptance": acceptance}


def resolve_sample_sizes(
    population: Mapping[StratumCell, int],
    requested: Mapping[str, Optional[int]],
) -> Dict[StratumCell, int]:
    """Resolve per-acceptance requested sizes into per-cell sizes.

    ``requested`` maps an acceptance value (``"independent"`` / ``"shared_only"``) to a size or
    ``None``. A ``None`` (no explicit allocation) audits the WHOLE cell (the mechanism-neutral
    default — subsampling to a smaller n is a PUBLICATION allocation the owner sets, not a
    mechanism default). A size larger than the cell population is clamped to the population.
    """
    sizes: Dict[StratumCell, int] = {}
    for cell, pop in population.items():
        _stratum, acceptance = cell
        want = requested.get(acceptance)
        sizes[cell] = pop if want is None else max(0, min(want, pop))
    return sizes


def load_adjudications(path: str) -> Tuple[Adjudication, ...]:
    """Load blind adjudications from a JSONL file (``{"audit_id", "verdict"}`` per line).

    An unknown verdict string raises — a mislabelled adjudication must never silently vanish.
    """
    out: List[Adjudication] = []
    with open(path, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            rec = json.loads(line)
            out.append(
                Adjudication(
                    audit_id=str(rec["audit_id"]),
                    verdict=Verdict(str(rec["verdict"])),
                )
            )
    return tuple(out)


def build_manifest(
    units: Sequence[AcceptedAuditUnit],
    sample: Sequence[AcceptedAuditUnit],
    sizes: Mapping[StratumCell, int],
    *,
    seed: int,
    confidence_level: float,
    bounds_available: bool,
    pdf_source_unresolved: int = 0,
    shared_only_excluded: int = 0,
) -> Dict[str, object]:
    """The manifest: population, strata, sampling params, coverage, and bounds availability.

    ``pdf_source_unresolved`` is the count of payload accepted units the audit EXCLUDED (fail-
    closed) because no genuine PDF source op backed them — surfaced as a typed diagnostic so a
    non-zero value is visible, never a silent reference leak. 0 today.
    ``shared_only_excluded`` is the count of shared-parser-only (non-reliance-grade) accepted units
    EXCLUDED from the audited population — the audited population is EXACTLY the independent wire
    ``ReferenceExact`` cells; a shared-parser-only agreement never enters it, and the exclusion is
    counted here rather than silently diluting the accepted RX census.
    """
    pop = population_by_cell(units)
    sample_pop = population_by_cell(sample)
    strata = []
    for cell in sorted(pop):
        strata.append(
            {
                "cell": _cell_json(cell),
                "population_n": pop[cell],
                "sample_size": sizes.get(cell, 0),
                "sampled_n": sample_pop.get(cell, 0),
            }
        )
    return {
        "audit": "fi_he_accepted_unit_audit",
        "manifest_hash": _manifest_hash(units),
        "population_total": len(units),
        "sample_total": len(sample),
        "sampling": {"seed": seed, "confidence_level": confidence_level},
        "strata": strata,
        # PREDECLARED adjudication protocol (review B2), frozen BEFORE the blind queue is drawn so
        # a reviewer cannot re-negotiate a hard unit's disposition after seeing it: every selected
        # unit MUST terminate; the ordinary bound is withheld until the whole sample is terminal.
        "adjudication_protocol": {
            "selected_sample_frozen_before_adjudication": True,
            "terminal_dispositions": [
                "verified_correct", "false_accept", "source_indeterminate",
                "reviewer_conflict_resolved",
            ],
            "source_indeterminate": "audit_failure",
            "unresolved_reviewer_conflict": "failure_until_resolved",
            "missing_source_artifact": "campaign_invalid",
            "ordinary_bound_available_iff": (
                "terminal_n == selected_sample_n AND missing_n == 0 AND protocol_invalid_n == 0"
            ),
        },
        # Typed, counted exclusions (never silent):
        #  * pdf_source_unresolved — payload accepted units EXCLUDED for lack of a genuine PDF
        #    source op (never emitted with the XML target); 0 today.
        #  * shared_only_excluded — shared-parser-only (non-reliance-grade) accepted units EXCLUDED
        #    from the audited population (the audited population is EXACTLY the independent wire
        #    ReferenceExact cells; a shared-parser-only agreement never certifies wire RX).
        "diagnostics": {
            "accepted_unit_pdf_source_unresolved": pdf_source_unresolved,
            "accepted_unit_shared_only_excluded": shared_only_excluded,
        },
        # No adjudications yet ⇒ the bound is UNAVAILABLE, never fabricated. The rule-of-three
        # bound (1 - alpha**(1/n), ≈ 3/n at 95 %) applies per stratum once k=0 over n adjudicated.
        "bounds": (
            "see bounds.json"
            if bounds_available
            else "bound_unavailable — no adjudications imported (never 0 / benign / nearly-100%)"
        ),
    }


def build_bounds_report(
    units: Sequence[AcceptedAuditUnit],
    sample: Sequence[AcceptedAuditUnit],
    adjudications: Sequence[Adjudication],
    *,
    confidence_level: float,
) -> Dict[str, object]:
    """The report-only per-stratum + aggregate Clopper–Pearson bounds report.

    ``sample`` gates which adjudications may enter ``n`` (see :func:`compute_stratum_bounds`);
    ``units`` supplies the population coverage.
    """
    per_cell = compute_stratum_bounds(units, sample, adjudications, confidence_level=confidence_level)
    agg = aggregate_bound(per_cell)
    return {
        "confidence_level": confidence_level,
        "note": (
            "REPORT-ONLY false-accept upper bound; never a gate, threshold, or per-unit "
            "probability. The ordinary bound is AVAILABLE only when the WHOLE selected sample is "
            "terminally adjudicated (no missing / reviewer-conflict / protocol-invalid unit); "
            "source_indeterminate is a predeclared audit FAILURE. A conservative worst-case "
            "bound (nonterminal treated as failure) is exposed meanwhile. Foreign / duplicate "
            "labels never count."
        ),
        "strata": [
            {"cell": _cell_json(cell), **per_cell[cell].to_json()}
            for cell in sorted(per_cell)
        ],
        "aggregate": (
            agg.to_json() if agg is not None else {"bound_status": "bound_unavailable"}
        ),
    }


def write_audit(
    out_dir: str,
    accepted: Sequence[AcceptedPayloadUnit],
    *,
    seed: int,
    requested_sizes: Mapping[str, Optional[int]],
    confidence_level: float = _DEFAULT_CONFIDENCE,
    adjudications: Sequence[Adjudication] = (),
    pdf_source_unresolved: int = 0,
) -> Dict[str, object]:
    """Write ``manifest.json`` + ``queue.jsonl`` (+ ``bounds.json`` iff adjudicated).

    Returns the manifest dict (also written to disk). Deterministic: the queue bytes depend only
    on the accepted population, the seed, and the sample sizes — never on input order.
    ``pdf_source_unresolved`` is surfaced as a manifest diagnostic (fail-closed exclusions).
    """
    os.makedirs(out_dir, exist_ok=True)
    units = project_units(accepted)
    shared_only_excluded = shared_only_excluded_count(accepted)
    pop = population_by_cell(units)
    sizes = resolve_sample_sizes(pop, requested_sizes)
    sample = stratified_sample(units, sizes, seed=seed)
    queue = build_blind_queue(sample)

    with open(os.path.join(out_dir, "queue.jsonl"), "w", encoding="utf-8") as fh:
        for row in queue:
            fh.write(json.dumps(row.to_json(), ensure_ascii=False, sort_keys=True) + "\n")

    bounds_available = bool(adjudications)
    manifest = build_manifest(
        units, sample, sizes, seed=seed, confidence_level=confidence_level,
        bounds_available=bounds_available, pdf_source_unresolved=pdf_source_unresolved,
        shared_only_excluded=shared_only_excluded,
    )
    with open(os.path.join(out_dir, "manifest.json"), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, ensure_ascii=False, indent=2, sort_keys=True)

    bounds_path = os.path.join(out_dir, "bounds.json")
    if bounds_available:
        report = build_bounds_report(units, sample, adjudications, confidence_level=confidence_level)
        with open(bounds_path, "w", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=2, sort_keys=True)
    elif os.path.exists(bounds_path):
        # DEFECT-3: a no-adjudication run must never leave a PRIOR run's numeric bounds.json
        # behind — that would expose stale bounds while the manifest says bound_unavailable.
        os.remove(bounds_path)

    return manifest
