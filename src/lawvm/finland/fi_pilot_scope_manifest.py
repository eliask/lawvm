"""FI pilot DRAFT scope manifest — amending act ``1021/2000`` targeting
``283/1995`` section 2 (Pro §6, adjudication ``sol_adjudication_2026-07-17.pro.md``).

**REVERSIBLE / EVIDENCE-ONLY / OFF THE AUTHORITY WAIST / DRAFT.** This module
mints no authority, freezes no schema, and emits no outward certificate. It is a
hand-authored DRAFT enumeration of the source-instruction occurrences of the FI
pilot amending act, expressed with the jurisdiction-neutral carriers in
:mod:`lawvm.core.source_instruction_scope`.

Two disciplines are load-bearing here:

1. **Source-owned identity (Pro §6).** The occurrence id derives from the SOURCE
   unit id + a structured locator + the instruction-unit kind — NOT from parser
   output. This enumeration is authored from the source's *structure*, not from a
   parser's selected action / candidate / ordinal, precisely so that when the
   D2 parser account is later built it BINDS these ids rather than minting new
   ones. Re-running the parser cannot renumber this population.

2. **Honest pre-D2 status (AGENTS.md §0).** This lane lands BEFORE the D2 witness,
   the C3 candidate, the dossier, verification, grant, execution and publication.
   So every axis except ``enumeration_status`` sits at its conservative default:
   nothing is extracted, populated, verified, granted, executed, published, or
   relied-upon yet. ``source_availability_status`` is ``unknown`` because this
   lane does not pin the source bytes — that is the ``SourceBundleVersion`` lane
   that Pro §6 orders immediately BEFORE the manifest but which this P0 lane does
   not itself execute. Claiming ``available`` here would overstate.

This is a DRAFT slice of ONE amending act. It says NOTHING about the rest of FI
(``is_draft=True``, ``curated_slice`` universe, ``closed_world_claim=False``).
The counts are scoped accounting, never coverage or "% of law".
"""
from __future__ import annotations

from lawvm.core.source_instruction_scope import (
    PilotScopeManifest,
    ScopeUniverse,
    SourceInstructionOccurrence,
    SourceInstructionStatus,
    SourceInstructionUnit,
    build_pilot_scope_manifest,
)

# The pilot's target + amending work (task scope). Work ids follow the repo's
# ``fi/<number>/<year>`` convention.
FI_PILOT_AMENDING_WORK = "fi/1021/2000"
FI_PILOT_TARGET_WORK = "fi/283/1995"
FI_PILOT_TARGET_SECTION = "2"

# The SOURCE unit id is the amending act's enacting-provision source unit — a
# document/source-bundle-owned identity, NOT a parser artifact id. (When the
# SourceBundleVersion lane pins the actual artifact bytes it will supply the
# canonical source_unit_id; this DRAFT uses a stable structural handle.)
_PILOT_SOURCE_UNIT_ID = f"{FI_PILOT_AMENDING_WORK}#enacting-provision"

# The declaration provenance: WHERE this DRAFT enumeration comes from. It is a
# hand-authored structural reading of the amending act's enacting formula
# (johtolause) targeting §2 of the target work — explicitly NOT a parser output.
_PILOT_DECLARATION_REF = (
    "draft:structural-reading:1021-2000-johtolause:targets:283-1995-2 "
    "(hand-authored source-structure enumeration; pending SourceBundleVersion "
    "authorization; NOT derived from parser output)"
)

FI_PILOT_MANIFEST_SCOPE_ID = "fi-pilot:1021-2000->283-1995-s2:draft-v0"


def pilot_source_instruction_units() -> tuple[SourceInstructionUnit, ...]:
    """The DRAFT source-instruction occurrences of ``1021/2000`` targeting
    ``283/1995`` §2, authored from the amending act's SOURCE structure.

    The amending act is deliberately simple (a one-section replacement): its
    enacting formula carries a single ``muutetaan … 2 §`` instruction against the
    target work. That is ONE ``text_span`` source-instruction occurrence. Its
    entry-into-force provision is a provision of the amending act itself, not an
    instruction against ``283/1995``, so it is out of this manifest's declared
    universe (scope = "instructions of ``1021/2000`` targeting ``283/1995``").
    """
    amend_section_2 = SourceInstructionUnit(
        source_unit_id=_PILOT_SOURCE_UNIT_ID,
        # A structured locator/span key into the enacting formula — a structural
        # selector, never a parser ordinal.
        source_locator=(
            "johtolause/instruction[verb=muutetaan]"
            f"/target[work={FI_PILOT_TARGET_WORK};section={FI_PILOT_TARGET_SECTION}]"
        ),
        instruction_unit_kind="text_span",
    )
    return (amend_section_2,)


def build_fi_pilot_scope_manifest() -> PilotScopeManifest:
    """Assemble the FI pilot DRAFT scope manifest with honest pre-D2 statuses.

    Every axis except ``enumeration_status`` is at its conservative default: this
    lane is upstream of extraction, candidate population, dossier assembly,
    verification, grant, execution and publication, so claiming anything further
    would overstate. The result reconciles (declared universe == rows) but that
    is only "reconciled relative to this DRAFT curated slice", never coverage.
    """
    universe = ScopeUniverse(
        # A deliberately curated one-act DRAFT slice — not a crawl, not a signed
        # enumeration, so closed_world_claim MUST be false.
        universe_kind="curated_slice",
        enumeration_source_refs=(_PILOT_DECLARATION_REF,),
        enumeration_policy_id="lawvm.fi.pilot.curated_slice.draft.v0",
        closed_world_claim=False,
    )
    occurrences = tuple(
        SourceInstructionOccurrence(
            unit=unit,
            # Honest pre-D2 state: enumerated only. All other axes at the
            # conservative default (unknown / not_started / not_populated /
            # absent / unverified / not_granted / not_executed / unpublished /
            # not_reliable).
            instruction_status=SourceInstructionStatus(enumeration_status="enumerated"),
        )
        for unit in pilot_source_instruction_units()
    )
    return build_pilot_scope_manifest(
        manifest_scope_id=FI_PILOT_MANIFEST_SCOPE_ID,
        jurisdiction="fi",
        universe=universe,
        occurrences=occurrences,
        declaration_ref=_PILOT_DECLARATION_REF,
        is_draft=True,
    )
