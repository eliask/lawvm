"""``lawvm fi-pilot-scope-manifest`` — print the FI pilot DRAFT scope manifest.

READ-ONLY, EVIDENCE-ONLY diagnostic. Builds
:func:`lawvm.finland.fi_pilot_scope_manifest.build_fi_pilot_scope_manifest` and
prints its omission-honest reconciliation + per-axis scoped tally. It mints
nothing, and the v0 schema names it emits are RC0 (EXPERIMENTAL / DRAFT /
non-stable-until-owner-ratified — not a frozen wire format). It makes NO outward
"1 of N" / coverage claim: the output is explicitly a DRAFT, NON-DENOMINATOR
scoped accounting relative to a single curated act, never "% of law".
"""
from __future__ import annotations

import argparse
import json

from lawvm.finland.fi_pilot_scope_manifest import build_fi_pilot_scope_manifest


def main(args: argparse.Namespace) -> None:
    manifest = build_fi_pilot_scope_manifest()
    recon = manifest.reconcile()

    if getattr(args, "json", False):
        payload = {
            "manifest_id": manifest.manifest_id,
            "canonical": manifest.to_canonical_dict(),
            "axis_tally": manifest.axis_tally(),
            "declaration_provenance": manifest.declaration_provenance,
            "denominator_standing": manifest.denominator_standing,
            "denominator_result": manifest.denominator_result().to_canonical_dict(),
            "occurrences": [
                {
                    "occurrence_id": o.occurrence_id,
                    "source_identity_basis": o.unit.source_identity_basis,
                    "source_unit_id": o.unit.source_unit_id,
                    "locator": o.unit.locator.canonical_key(),
                    "locator_render": o.unit.locator.render(),
                    "instruction_unit_kind": o.unit.instruction_unit_kind,
                    "derived_top_line_display_only": o.instruction_status.derived_top_line(),
                    "instruction_status": o.instruction_status.to_canonical_dict(),
                }
                for o in manifest.rows
            ],
        }
        print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))
        return

    print("FI PILOT SCOPE MANIFEST — DRAFT (evidence-only, off the authority waist)")
    print("  schemas      : RC0 (v0 names EXPERIMENTAL / non-stable-until-owner-ratified)")
    print(f"  scope_id     : {manifest.manifest_scope_id}")
    print(f"  jurisdiction : {manifest.jurisdiction}")
    print(f"  is_draft     : {manifest.is_draft} (derived)")
    print(f"  declaration  : {manifest.declaration_provenance}")
    _result = manifest.denominator_result()
    print(f"  denominator  : {manifest.denominator_standing} (NOT a reliance denominator)")
    print(f"  denom_reasons: {list(_result.reasons)} (fail-closed until upstream SourceUnit lands)")
    print(f"  manifest_id  : {manifest.manifest_id}")
    print(
        f"  universe     : kind={manifest.universe.universe_kind} "
        f"closed_world_claim={manifest.universe.closed_world_claim}"
    )
    print(f"  declared_universe_root : {manifest.declared_universe_root}")
    print(f"  row_map_root           : {manifest.row_map_root}")
    print(
        f"  reconciliation : {recon.verdict} "
        f"(declared={recon.declared_count} rows={recon.row_count} "
        f"shortfalls={len(recon.shortfalls)} surpluses={len(recon.surpluses)})"
    )
    print("  NOTE: scoped accounting relative to a DRAFT curated slice — NOT coverage / '% of law'.")
    print("  occurrences:")
    for o in manifest.rows:
        print(f"    - occurrence_id : {o.occurrence_id}")
        print(f"      identity_basis: {o.unit.source_identity_basis}")
        print(f"      source_unit_id: {o.unit.source_unit_id}")
        print(f"      locator       : {o.unit.locator.render()}")
        print(f"      kind          : {o.unit.instruction_unit_kind}")
        print(f"      top_line(disp): {o.instruction_status.derived_top_line()}")
        for k, v in o.instruction_status.to_canonical_dict().items():
            if k == "schema":
                continue
            print(f"        {k}: {v}")
    for d in (*recon.shortfalls, *recon.surpluses):
        print(f"  [{d.kind}] {d.occurrence_id}: {d.detail}")
