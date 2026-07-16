'``fi-he-op-census`` — the Sequence-A universal HE op-equivalence disposition census (task #37).\n\nIterate the FROZEN, pre-declared slice manifest (:mod:`lawvm.finland.he_seqA_slice`), run the SAME\nproduction assessment as #25 (:func:`lawvm.tools.fi_he_assessment_bundle.run_from_farchive`) on EVERY\nHE, verify EVERY unit of EVERY HE (universal — non-amending HEs contribute their empty universe as\nsuch), and AGGREGATE the full disposition census across all units.\n\nThis is ORCHESTRATION + AGGREGATION over the #20/#25 adapter+emitter — no new equivalence or\npromotion machinery. The headline is the full CENSUS, never an RX percentage: the reliance-grade\nREFERENCE_EXACT count is a DISCOVERED residual reported *inside* the census.\n\nTwo censuses are aggregated and both are honest:\n\n* the **lawvm-native account census** (:attr:`HEOpDispositionReport.lawvm_census`), whose\n  ``reference_exact`` includes RX reached by ANY of the adapter\'s equivalences (byte-identity AND\n  independent-operation-equality); and\n  ``v1 assessment bundle``), whose ``reference_exact`` counts only cells that carry a\n  RELIANCE-GRADE wire witness — registered disjoint lineage, byte-identity payload, the strict spec,\n  and an empty fired receipt. A native operation-equality RX that cannot emit such a wire witness\n  fails CLOSED to ``unresolved:census_incomplete`` on the wire. The reliance-grade headline is the\n  WIRE ``reference_exact`` count; :func:`verify_rx_cell_reliance_grade` re-proves each such cell.\n\nUNIVERSAL DENOMINATOR (task #38) — nothing is silently dropped from N.\n    Every op/clause candidate the lowering DETECTS but cannot turn into a comparable op enters the\n    universe as a typed terminal ``Unresolved(CENSUS_INCOMPLETE)`` SENTINEL, never a silent drop:\n    an enacting-clause span that lowered to no op (``drop:<side>:unsupported_construction``), an op\n    whose target could not be resolved (``drop:<side>:targetless_op``), or a per-clause lowering\n    exception (``drop:source:clause_exception``). Born-digital is an ASSESSED STRATUM\n    (:func:`lawvm.finland.he_seqA_slice.classify_source_stratum`), not a pre-filter — a scanned/thin\n    member stays in the denominator tagged with its stratum. A legitimately NON-AMENDING HE (no\n    enacting clause on either witness) has an empty universe; a "text existed but produced no op"\n    coverage gap can no longer masquerade as that empty-success — it surfaces as a drop sentinel.\n\n    The frozen aggregate over the 2023 slice is **N = 1228**. The #38 boundary closure grew N to 1254\n    (the +44 previously-silent drops, now typed ``census_incomplete`` sentinels); task #39 then keyed\n    op-occurrences on the FULLY-SPECIFIED OPERATION LOCUS — the canonical ``target_ref`` PLUS the op\'s\n    LOCUS FAMILY (an EXHAUSTIVE, fail-closed table; :func:`lawvm.tools.fi_he_ir_compare.\n    operation_locus_family`) and a relocation op\'s DESTINATION. This de-poisons the §137\n    ``replace``-vs-``insert`` collision AND the ``relabel``-vs-``replace`` collisions (a relabel is a\n    distinct ``rel`` locus, not a modification), merging the symmetric false-contradiction\n    occurrence-pairs into cross-side matched cells (N 1254→1228; no occurrence dropped — the\n    denominator reconciles as N == S + R + E − P). This finer locus-family key does NOT change the\n    REFERENCE_EXACT count — it only SPLITS previously-colliding loci, never breaks an already-unique\n    one — every RX cell\'s structural address + source hashes are unchanged, and insert RX honestly\n    carry their family marker in the reported unit_locus. The current cohort counts of record\n    (post-#40 coordinated multi-verb segmentation, asserted by this tool\'s tests) are reliance-grade\n    wire = 44, native account = 61.\n\nNo real HE payload text is produced by this tool\'s summary — only locators, integer counts, unit\nloci strings (e.g. ``1501/1993/26j``), and source sha256 hashes.\n'
from __future__ import annotations

