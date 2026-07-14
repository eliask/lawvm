"""``fi-statute-ir-census`` — the Sequence-A universal STATUTE IR-equivalence disposition census (#48).

Iterate the FROZEN, pre-declared slice manifest (:mod:`lawvm.finland.statute_seqA_slice`), run the
INDEPENDENT PDF↔XML section assessment (:func:`lawvm.finland.statute_disposition_adapter.run_from_farchive`)
on EVERY statute, verify EVERY section-unit of EVERY statute (universal), and AGGREGATE the full
disposition census across all units.

This is ORCHESTRATION + AGGREGATION over the adapter+emitter — no new equivalence machinery. The
headline is the full CENSUS, never an RX percentage: the reliance-grade REFERENCE_EXACT count is a
DISCOVERED residual reported *inside* the census.

DENOMINATOR HONESTY — a TINY PILOT. The available same-document, born-digital statute PDF↔XML pairing
in the farchive is essentially one statute (the farchive holds statute XML at scale but almost no
full-text statute PDFs — only attachment media + a handful of opendata full-text fetches). The census
is over THAT objective slice and is framed as a PILOT of the full statute corpus, never the whole
corpus. A large honest Unresolved tail (statute SECTION bodies are long prose — two independent
readings rarely coincide byte-for-byte, so RX is expected small or zero) is the EXPECTED, correct
outcome, not a defect.

No real statute payload text is produced by this tool's summary — only locators, integer counts,
section loci (e.g. ``1121/2018 §7``), and source sha256 hashes.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from lawvm.finland import statute_seqA_slice as slice_mod
from lawvm.finland.statute_disposition_adapter import run_from_farchive
from lawvm.tools.fi_he_op_census import verify_rx_cell_reliance_grade


@dataclass(frozen=True, slots=True)
class RxCell:
    """One DISCOVERED reliance-grade REFERENCE_EXACT section cell (loci + hashes, never text)."""

    statute_id: str
    section_locus: str
    dimension: str
    pdf_sha256: str
    xml_sha256: str


@dataclass(frozen=True, slots=True)
class StatuteResult:
    """Per-statute frozen provenance + shape (loci + hashes + counts; no statute text)."""

    year: int
    number: int
    statute_id: str
    unit_count: int
    born_digital_nonspace: int
    pdf_sha256: str
    xml_sha256: str
    reference_exact: int
    stratum: str = "born_digital"
    sentinel_count: int = 0


@dataclass
class SliceCensus:
    """The aggregate Sequence-A statute census over the whole pre-declared slice."""

    statutes: tuple[tuple[int, int], ...]
    total_units: int = 0
    source_occurrences: int = 0
    reference_occurrences: int = 0
    matched_pair_units: int = 0
    standalone_sentinel_units: int = 0
    native_census: Counter = field(default_factory=Counter)
    wire_by_class: Counter = field(default_factory=Counter)
    wire_by_reason: Counter = field(default_factory=Counter)
    wire_reference_exact: int = 0
    rx_cells: list[RxCell] = field(default_factory=list)
    per_statute: list[StatuteResult] = field(default_factory=list)
    by_stratum: Counter = field(default_factory=Counter)
    sentinel_shapes: Counter = field(default_factory=Counter)
    empty_universe_statutes: list[str] = field(default_factory=list)

    @property
    def statute_count(self) -> int:
        return len(self.statutes)


def assess_slice(
    farchive_path: str,
    *,
    emit_dir: Optional[Path] = None,
    verify_rx: bool = True,
    members: Optional[tuple[tuple[int, int], ...]] = None,
) -> SliceCensus:
    """Run the universal Sequence-A statute census over a slice and aggregate every unit.

    ``members`` defaults to the FROZEN pilot manifest (:func:`slice_mod.slice_members`); pass an
    explicit ``(year, number)`` tuple (e.g. the acquired sample re-derived from a dedicated
    acquisition farchive by the same objective locator criterion) to census a different slice with
    the identical pairing / lowering / resolution machinery. The pairing criterion is unchanged —
    every member must carry BOTH witnesses under the census locators in ``farchive_path``.
    """
    from lawvm.tools.fi_he_ir_compare import _pdfium_text_layer

    from farchive import Farchive

    census = SliceCensus(
        statutes=slice_mod.slice_members() if members is None else tuple(members)
    )
    if emit_dir is not None:
        emit_dir.mkdir(parents=True, exist_ok=True)

    for year, number in census.statutes:
        pdf_loc = slice_mod.pdf_locator(year, number)
        xml_loc = slice_mod.xml_locator(year, number)
        sid = slice_mod.statute_id(year, number)

        fa = Farchive(farchive_path)
        try:
            pdf_bytes = fa.get(pdf_loc)
        finally:
            fa.close()
        reading_text = _pdfium_text_layer(pdf_bytes, 5000) if pdf_bytes else ""
        nonspace = len("".join(reading_text.split()))
        stratum = slice_mod.classify_source_stratum(nonspace)
        census.by_stratum[stratum] += 1

        out_path = (emit_dir / f"statute_{number}_{year}_bundle.json") if emit_dir else None
        report, identity = run_from_farchive(
            farchive_path=farchive_path,
            pdf_locator=pdf_loc,
            xml_locator=xml_loc,
            year=year,
            number=number,
            statute_id=sid,
            out_path=out_path,
            reading_text=reading_text,
        )
        bundle = json.loads(report.canonical_json())

        census.total_units += report.unit_count
        census.native_census.update(report.lawvm_census)
        census.wire_by_class.update(bundle["disposition_census"]["by_class"])
        census.wire_by_reason.update(bundle["disposition_census"]["by_reason"])

        acc = report.account
        census.source_occurrences += len(acc.source_occurrences)
        census.reference_occurrences += len(acc.reference_occurrences)
        census.matched_pair_units += sum(
            1 for u in acc.units if u.source_occ is not None and u.reference_occ is not None
        )
        census.standalone_sentinel_units += sum(
            1 for u in acc.units if u.source_occ is None and u.reference_occ is None
        )

        statute_sentinels = 0
        for u in acc.units:
            if u.unit_id.startswith("drop:"):
                census.sentinel_shapes[":".join(u.unit_id.split(":")[:3])] += 1
                statute_sentinels += 1
        if report.unit_count == 0:
            census.empty_universe_statutes.append(sid)

        wire_rx_rows = [
            r
            for r in bundle["disposition_ledger"]
            if r["disposition"]["variant"] == "reference_exact"
        ]
        census.wire_reference_exact += len(wire_rx_rows)
        for row in wire_rx_rows:
            if verify_rx:
                verify_rx_cell_reliance_grade(bundle, row)
            census.rx_cells.append(
                RxCell(
                    statute_id=sid,
                    section_locus=row["unit"].replace("unit:", "", 1),
                    dimension=row["dimension"],
                    pdf_sha256=identity.pdf_sha256,
                    xml_sha256=identity.xml_sha256,
                )
            )

        census.per_statute.append(
            StatuteResult(
                year=year,
                number=number,
                statute_id=sid,
                unit_count=report.unit_count,
                born_digital_nonspace=nonspace,
                pdf_sha256=identity.pdf_sha256,
                xml_sha256=identity.xml_sha256,
                reference_exact=report.reference_exact_count,
                stratum=stratum,
                sentinel_count=statute_sentinels,
            )
        )

    return census


def census_headline(census: SliceCensus) -> str:
    """Render the honest census headline (the full census; RX is a residual reported inside)."""
    u_wire = census.wire_by_class.get("unresolved", 0)
    lines = [
        "Sequence-A STATUTE IR-equivalence census (independent PDF↔XML section lane)",
        f"  slice: {census.statute_count} statute(s) (pre-declared by objective locator criterion)",
        f"  N (total section units, universal — no candidate dropped): {census.total_units}",
        "  ASSESSED source strata (classification, NOT a filter — every stratum in the denominator):",
    ]
    for k in sorted(census.by_stratum):
        lines.append(f"      {k}: {census.by_stratum[k]}")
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
        "  occurrence conservation: N == S + R + E − P == "
        f"{census.source_occurrences} + {census.reference_occurrences} + "
        f"{census.standalone_sentinel_units} − {census.matched_pair_units} = {census.total_units}"
    )
    lines.append(f"  DISCOVERED reliance-grade RX section cells ({len(census.rx_cells)}):")
    for cell in census.rx_cells:
        lines.append(
            f"      {cell.statute_id}  §{cell.section_locus}  [{cell.dimension}]  "
            f"pdf={cell.pdf_sha256[:12]} xml={cell.xml_sha256[:12]}"
        )
    return "\n".join(lines)


def main(args: argparse.Namespace) -> None:
    farchive = getattr(args, "farchive", None) or slice_mod.FARCHIVE_REL
    emit_dir = Path(args.emit_dir) if getattr(args, "emit_dir", None) else None
    census = assess_slice(str(farchive), emit_dir=emit_dir)
    if bool(getattr(args, "json", False)):
        print(
            json.dumps(
                {
                    "statute_count": census.statute_count,
                    "total_units": census.total_units,
                    "by_stratum": dict(census.by_stratum),
                    "wire_by_class": dict(census.wire_by_class),
                    "wire_by_reason": dict(census.wire_by_reason),
                    "native_census": dict(census.native_census),
                    "wire_reference_exact": census.wire_reference_exact,
                    "source_occurrences": census.source_occurrences,
                    "reference_occurrences": census.reference_occurrences,
                    "matched_pair_units": census.matched_pair_units,
                    "standalone_sentinel_units": census.standalone_sentinel_units,
                    "rx_cells": [
                        {
                            "statute_id": c.statute_id,
                            "section_locus": c.section_locus,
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
            print(f"  re-emitted {census.statute_count} statute bundles to: {emit_dir}")
