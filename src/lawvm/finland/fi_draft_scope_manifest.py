"""FI pilot DRAFT scope manifest — amending act ``1021/2000`` targeting
``283/1995`` section 2 (Pro §6, adjudication ``sol_adjudication_2026-07-17.pro.md``;
reworked for sol review ).

**REVERSIBLE / EVIDENCE-ONLY / OFF THE AUTHORITY WAIST / DRAFT / NON-DENOMINATOR.**
This module mints no authority, freezes no schema (the v0 schema names are RC0 —
non-stable-until-owner-ratified), and emits no outward certificate. It is a
hand-authored DRAFT enumeration of the source-instruction occurrences of the FI
pilot amending act, expressed with the jurisdiction-neutral carriers in
:mod:`lawvm.core.source_instruction_scope`.

Three disciplines are load-bearing here:

1. **Source-owned identity (Pro §6).** The occurrence id derives from the SOURCE
   unit id + a TYPED source-addressed locator + the instruction-unit kind — NOT
   from parser output. Re-running the parser cannot renumber this population.

2. **Provisional-basis honesty (SOL-P0-P2-01).** ``source_identity_basis`` is
   ``provisional_draft_handle``: the FI ``source_unit_id`` is a draft structural
   handle (``fi/1021/2000#enacting-provision``) that WILL change when the
   canonical ``SourceUnit`` / ``SourceBundleVersion`` identity lands. The basis is
   DESCRIPTIVE only — it is not what blocks denominator standing.

3. **Fail-closed, NO denominator standing (SOL-P0-P2-01/03).** This manifest is
   built with ``build_self_declared_draft_manifest`` and supplies NEITHER proof
   carrier (:class:`~lawvm.core.source_instruction_scope.CanonicalSourceUnitBinding`,
   :class:`~lawvm.core.source_instruction_scope.IndependentEnumerationCommitment`),
   which are unsatisfiable until the upstream ``SourceUnit`` /
   ``SourceBundleVersion`` lands. So its single
   :meth:`~lawvm.core.source_instruction_scope.PilotScopeManifest.denominator_result`
   is ``not_a_reliance_denominator`` and
   :func:`~lawvm.core.source_instruction_scope.assert_reliance_denominator` rejects
   it. It reconciles relative to this DRAFT curated slice, never coverage or "% of
   law"..

4. **Honest pre-D2 status (AGENTS.md §0).** Every axis except
   ``enumeration_status`` sits at its conservative default; nothing is extracted,
   verified, granted, executed, published, or relied-upon yet.
"""
from lawvm.core.source_instruction_scope import (
    PilotScopeManifest,
    ScopeUniverse,
    SourceInstructionLocator,
    SourceInstructionOccurrence,
    SourceInstructionStatus,
    SourceInstructionUnit,
    build_self_declared_draft_manifest,
)

# The pilot's target + amending work (task scope). Work ids follow the repo's
# ``fi/<number>/<year>`` convention.
FI_DRAFT_AMENDING_WORK = "fi/1021/2000"
FI_DRAFT_TARGET_WORK = "fi/283/1995"
FI_DRAFT_TARGET_SECTION = "2"

# The SOURCE unit id is the amending act's enacting-provision source unit — a
# document/source-bundle-owned identity, NOT a parser artifact id. It is a
# PROVISIONAL DRAFT HANDLE: when the SourceBundleVersion lane pins the actual
# artifact bytes it will supply the canonical (``sha256:``) source_unit_id, which
# WILL change every occurrence_id here. Hence source_identity_basis below is
# ``provisional_draft_handle`` and this manifest can never be a reliance
# denominator (SOL-P0-01b).
_PILOT_SOURCE_UNIT_ID = f"{FI_DRAFT_AMENDING_WORK}#enacting-provision"
_PILOT_SOURCE_IDENTITY_BASIS = "provisional_draft_handle"

# The declaration provenance: WHERE this DRAFT enumeration comes from. It is a
# hand-authored structural reading of the amending act's enacting formula
# (johtolause) targeting §2 of the target work — explicitly NOT a parser output.
_PILOT_DECLARATION_REF = (
    "draft:structural-reading:1021-2000-johtolause:targets:283-1995-2 "
    "(hand-authored source-structure enumeration; pending SourceBundleVersion "
    "authorization; NOT derived from parser output)"
)