import argparse
import json
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from lawvm.core.assessment_bundle import STRICT_EQUIVALENCE_SPEC_REF
from lawvm.finland import he_seqA_slice as slice_mod
from lawvm.tools.fi_he_assessment_bundle import run_from_farchive
from lawvm.tools.fi_he_ir_compare import split_locus_key


@dataclass(frozen=True, slots=True)
class RxCell:
    """One DISCOVERED reliance-grade REFERENCE_EXACT cell (a residual surviving verification).

    Records only loci + hashes — WHERE the reliance-positive was found and over WHICH source bytes —
    never the payload text. The FULL ledger unit identity is reported HONESTLY (task #39 review):

      * ``unit_locus`` — the ACTUAL ledger unit id (sans the ``unit:`` prefix), WITH any locus-family
        marker (e.g. ``360/1968/52j~insert-destination`` for an insert RX). This is the real key the
        cell was matched at; it is NOT projected back to the bare address.
      * ``structural_address`` — the BARE ``target_ref`` (statute/section), marker stripped. Stable
        across the #39 key change (a finer key never moved a modification address).
      * ``locus_family`` — the op's locus family (``ins`` / ``mod`` / ``rel`` / ``tmp`` / ``hdg``).

    ``pdf_sha256`` / ``xml_sha256`` are the SOURCE-document hashes (unchanged by the key change).
    """

    he_id: str
    unit_locus: str
    structural_address: str
    locus_family: str
    dimension: str
    pdf_sha256: str
    xml_sha256: str


@dataclass(frozen=True, slots=True)
class HEResult:
    """Per-HE frozen provenance + shape (loci + hashes + counts; no HE text)."""

    he_number: int
    he_id: str
    unit_count: int
    born_digital_nonspace: int
    pdf_sha256: str
    xml_sha256: str
    native_reference_exact: int
    wire_reference_exact: int
    operation_claim_count: int
    #: The ASSESSED source stratum (task #38) — born_digital / sparse_text_layer_ocr_required /
    #: no_text_layer. A classification, never a filter: every stratum stays in the denominator.
    stratum: str = "born_digital"
    #: Count of enumeration-drop SENTINEL units (op/clause candidates detected but not lowerable to
    #: a comparable op) this HE contributed — each a typed Unresolved(CENSUS_INCOMPLETE), never a
    #: silent drop.
    sentinel_count: int = 0


@dataclass
class SliceCensus:
    """The aggregate Sequence-A census over the whole pre-declared slice."""

    slice_year: int
    he_numbers: tuple[int, ...]
    total_units: int = 0
    #: OCCURRENCE-CONSERVATION inventory (task #39 review CHANGE 3), aggregated over the slice, so the
    #: denominator is auditable per side, not just as a final N + sentinel total. The invariant
    #: ``N == S + R + E − P`` holds: every source/reference occurrence is incident to exactly one unit
    #: (a two-sided matched pair merges one of each into ONE unit, hence −P); standalone sentinels add
    #: E. S = source occurrences; R = reference occurrences; P = two-sided matched-pair units (both a
    #: source AND a reference occurrence present); E = standalone units with NO occurrence (drop /
    #: enumeration-incomplete sentinels).
    source_occurrences: int = 0
    reference_occurrences: int = 0
    matched_pair_units: int = 0
    standalone_sentinel_units: int = 0
    #: lawvm-native account census (reference_exact includes operation-equality RX).
    native_census: Counter = field(default_factory=Counter)
    
    wire_by_class: Counter = field(default_factory=Counter)
    
    wire_by_reason: Counter = field(default_factory=Counter)
    native_reference_exact: int = 0
    #: Durable LawVM-owned full-operation claims. Conservation requires exact
    #: equality with ``native_reference_exact``; the wire count remains separate.
    operation_claim_count: int = 0
    wire_reference_exact: int = 0
    rx_cells: list[RxCell] = field(default_factory=list)
    per_he: list[HEResult] = field(default_factory=list)
    #: The ASSESSED source-stratum distribution over the slice (task #38): a REPORTED census fact,
    #: never a pre-filter. Every member is counted in exactly one stratum.
    by_stratum: Counter = field(default_factory=Counter)
    #: Enumeration-drop SENTINEL shapes: ``{drop:<side>:<shape>: count}`` — every op/clause candidate
    #: DETECTED but not lowerable to a comparable op, inventoried as a typed terminal unit (task #38
    #: holes #1/#2). These sum into the ``census_incomplete`` reason of the aggregate censuses.
    sentinel_shapes: Counter = field(default_factory=Counter)
    #: HE numbers whose universe is EMPTY (0 units): legitimately NON-AMENDING HEs — no enacting
    #: clause on either witness and no drop sentinel (task #38 hole #4). A "text existed but produced
    #: no op" coverage gap can no longer land here — it surfaces as a drop sentinel instead.
    empty_universe_he_numbers: list[int] = field(default_factory=list)

    @property
    def he_count(self) -> int:
        return len(self.he_numbers)