FI_DRAFT_MANIFEST_SCOPE_ID = "fi-pilot:1021-2000->283-1995-s2:draft-v0"

# The segmentation policy the enacting-formula clause ordinal is counted under
# (SOL-P0-P2-02). "The Nth clause" is meaningless without naming the policy that
# segmented the johtolause into clauses; a re-segmentation under a different policy
# yields a different id (never silent inheritance). This is a DRAFT hand-authored
# policy, pinned so combined-vs-split cannot collide.
_PILOT_SEGMENTATION_POLICY_ID = "lawvm.fi.johtolause.clause_segmentation.draft"
_PILOT_SEGMENTATION_POLICY_VERSION = "v0"

def draft_source_instruction_units() -> tuple[SourceInstructionUnit, ...]:
    """The DRAFT source-instruction occurrences of ``1021/2000`` targeting
    ``283/1995`` §2, authored from the amending act's SOURCE structure.

    The amending act is deliberately simple (a one-section replacement): its
    enacting formula carries a single ``muutetaan … 2 §`` instruction against the
    target work. That is ONE ``text_span`` source-instruction occurrence. Its
    locator is TYPED and source-addressed: container ``johtolause``, target work
    + section, and a within-container clause ordinal (the 1st clause of the
    enacting formula — a SOURCE coordinate, never a parser action/verb). The
    entry-into-force provision is a provision of the amending act itself, not an
    instruction against ``283/1995``, so it is out of this manifest's declared
    universe.
    """
    amend_section_2 = SourceInstructionUnit(
        source_identity_basis=_PILOT_SOURCE_IDENTITY_BASIS,
        source_unit_id=_PILOT_SOURCE_UNIT_ID,
        locator=SourceInstructionLocator(
            container="johtolause",
            target_work=FI_DRAFT_TARGET_WORK,
            target_path=(("section", FI_DRAFT_TARGET_SECTION),),
            # The 1st instruction clause within the enacting formula — a SOURCE
            # coordinate (the Nth clause as it appears in the source), NOT a
            # parser candidate ordinal or an action classification. The ordinal
            # binds the segmentation policy it was counted under (SOL-P0-P2-02).
            discriminator_kind="container_ordinal",
            container_ordinal=1,
            segmentation_policy_id=_PILOT_SEGMENTATION_POLICY_ID,
            segmentation_policy_version=_PILOT_SEGMENTATION_POLICY_VERSION,
        ),
        instruction_unit_kind="text_span",
    )
    return (amend_section_2,)


def build_fi_draft_scope_manifest() -> PilotScopeManifest:
    """Assemble the FI pilot DRAFT scope manifest with honest pre-D2 statuses.

    Built via ``build_self_declared_draft_manifest`` with NO proof carriers, so its
    single ``denominator_result`` is ``not_a_reliance_denominator`` (fail-closed:
    the ``CanonicalSourceUnitBinding`` / ``IndependentEnumerationCommitment`` proofs
    are unsatisfiable until the upstream ``SourceUnit`` lands). The result
    reconciles (declared universe == rows) but that is only "reconciled relative to
    this DRAFT curated slice", never coverage or a reliance denominator.
    """
    universe = ScopeUniverse(
        universe_kind="curated_slice",
        enumeration_source_refs=(_PILOT_DECLARATION_REF,),
        enumeration_policy_id="lawvm.fi.pilot.curated_slice.draft.v0",
        closed_world_claim=False,
    )
    occurrences = tuple(
        SourceInstructionOccurrence(
            unit=unit,
            instruction_status=SourceInstructionStatus(enumeration_status="enumerated"),
        )
        for unit in draft_source_instruction_units()
    )
    return build_self_declared_draft_manifest(
        manifest_scope_id=FI_DRAFT_MANIFEST_SCOPE_ID,
        jurisdiction="fi",
        universe=universe,
        occurrences=occurrences,
        declaration_ref=_PILOT_DECLARATION_REF,
    )