def verify_rx_cell_reliance_grade(bundle: dict, row: dict) -> None:
    """Re-prove that ONE emitted ``reference_exact`` ledger row is genuinely reliance-grade.

    Raises ``AssertionError`` unless the cell carries: the STRICT byte-identity equivalence spec;
    a registered candidate dependency signature and a registered reference dependency signature that
    are BOTH non-empty and DISJOINT (independent lineage); a candidate claim value byte-identical to
    the reference claim value (byte-identity payload, never substituted); and a single comparison
    evidence whose fired difference-class set is EMPTY (a clean exact match). Reuses only the
    adapter/emitter's own wire guarantees — no new machinery.
    """
    d = row["disposition"]
    assert d["variant"] == "reference_exact", "not a reference_exact row"
    unit = row["unit"]
    assert d["equivalence_spec_ref"] == STRICT_EQUIVALENCE_SPEC_REF, (
        f"{unit}: RX must carry the strict byte-identity spec"
    )
    sigs = {
        s["signature_ref"]: {c["value"] for c in s["components"]}
        for s in bundle["dependency_signatures"]
    }
    cand = sigs.get(d["candidate_dependency_signature_ref"])
    ref = sigs.get(d["reference_dependency_signature_ref"])
    assert cand is not None and ref is not None, f"{unit}: RX lineage signatures unregistered"
    assert cand and ref and not (cand & ref), f"{unit}: RX lineages must be non-empty + disjoint"
    cand_claims = {c["subject_locus"]: c for c in bundle["candidate_claims"]}
    ref_claims = {c["subject_locus"]: c for c in bundle["reference_claims"]}
    assert unit in cand_claims and unit in ref_claims, f"{unit}: RX missing paired claims"
    assert cand_claims[unit]["value"] == ref_claims[unit]["value"], (
        f"{unit}: RX payload must be byte-identical (never substituted toward the reference)"
    )
    evidence = {e["evidence_ref"]: e for e in bundle["comparison_evidence"]}
    (ev_ref,) = d["comparison_evidence_refs"]
    assert evidence[ev_ref]["fired_difference_classes"] == [], (
        f"{unit}: RX comparison evidence must have an EMPTY fired-difference receipt"
    )


def assess_slice(
    farchive_path: str,
    *,
    emit_dir: Optional[Path] = None,
    operation_overlay_dir: Optional[Path] = None,
    verify_rx: bool = True,
) -> SliceCensus:
    """Run the universal Sequence-A census over the frozen slice and aggregate every unit.

    For each HE in :func:`lawvm.finland.he_seqA_slice.slice_members`: extract the production reading
    once (also used to VERIFY the born-digital property), run the shared #25 entrypoint, aggregate
    the native + wire censuses, and collect each reliance-grade ``reference_exact`` cell (loci +
    hashes only). If ``emit_dir`` is given, re-emit each HE's canonical bundle there (the
    input to downstream validation). If ``verify_rx`` (default), every collected RX cell is
    re-proven reliance-grade via :func:`verify_rx_cell_reliance_grade`.
    """
    from lawvm.tools.fi_he_ir_compare import he_pdf_reading_text

    census = SliceCensus(
        slice_year=slice_mod.SLICE_YEAR, he_numbers=slice_mod.slice_members()
    )
    if emit_dir is not None:
        emit_dir.mkdir(parents=True, exist_ok=True)
    if operation_overlay_dir is not None:
        operation_overlay_dir.mkdir(parents=True, exist_ok=True)

    for n in census.he_numbers:
        pdf_loc = slice_mod.pdf_locator(n)
        xml_loc = slice_mod.xml_locator(n)
        he_id = slice_mod.he_id(n)
        # Read the production text ONCE — it doubles as the born-digital witness and the reading fed
        # to the assessment (passed through so the pdfium parse is not repeated).
        reading_text = he_pdf_reading_text(farchive_path, pdf_loc)
        nonspace = len("".join(reading_text.split()))
        stratum = slice_mod.classify_source_stratum(nonspace)
        census.by_stratum[stratum] += 1

        out_path = (emit_dir / f"he_{n}_{census.slice_year}_bundle.json") if emit_dir else None
        report, identity = run_from_farchive(
            farchive_path=farchive_path,
            pdf_locator=pdf_loc,
            xml_locator=xml_loc,
            he_year=census.slice_year,
            he_number=n,
            he_id=he_id,
            out_path=out_path,
            reading_text=reading_text,
        )
        bundle = json.loads(report.canonical_json())

        census.total_units += report.unit_count
        census.native_census.update(report.lawvm_census)
        census.wire_by_class.update(bundle["disposition_census"]["by_class"])
        census.wire_by_reason.update(bundle["disposition_census"]["by_reason"])
        census.native_reference_exact += report.reference_exact_count
        census.operation_claim_count += len(report.operation_claims)
        if len(report.operation_claims) != report.reference_exact_count:
            raise AssertionError(
                f"{he_id}: operation overlay did not conserve native ReferenceExact cells"
            )
        if operation_overlay_dir is not None:
            (operation_overlay_dir / f"he_{n}_{census.slice_year}_operation_overlay.json").write_text(
                report.operation_overlay_json(), encoding="utf-8"
            )

        # OCCURRENCE-CONSERVATION inventory (task #39 review CHANGE 3): S / R / P / E per HE, so the
        # denominator reconciles as N == S + R + E − P. A two-sided matched-pair unit (both a source
        # AND a reference occurrence) merges one of each into ONE unit (−P); a standalone sentinel
        # unit carries no occurrence (+E). Every occurrence is incident to exactly one unit.
        acc = report.account
        census.source_occurrences += len(acc.source_occurrences)
        census.reference_occurrences += len(acc.reference_occurrences)
        census.matched_pair_units += sum(
            1 for u in acc.units if u.source_occ is not None and u.reference_occ is not None
        )
        census.standalone_sentinel_units += sum(
            1 for u in acc.units if u.source_occ is None and u.reference_occ is None
        )

        # Inventory the enumeration-drop SENTINELS this HE contributed (op/clause candidates the
        # lowering DETECTED but could not turn into a comparable op) by shape, so the honest
        # denominator correction is auditable (task #38). Each is a typed CENSUS_INCOMPLETE unit.
        he_sentinels = 0
        for u in report.account.units:
            if u.unit_id.startswith("drop:"):
                census.sentinel_shapes[":".join(u.unit_id.split(":")[:3])] += 1
                he_sentinels += 1
        if report.unit_count == 0:
            census.empty_universe_he_numbers.append(n)

        wire_rx_rows = [
            r
            for r in bundle["disposition_ledger"]
            if r["disposition"]["variant"] == "reference_exact"
        ]
        census.wire_reference_exact += len(wire_rx_rows)
        for row in wire_rx_rows:
            if verify_rx:
                verify_rx_cell_reliance_grade(bundle, row)
            # Report the FULL, HONEST ledger unit identity (task #39 review CHANGE 2): the actual
            # unit locus WITH any family marker, plus the bare structural address and the family
            # recovered from it — never a cosmetic projection back to the bare address.
            unit_locus = row["unit"].replace("unit:", "", 1)
            structural_address, locus_family, _dest = split_locus_key(unit_locus)
            census.rx_cells.append(
                RxCell(
                    he_id=he_id,
                    unit_locus=unit_locus,
                    structural_address=structural_address,
                    locus_family=locus_family,
                    dimension=row["dimension"],
                    pdf_sha256=identity.pdf_sha256,
                    xml_sha256=identity.xml_sha256,
                )
            )

        census.per_he.append(
            HEResult(
                he_number=n,
                he_id=he_id,
                unit_count=report.unit_count,
                born_digital_nonspace=nonspace,
                pdf_sha256=identity.pdf_sha256,
                xml_sha256=identity.xml_sha256,
                native_reference_exact=report.reference_exact_count,
                wire_reference_exact=len(wire_rx_rows),
                operation_claim_count=len(report.operation_claims),
                stratum=stratum,
                sentinel_count=he_sentinels,
            )
        )

    return census


def census_headline(census: SliceCensus) -> str:
    """Render the honest census headline (the full census; RX is a residual reported inside)."""
    u_wire = census.wire_by_class.get("unresolved", 0)
    lines = [
        f"Sequence-A HE op-equivalence census — slice year {census.slice_year}",
        f"  slice: {census.he_count} HEs (pre-declared by objective locator criterion)",
        f"  N (total units, universal — no candidate dropped): {census.total_units}",
        "  ASSESSED source strata (classification, NOT a filter — every stratum in the denominator):",
    ]
    for k in sorted(census.by_stratum):
        lines.append(f"      {k}: {census.by_stratum[k]}")
    lines.append(
        "  enumeration-drop SENTINELS (detected op/clause candidates inventoried as typed "
        f"census_incomplete units, never dropped) — {sum(census.sentinel_shapes.values())}:"
    )
    for k in sorted(census.sentinel_shapes):
        lines.append(f"      {k}: {census.sentinel_shapes[k]}")
    lines.append(
        f"  legitimately-empty (non-amending) HEs — {len(census.empty_universe_he_numbers)}: "
        f"{census.empty_universe_he_numbers}"
    )
    lines.extend([
        "  Wire census (reliance-grade) — R / C / U:",
        f"    REFERENCE_EXACT (reliance-grade): {census.wire_reference_exact}",
        "    CORROBORATED: 0  (mandatory in v1 — no cell may carry Corroborated)",
        f"    UNRESOLVED: {u_wire}",
        f"    R + C + U = {census.wire_reference_exact} + 0 + {u_wire} "
        f"= {census.wire_reference_exact + u_wire} = N={census.total_units}",
        "    unresolved by reason:",
    ])
    for k in sorted(census.wire_by_reason):
        lines.append(f"      {k}: {census.wire_by_reason[k]}")
    lines.append(
        f"  lawvm-native account census (reference_exact={census.native_reference_exact} "
        f"— includes operation-equality RX that fails-closed on the wire):"
    )
    for k in sorted(census.native_census):
        lines.append(f"      {k}: {census.native_census[k]}")
    lines.append(
        "  durable LawVM operation overlays "
        f"(must equal native reference_exact): {census.operation_claim_count}"
    )
    lines.append(f"  DISCOVERED reliance-grade RX cells ({len(census.rx_cells)}):")
    for cell in census.rx_cells:
        lines.append(
            f"      {cell.he_id}  {cell.unit_locus}  ({cell.locus_family})  [{cell.dimension}]  "
            f"pdf={cell.pdf_sha256[:12]} xml={cell.xml_sha256[:12]}"
        )
    return "\n".join(lines)


def main(args: argparse.Namespace) -> None:
    farchive = getattr(args, "farchive", None) or slice_mod.FARCHIVE_REL
    emit_dir = Path(args.emit_dir) if getattr(args, "emit_dir", None) else None
    overlay_dir = (
        Path(args.operation_overlay_dir)
        if getattr(args, "operation_overlay_dir", None)
        else None
    )
    census = assess_slice(
        str(farchive), emit_dir=emit_dir, operation_overlay_dir=overlay_dir
    )
    if bool(getattr(args, "json", False)):
        print(
            json.dumps(
                {
                    "slice_year": census.slice_year,
                    "he_count": census.he_count,
                    "total_units": census.total_units,
                    "by_stratum": dict(census.by_stratum),
                    "sentinel_shapes": dict(census.sentinel_shapes),
                    "empty_universe_he_numbers": list(census.empty_universe_he_numbers),
                    "wire_by_class": dict(census.wire_by_class),
                    "wire_by_reason": dict(census.wire_by_reason),
                    "native_census": dict(census.native_census),
                    "wire_reference_exact": census.wire_reference_exact,
                    "native_reference_exact": census.native_reference_exact,
                    "operation_claim_count": census.operation_claim_count,
                    "rx_cells": [
                        {
                            "he_id": c.he_id,
                            "unit_locus": c.unit_locus,
                            "structural_address": c.structural_address,
                            "locus_family": c.locus_family,
                            "dimension": c.dimension,
                            "pdf_sha256": c.pdf_sha256,
                            "xml_sha256": c.xml_sha256,
                        }
                        for c in census.rx_cells
                    ],
                },
                indent=2,
                sort_keys=True,
            )
        )
    else:
        print(census_headline(census))
        if emit_dir is not None:
            print(f"  re-emitted {census.he_count} HE bundles to: {emit_dir}")
        if overlay_dir is not None:
            print(f"  emitted {census.he_count} operation overlay sidecars to: {overlay_dir}")
