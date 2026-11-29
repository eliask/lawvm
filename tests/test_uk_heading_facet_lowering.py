"""UK heading-facet container-scoped full-replacement lowering.

These tests pin the explicit-heading lowerable subset:

    For the heading to Part 1 substitute "X".

The effect-feed row names a heading-only facet target (``Pt. 1 heading``);
the affecting source instruction explicitly quotes the replacement and names
the heading container. Lowering must emit a single TEXT_ALL heading-facet
text patch addressed at ``FacetKind.HEADING`` — never a body mutation.

Negative tests pin the must-stay-manual neighbours: deictic sidenote inserts
with no quoted heading anchor, and parenthetical "the title of which becomes"
notes carried inside a body-amendment instruction.
"""
from dataclasses import replace
from lxml import etree as ET

import pytest

from lawvm.corpus_store import resolve_farchive_path
from lawvm.core.ir import IRNode, IRStatute, LegalAddress
from lawvm.core.semantic_types import FacetKind, IRNodeKind
from lawvm.core.timeline_addresses import legal_address_identity_token
from lawvm.uk_legislation.effects import UKEffectRecord
from lawvm.uk_legislation.heading_facets import (
    UK_CROSSHEADING_STRUCTURAL_INSERT_RULE_ID,
    UK_CROSSHEADING_STRUCTURAL_HEADING_SIBLING_RECOVERY_RULE_ID,
    UK_CROSSHEADING_INLINE_INSERT_TEXT_PATCH_RULE,
    _crossheading_inline_insert_fragment,
    _crossheading_structural_insert_fragment,
    _heading_facet_full_replacement_fragment,
    _is_heading_facet_word_patch_supported,
)
from lawvm.uk_legislation.uk_amendment_replay import (
    UKReplayExecutor,
    compile_effect_to_ir_ops,
    replay_uk_ops,
)
from lawvm.uk_legislation.effect_source_selection import select_source_for_effect
from lawvm.uk_legislation.effects import load_effects_for_statute_from_archive
from lawvm.uk_legislation.effect_crossheading_prelude import (
    refine_crossheading_or_heading_facet_target,
)
from lawvm.uk_legislation.source_context import evict_source_root_caches
from lawvm.uk_legislation.xml_helpers import _text_content

_LEG_NS = "http://www.legislation.gov.uk/namespaces/legislation"
_UK_ARCHIVE = resolve_farchive_path("uk_legislation.farchive", explicit_env="LAWVM_UK_LEGISLATION_FARCHIVE_DB")[0]
_DB_PATH = _UK_ARCHIVE

def _heading_substitute_effect(
    text: str, *, provisions: str, effect_type: str = "substituted"
) -> tuple[UKEffectRecord, ET._Element]:
    extracted_el = ET.fromstring(
        f"""
        <P3 xmlns="{_LEG_NS}" id="schedule-8-paragraph-2">
          <Pnumber>2</Pnumber>
          <Text>{text}</Text>
        </P3>
        """
    )
    effect = UKEffectRecord(
        effect_id="uk_test_heading_to_container_substitute",
        effect_type=effect_type,
        applied=True,
        requires_applied=False,
        modified="2009-10-31",
        affected_uri="/id/ukpga/1968/20",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="1968",
        affected_number="20",
        affected_provisions=provisions,
        affecting_uri="/id/ukpga/2006/52",
        affecting_class="UnitedKingdomPublicGeneralAct",
        affecting_year="2006",
        affecting_number="52",
        affecting_provisions="Sch. 8 para. 2",
        affecting_title="Armed Forces Act 2006",
        in_force_dates=[{"date": "2009-10-31", "prospective": "false"}],
    )
    return effect, extracted_el

# --------------------------------------------------------------------------
# Fragment-level recognizer assertions (witness + synthetic positives)
# --------------------------------------------------------------------------

def test_heading_to_part_substitute_fragment_recognized() -> None:
    """Witness ukpga/1968/20 (affected by ukpga/2006/52 Sch. 8)."""
    for raw, expected in [
        (
            '2 For the heading to Part 1 substitute " THE COURT MARTIAL APPEAL COURT " .',
            "THE COURT MARTIAL APPEAL COURT",
        ),
        (
            '6 For the heading to Part 2 substitute " APPEALS FROM THE COURT MARTIAL " .',
            "APPEALS FROM THE COURT MARTIAL",
        ),
        (
            "41 For the heading to Part 3 substitute "
            '" APPEAL FROM COURT MARTIAL APPEAL COURT TO SUPREME COURT " .',
            "APPEAL FROM COURT MARTIAL APPEAL COURT TO SUPREME COURT",
        ),
    ]:
        fragment = _heading_facet_full_replacement_fragment(raw)
        assert fragment is not None, raw
        assert fragment["original"] == "TEXT_ALL"
        assert fragment["replacement"] == expected
        assert fragment["rule_id"] == "uk_effect_heading_facet_full_replacement_text_patch"

def test_heading_to_that_section_substitute_comma_is_recognized() -> None:
    """CLML's comma after ``that section`` is punctuation, not a new family."""
    fragment = _heading_facet_full_replacement_fragment(
        '2 For the heading to that section, substitute '
        '“ Administrative reduction in rank or rate ” .'
    )
    assert fragment is not None
    assert fragment["original"] == "TEXT_ALL"
    assert fragment["replacement"] == "Administrative reduction in rank or rate"

def test_heading_to_chapter_and_schedule_substitute_fragment_recognized() -> None:
    """Synthetic positives: the container-scoped form generalizes past Part."""
    for raw, expected in [
        ('For the heading to Chapter 5 substitute " New Chapter Title ".', "New Chapter Title"),
        ('For the heading to the Schedule 2 substitute " New Schedule Title ".', "New Schedule Title"),
        ('For the title to section 7 substitute " New Section Title ".', "New Section Title"),
    ]:
        fragment = _heading_facet_full_replacement_fragment(raw)
        assert fragment is not None, raw
        assert fragment["replacement"] == expected

def test_existing_crossheading_inline_insert_fragment_is_bounded() -> None:
    positives = [
        (
            'a in the heading, at the end insert " or tribunal determination of partnership dispute ";',
            "TEXT_FROM__TO_END",
            "or tribunal determination of partnership dispute",
        ),
        (
            'In the italic cross-heading before section 12A, at the beginning insert "UK Economic Interest Groupings and".',
            "TEXT_BEGINNING",
            "UK Economic Interest Groupings and",
        ),
        (
            'In the italic heading before section 218, after “revocation” insert “, termination” .',
            "revocation",
            "revocation, termination",
        ),
        (
            'In the italic heading before paragraph 42, at the end insert “: electronic compliance monitoring requirement” .',
            "TEXT_FROM__TO_END",
            ": electronic compliance monitoring requirement",
        ),
    ]
    for text, original, replacement in positives:
        fragment = _crossheading_inline_insert_fragment(text)
        assert fragment is not None
        assert fragment["rule_id"] == UK_CROSSHEADING_INLINE_INSERT_TEXT_PATCH_RULE
        assert fragment["original"] == original
        assert fragment["replacement"] == replacement

    # A structural wrapper insertion and an inline heading instruction without
    # an explicit existing-heading context are not text-facet witnesses.
    assert _crossheading_inline_insert_fragment(
        'Immediately before section 59G insert— "Managed payment plans".'
    ) is None
    assert _crossheading_inline_insert_fragment(
        'before section 221 insert the heading "Payments".'
    ) is None

def test_structural_crossheading_insert_fragment_is_source_owned() -> None:
    fragment = _crossheading_structural_insert_fragment(
        '3 Immediately before section 59G insert— “ Managed payment plans ” .'
    )
    assert fragment == {
        "target_kind": "section",
        "target_label": "59G",
        "title": "Managed payment plans",
        "rule_id": UK_CROSSHEADING_STRUCTURAL_INSERT_RULE_ID,
        "placement": "before_named_target",
    }
    assert _crossheading_structural_insert_fragment(
        'Immediately before section 59G insert— "Managed payment plans".'
    ) == fragment
    assert _crossheading_structural_insert_fragment(
        'Before section 59G insert— “Managed payment plans”.'
    ) == fragment
    assert _crossheading_structural_insert_fragment(
        'Before section 59G, insert as an italic heading, “Managed payment plans”.'
    ) == fragment
    # A heading noun without either the source dash or the explicit italic
    # heading production remains outside this bounded recognizer.
    assert _crossheading_structural_insert_fragment(
        'Before section 59G insert the heading “Managed payment plans”.'
    ) is None

# --------------------------------------------------------------------------
# Op-level lowering: heading-only TEXT_ALL patch, no body mutation
# --------------------------------------------------------------------------

def test_compile_heading_to_part_substitute_lowers_to_heading_facet_replacement() -> None:
    effect, extracted_el = _heading_substitute_effect(
        '2 For the heading to Part 1 substitute " THE COURT MARTIAL APPEAL COURT " .',
        provisions="Pt. 1 heading",
    )
    lowering_rejections: list[dict[str, object]] = []
    ops = compile_effect_to_ir_ops(
        effect, extracted_el, sequence=0, lowering_rejections_out=lowering_rejections
    )

    assert len(ops) == 1
    op = ops[0]
    assert op.target == LegalAddress(path=(("part", "1"),), special=FacetKind.HEADING)
    assert op.text_patch is not None
    assert op.text_patch.selector.match_text == "TEXT_ALL"
    assert op.text_patch.replacement == "THE COURT MARTIAL APPEAL COURT"
    assert any(
        record["rule_id"] == "uk_effect_heading_facet_full_replacement_lowered"
        for record in lowering_rejections
    )
    # The heading-only-ref rejection must NOT fire: the source proves the facet.
    assert not any(
        record["rule_id"] == "uk_effect_heading_only_ref_rejected"
        for record in lowering_rejections
    )

def test_heading_facet_refinement_preserves_root_and_duplicate_path_ordinal() -> None:
    """Facet refinement changes only the facet, never address ownership.

    UK schedules can carry duplicate labels.  A heading-only refinement must
    retain both the explicit compartment root and the ordinal witness so replay
    cannot silently fall back to the first body/schedule match.
    """
    effect, extracted_el = _heading_substitute_effect(
        'For the heading to Part 1 substitute " X ".',
        provisions="Sch. 1 para. 1 heading",
    )
    target = LegalAddress(
        path=(("schedule", "1"), ("paragraph", "1")),
        ordinals=((1, 2),),
        root="supplements",
    )
    observations: list[dict[str, object]] = []
    refined = refine_crossheading_or_heading_facet_target(
        effect=effect,
        t_str="Sch. 1 para. 1 heading",
        target=target,
        heading_facet_target=False,
        crossheading_replacement_text="X",
        crossheading_replacement_observation_rule_id=None,
        crossheading_replacement_reason_code=None,
        crossheading_replacement_reason=None,
        crossheading_text_patch_fragment=None,
        extracted_el=extracted_el,
        source_root=None,
        extracted_text=extracted_el.findtext(f"{{{_LEG_NS}}}Text"),
        lowering_rejections_out=observations,
    )
    assert refined == LegalAddress(
        path=(("schedule", "1"), ("paragraph", "1")),
        special=FacetKind.HEADING,
        ordinals=((1, 2),),
        root="supplements",
    )
    assert observations[0]["target"] == legal_address_identity_token(refined)

def test_compiled_schedule_heading_facet_keeps_supplements_root() -> None:
    effect, extracted_el = _heading_substitute_effect(
        'For the heading to Part 1 substitute " X ".',
        provisions="Sch. 1 para. 1 heading",
    )
    lowering_rejections: list[dict[str, object]] = []
    ops = compile_effect_to_ir_ops(
        effect, extracted_el, sequence=0, lowering_rejections_out=lowering_rejections
    )
    assert len(ops) == 1
    assert ops[0].target.root == "supplements"
    assert ops[0].target.special is FacetKind.HEADING
    assert not [row for row in lowering_rejections if row.get("blocking")]

def _crossheading_inline_insert_effect(
    text: str,
    *,
    effect_id: str,
    provisions: str = "s. 12A cross-heading",
    effect_type: str = "words inserted",
) -> tuple[UKEffectRecord, ET._Element]:
    extracted_el = ET.fromstring(
        f"""
        <P2 xmlns="{_LEG_NS}" id="regulation-2-2">
          <Pnumber>2</Pnumber>
          <Text>{text}</Text>
        </P2>
        """
    )
    effect = UKEffectRecord(
        effect_id=effect_id,
        effect_type=effect_type,
        applied=True,
        requires_applied=True,
        modified="2020-12-31",
        affected_uri="/id/ukpga/2000/1",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="2000",
        affected_number="1",
        affected_provisions=provisions,
        affecting_uri="/id/uksi/2019/689",
        affecting_class="UnitedKingdomStatutoryInstrument",
        affecting_year="2019",
        affecting_number="689",
        affecting_provisions="reg. 2(2)",
        affecting_title="Test instrument",
        in_force_dates=[{"date": "2020-12-31", "prospective": "false"}],
    )
    return effect, extracted_el

def test_existing_crossheading_inline_insert_replays_only_heading_carrier() -> None:
    for text, expected in [
        (
            'In the italic cross-heading before section 12A, at the beginning insert "UK Economic Interest Groupings and".',
            "UK Economic Interest Groupings and Existing heading.",
        ),
        (
            'In the cross-heading, at the end insert "and disputes".',
            "Existing heading. and disputes",
        ),
    ]:
        effect, extracted_el = _crossheading_inline_insert_effect(
            text, effect_id="uk_test_crossheading_inline_insert_replay"
        )
        lowering_rejections: list[dict[str, object]] = []
        ops = compile_effect_to_ir_ops(
            effect, extracted_el, sequence=0, lowering_rejections_out=lowering_rejections
        )
        assert len(ops) == 1
        assert ops[0].target == LegalAddress(
            path=(("section", "12a"),), special=FacetKind.HEADING
        )
        assert not [row for row in lowering_rejections if row.get("blocking")]

        heading = IRNode(kind=IRNodeKind.HEADING, label=None, text="Existing heading.")
        statute = IRStatute(
            statute_id="ukpga/2000/1",
            title="Test Act",
            body=IRNode(
                kind=IRNodeKind.BODY,
                label=None,
                text="",
                children=(
                    IRNode(
                        kind=IRNodeKind.SECTION,
                        label="12a",
                        text="",
                        children=(heading,),
                    ),
                ),
            ),
            supplements=(),
        )
        adjudications = []
        executor = UKReplayExecutor(statute, adjudications_out=adjudications)
        executor.apply_op(ops[0])
        section = executor.statute.body.children[0]
        assert section.children[0].text == expected
        assert not [row for row in adjudications if row.blocking]

def test_existing_crossheading_inline_insert_does_not_widen_to_body_target() -> None:
    effect, extracted_el = _crossheading_inline_insert_effect(
        'In the italic cross-heading before section 12A, at the beginning insert "UK Economic Interest Groupings and".',
        effect_id="uk_test_crossheading_inline_insert_body_mismatch",
    )
    effect = replace(effect, affected_provisions="s. 12A")
    lowering_rejections: list[dict[str, object]] = []
    assert compile_effect_to_ir_ops(
        effect, extracted_el, sequence=0, lowering_rejections_out=lowering_rejections
    ) == []
    assert any(
        row.get("rule_id") == "uk_effect_crossheading_source_target_mismatch_rejected"
        and row.get("blocking")
        for row in lowering_rejections
    )

@pytest.mark.skipif(not _DB_PATH.exists(), reason="UK farchive is not available")
def test_real_crossheading_inline_inserts_lower_and_structural_insert_stays_frontier() -> None:
    from farchive import Farchive

    expected = {
        "key-291313483a3e2f2e3c3da431d8b4b167": "text_patch",
        "key-9c0baa659a8d3ef91f9a21ed2d18e642": "text_patch",
        "key-512d20b5bad3b69628249202d254dde1": "structural",
    }
    with Farchive(str(_DB_PATH), readonly=True) as archive:
        effects = {
            effect.effect_id: effect
            for effect in load_effects_for_statute_from_archive("ukpga/1970/9", archive)
        }
        for effect_id, disposition in expected.items():
            effect = effects[effect_id]
            selection = select_source_for_effect(
                effect=effect,
                archive=archive,
                applicability_mode="effective_date_plus_feed_applied",
                extraction_cache={},
                enacted_extraction_cache={},
                effect_diagnostics_out=[],
            )
            try:
                lowering_rejections: list[dict[str, object]] = []
                ops = compile_effect_to_ir_ops(
                    effect,
                    selection.extracted_el,
                    source_root=selection.source_context.root,
                    lowering_rejections_out=lowering_rejections,
                    allow_payload_identity_synthesis=False,
                )
                if disposition == "text_patch":
                    assert len(ops) == 1
                    assert str(ops[0].action) == "text_patch"
                    assert ops[0].target.special is FacetKind.HEADING
                    assert not [row for row in lowering_rejections if row.get("blocking")]
                else:
                    assert len(ops) == 1
                    op = ops[0]
                    assert op.target == LegalAddress(path=(("section", "59g"),))
                    assert op.payload is not None
                    assert op.payload.kind is IRNodeKind.CROSSHEADING
                    assert op.payload.text == "Managed payment plans"
                    assert op.payload.attrs["source_rule_id"] == (
                        UK_CROSSHEADING_STRUCTURAL_INSERT_RULE_ID
                    )
                    assert op.payload.attrs["identity_key"] == (
                        "crossheading-before-section-59g"
                    )
                    assert not [row for row in lowering_rejections if row.get("blocking")]
            finally:
                evict_source_root_caches(selection.source_context.root)

@pytest.mark.skipif(not _DB_PATH.exists(), reason="UK farchive is not available")
def test_real_2006_52_heading_to_that_section_comma_lowers() -> None:
    """Archive witness: Armed Forces Act 2011 s.19(2) changes s.332's heading."""
    from farchive import Farchive

    effect_id = "key-7bea8f382e147b299a208912598794f8"
    with Farchive(str(_DB_PATH), readonly=True) as archive:
        effect = next(
            effect
            for effect in load_effects_for_statute_from_archive("ukpga/2006/52", archive)
            if effect.effect_id == effect_id
        )
        selection = select_source_for_effect(
            effect=effect,
            archive=archive,
            applicability_mode="effective_date_plus_feed_applied",
            extraction_cache={},
            enacted_extraction_cache={},
            effect_diagnostics_out=[],
        )
        try:
            lowering_rejections: list[dict[str, object]] = []
            ops = compile_effect_to_ir_ops(
                effect,
                selection.extracted_el,
                source_root=selection.source_context.root,
                lowering_rejections_out=lowering_rejections,
                allow_payload_identity_synthesis=False,
            )
            assert len(ops) == 1
            assert ops[0].target == LegalAddress(
                path=(("section", "332"),), special=FacetKind.HEADING
            )
            assert ops[0].text_patch is not None
            assert ops[0].text_patch.selector.match_text == "TEXT_ALL"
            assert ops[0].text_patch.replacement == (
                "Administrative reduction in rank or rate"
            )
            assert not [row for row in lowering_rejections if row.get("blocking")]
        finally:
            evict_source_root_caches(selection.source_context.root)

@pytest.mark.skipif(not _DB_PATH.exists(), reason="UK farchive is not available")
def test_real_2020_17_crossheading_insert_variants_lower_from_source() -> None:
    """The 2020/17 source rows exercise both bounded cross-heading forms."""
    from farchive import Farchive

    expected = {
        "key-a1dfdd5cc5ad526653d70a529faefa17": "text_patch",
        "key-0ed5a2d910ef5316dea34e8a9118a315": "text_patch",
        "key-4d3b87b804200f9eda5f693dfeb6bb85": "text_patch",
        "key-2f5ebb04d2b4b50540c4634a81d5d529": "structural",
    }
    with Farchive(str(_DB_PATH), readonly=True) as archive:
        effects = {
            effect.effect_id: effect
            for effect in load_effects_for_statute_from_archive("ukpga/2020/17", archive)
        }
        for effect_id, disposition in expected.items():
            effect = effects[effect_id]
            selection = select_source_for_effect(
                effect=effect,
                archive=archive,
                applicability_mode="effective_date_plus_feed_applied",
                extraction_cache={},
                enacted_extraction_cache={},
                effect_diagnostics_out=[],
            )
            try:
                lowering_rejections: list[dict[str, object]] = []
                ops = compile_effect_to_ir_ops(
                    effect,
                    selection.extracted_el,
                    source_root=selection.source_context.root,
                    lowering_rejections_out=lowering_rejections,
                    allow_payload_identity_synthesis=False,
                )
                assert not [row for row in lowering_rejections if row.get("blocking")]
                assert len(ops) == 1
                op = ops[0]
                if disposition == "text_patch":
                    assert str(op.action) == "text_patch"
                    assert op.target.special is FacetKind.HEADING
                    assert op.text_patch is not None
                else:
                    assert op.target == LegalAddress(path=(("section", "253"),))
                    assert op.payload is not None
                    assert op.payload.kind is IRNodeKind.CROSSHEADING
                    assert op.payload.attrs["source_rule_id"] == (
                        UK_CROSSHEADING_STRUCTURAL_INSERT_RULE_ID
                    )
                    assert op.payload.attrs["identity_key"] == (
                        "crossheading-before-section-253"
                    )
            finally:
                evict_source_root_caches(selection.source_context.root)

def test_structural_crossheading_insert_replays_before_named_target() -> None:
    effect, extracted_el = _crossheading_inline_insert_effect(
        '3 Immediately before section 59G insert— “ Managed payment plans ” .',
        effect_id="uk_test_crossheading_structural_insert",
        provisions="s. 59G cross-heading",
        effect_type="inserted",
    )
    lowering_rejections: list[dict[str, object]] = []
    ops = compile_effect_to_ir_ops(
        effect,
        extracted_el,
        sequence=0,
        lowering_rejections_out=lowering_rejections,
    )
    assert len(ops) == 1
    op = ops[0]
    assert op.target == LegalAddress(path=(("section", "59g"),))
    assert op.payload is not None
    assert op.payload.kind is IRNodeKind.CROSSHEADING
    assert not [row for row in lowering_rejections if row.get("blocking")]

    target = IRNode(kind=IRNodeKind.SECTION, label="59g", text="59G body")
    sibling = IRNode(kind=IRNodeKind.SECTION, label="59h", text="59H body")
    group = IRNode(kind=IRNodeKind.P1GROUP, label=None, text="", children=(target, sibling))
    statute = IRStatute(
        statute_id="ukpga/1970/9",
        title="Test Act",
        body=IRNode(kind=IRNodeKind.BODY, label=None, text="", children=(group,)),
        supplements=(),
    )
    adjudications = []
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)
    executor.apply_op(op)
    replayed_crossheading = executor.statute.body.children[0]
    assert replayed_crossheading.kind is IRNodeKind.CROSSHEADING
    assert replayed_crossheading.text == "Managed payment plans"
    replayed_group = executor.statute.body.children[1]
    assert replayed_group.kind is IRNodeKind.P1GROUP
    assert [child.kind for child in replayed_group.children] == [
        IRNodeKind.SECTION,
        IRNodeKind.SECTION,
    ]
    assert replayed_group.children[0].label == "59g"
    assert replayed_group.children[0].text == "59G body"
    resolved = next(
        row
        for row in adjudications
        if row.kind == "uk_replay_crossheading_structural_insert_resolved"
    )
    assert resolved.blocking is False
    assert resolved.detail["identity_crosswalk"]["target_address"] == "section:59g"
    assert resolved.detail["migration_evidence"]["status"] == (
        "no_migration_required_target_identity_preserved"
    )
    assert resolved.detail["placement_recovery"]["rule_id"] == (
        "uk_replay_crossheading_structural_wrapper_parent_recovered"
    )

def test_structural_crossheading_before_anchor_patch_rewrites_sibling_not_section_heading() -> None:
    structural_effect, structural_source = _crossheading_inline_insert_effect(
        'Immediately before section 252A insert— “Special custodial sentence for terrorist offenders”.',
        effect_id="uk_test_crossheading_structural_heading_sibling",
        provisions="s. 252A cross-heading",
    )
    structural_ops = compile_effect_to_ir_ops(
        structural_effect,
        structural_source,
        sequence=0,
        lowering_rejections_out=[],
    )
    assert len(structural_ops) == 1
    heading_effect, heading_source = _heading_substitute_effect(
        '2 In the italic heading before section 252A, for “terrorist” substitute “certain” .',
        provisions="s. 252A cross-heading",
    )
    heading_ops = compile_effect_to_ir_ops(
        heading_effect,
        heading_source,
        sequence=1,
        lowering_rejections_out=[],
    )
    assert len(heading_ops) == 1
    heading_op = heading_ops[0]
    assert heading_op.target == LegalAddress(
        path=(("section", "252a"),),
        special=FacetKind.HEADING,
    )
    assert "text_rewrite_rule:uk_effect_crossheading_before_anchor_text_patch" in (
        heading_op.provenance_tags
    )

    section_heading = IRNode(
        kind=IRNodeKind.HEADING,
        text="Required special sentence for terrorist offenders",
    )
    section = IRNode(
        kind=IRNodeKind.SECTION,
        label="252a",
        children=(section_heading,),
    )
    group = IRNode(kind=IRNodeKind.P1GROUP, children=(section,))
    chapter = IRNode(kind=IRNodeKind.CHAPTER, label="2", children=(group,))
    statute = IRStatute(
        statute_id="ukpga/2020/17",
        title="Test Act",
        body=IRNode(kind=IRNodeKind.BODY, children=(chapter,)),
        supplements=(),
    )
    adjudications: list = []
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)
    executor.apply_op(structural_ops[0])
    executor.apply_op(heading_op)

    replayed_chapter = executor.statute.body.children[0]
    replayed_crossheading = replayed_chapter.children[0]
    replayed_section = replayed_chapter.children[1].children[0]
    assert replayed_crossheading.kind is IRNodeKind.CROSSHEADING
    assert replayed_crossheading.text == "Special custodial sentence for certain offenders"
    assert replayed_section.children[0].text == (
        "Required special sentence for terrorist offenders"
    )
    recovered = [
        row
        for row in adjudications
        if row.kind == UK_CROSSHEADING_STRUCTURAL_HEADING_SIBLING_RECOVERY_RULE_ID
    ]
    assert len(recovered) == 1
    assert recovered[0].blocking is False
    assert recovered[0].detail["placement_mode"] == (
        "immediately_preceding_structural_crossheading_sibling"
    )

def test_structural_crossheading_sibling_recovery_does_not_cross_target_labels() -> None:
    structural_effect, structural_source = _crossheading_inline_insert_effect(
        'Immediately before section 252B insert— “Heading for 252B”.',
        effect_id="uk_test_crossheading_structural_heading_sibling_mismatch",
        provisions="s. 252B cross-heading",
    )
    structural_ops = compile_effect_to_ir_ops(
        structural_effect,
        structural_source,
        sequence=0,
        lowering_rejections_out=[],
    )
    heading_effect, heading_source = _heading_substitute_effect(
        'In the italic heading before section 252A, for “terrorist” substitute “certain” .',
        provisions="s. 252A cross-heading",
    )
    heading_ops = compile_effect_to_ir_ops(
        heading_effect,
        heading_source,
        sequence=1,
        lowering_rejections_out=[],
    )
    section_a_heading = IRNode(
        kind=IRNodeKind.HEADING,
        text="Heading for terrorist 252A",
    )
    section_a = IRNode(
        kind=IRNodeKind.SECTION,
        label="252a",
        children=(section_a_heading,),
    )
    section_b = IRNode(kind=IRNodeKind.SECTION, label="252b", text="252B body")
    chapter = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="2",
        children=(
            IRNode(kind=IRNodeKind.P1GROUP, children=(section_a,)),
            IRNode(kind=IRNodeKind.P1GROUP, children=(section_b,)),
        ),
    )
    executor = UKReplayExecutor(
        IRStatute(
            statute_id="ukpga/2020/17",
            title="Test Act",
            body=IRNode(kind=IRNodeKind.BODY, children=(chapter,)),
            supplements=(),
        ),
        adjudications_out=[],
    )
    executor.apply_op(structural_ops[0])
    executor.apply_op(heading_ops[0])
    replayed_chapter = executor.statute.body.children[0]
    assert replayed_chapter.children[0].children[0].children[0].text == (
        "Heading for certain 252A"
    )
    assert replayed_chapter.children[1].text == "Heading for 252B"

@pytest.mark.parametrize(
    ("provisions", "affected_uri", "target_root", "target_label"),
    (
        ("s. 21 cross-heading", "/id/ukpga/2000/1/section/21", None, "21"),
        (
            "Sch. 6 section 4 cross-heading",
            "/id/ukpga/2000/1/schedule/6/section/4",
            "supplements",
            "4",
        ),
    ),
)
def test_standalone_pblock_crossheading_payload_uses_named_rooted_anchor(
    provisions: str,
    affected_uri: str,
    target_root: str | None,
    target_label: str,
) -> None:
    """A Pblock heading payload must not lower to the blocked ``crossheading:``.

    The source-owned effect target is the placement anchor. Keeping that anchor
    (including the schedules compartment) lets replay insert before the exact
    section and prevents a duplicate body/schedule label from being selected by
    fallback order.
    """
    extracted_el = ET.fromstring(
        f'<Pblock xmlns="{_LEG_NS}"><Title>New heading</Title></Pblock>'
    )
    effect = UKEffectRecord(
        effect_id=f"uk_test_pblock_crossheading_{target_label}",
        effect_type="inserted",
        applied=True,
        requires_applied=True,
        modified="2020-01-01",
        affected_uri=affected_uri,
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="2000",
        affected_number="1",
        affected_provisions=provisions,
        affecting_uri="/id/uksi/2020/1",
        affecting_class="UnitedKingdomStatutoryInstrument",
        affecting_year="2020",
        affecting_number="1",
        affecting_provisions="s. 1",
        affecting_title="Test instrument",
        in_force_dates=[{"date": "2020-01-01", "prospective": "false"}],
    )
    lowering_rejections: list[dict[str, object]] = []
    ops = compile_effect_to_ir_ops(
        effect,
        extracted_el,
        sequence=0,
        lowering_rejections_out=lowering_rejections,
    )

    expected_path = (
        (("schedule", "6"), ("section", target_label))
        if target_root == "supplements"
        else (("section", target_label),)
    )
    assert len(ops) == 1
    assert ops[0].target == LegalAddress(path=expected_path, root=target_root)
    assert ops[0].payload is not None
    assert ops[0].payload.kind is IRNodeKind.CROSSHEADING
    assert ops[0].payload.attrs["source_rule_id"] == UK_CROSSHEADING_STRUCTURAL_INSERT_RULE_ID
    assert not [row for row in lowering_rejections if row.get("blocking")]

    body = IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(kind=IRNodeKind.SECTION, label=target_label, text="body"),),
    )
    supplements = (
        (
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="6",
                children=(
                    IRNode(kind=IRNodeKind.SECTION, label=target_label, text="schedule"),
                ),
            ),
        )
        if target_root == "supplements"
        else ()
    )
    statute = IRStatute(
        statute_id="ukpga/2000/1",
        title="Test Act",
        body=body,
        supplements=supplements,
    )
    adjudications: list = []
    replayed = replay_uk_ops(
        statute,
        ops,
        adjudications_out=adjudications,
        allow_oracle_alignment=False,
    )
    if target_root == "supplements":
        assert [node.text for node in replayed.body.children] == ["body"]
        assert [node.text for node in replayed.supplements[0].children] == [
            "New heading",
            "schedule",
        ]
    else:
        assert [node.text for node in replayed.body.children] == ["New heading", "body"]
    resolved = next(
        row
        for row in adjudications
        if row.kind == "uk_replay_crossheading_structural_insert_resolved"
    )
    assert resolved.blocking is False

def test_standalone_pblock_crossheading_multi_target_without_matching_child_stays_residual() -> None:
    """A multi-target Pblock without an anchor witness must not guess a section."""
    extracted_el = ET.fromstring(
        f"""
        <BlockAmendment xmlns="{_LEG_NS}">
          <Pblock>
            <Title>Unbound heading</Title>
            <P1><Pnumber>A1D</Pnumber><Text>Section A1D.</Text></P1>
          </Pblock>
        </BlockAmendment>
        """
    )
    effect = UKEffectRecord(
        effect_id="uk_test_pblock_crossheading_unbound_multi_target",
        effect_type="inserted",
        applied=True,
        requires_applied=True,
        modified="2020-01-01",
        affected_uri="/id/ukpga/2000/1",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="2000",
        affected_number="1",
        affected_provisions="s. A1B A1C and cross-heading",
        affecting_uri="/id/uksi/2020/1",
        affecting_class="UnitedKingdomStatutoryInstrument",
        affecting_year="2020",
        affecting_number="1",
        affecting_provisions="s. 1",
        affecting_title="Test instrument",
        in_force_dates=[{"date": "2020-01-01", "prospective": "false"}],
    )
    observations: list[dict[str, object]] = []
    ops = compile_effect_to_ir_ops(
        effect,
        extracted_el,
        sequence=0,
        lowering_rejections_out=observations,
    )

    assert not any(
        op.payload is not None and op.payload.kind is IRNodeKind.CROSSHEADING
        for op in ops
    )
    assert not any(
        record.get("rule_id") == UK_CROSSHEADING_STRUCTURAL_INSERT_RULE_ID
        for record in observations
    )

# --------------------------------------------------------------------------
# Negative tests — must stay manual
# --------------------------------------------------------------------------

def test_deictic_sidenote_insert_stays_manual() -> None:
    """ukpga/1968/20: 'In the sidenote, at the end add "..."' has no quoted
    heading-substitution anchor and a deictic ('the sidenote') reference; it is
    not a full-replacement and must keep its heading-only-ref rejection."""
    text = '2 In the sidenote, at the end add " otherwise than after guilty plea " .'
    assert _heading_facet_full_replacement_fragment(text) is None

    effect, extracted_el = _heading_substitute_effect(
        text, provisions="s. 14 sidenote", effect_type="words added"
    )
    lowering_rejections: list[dict[str, object]] = []
    compile_effect_to_ir_ops(
        effect, extracted_el, sequence=0, lowering_rejections_out=lowering_rejections
    )
    # Not lowered as a full heading replacement.
    assert not any(
        record["rule_id"] == "uk_effect_heading_facet_full_replacement_lowered"
        for record in lowering_rejections
    )

def test_parenthetical_title_of_which_becomes_stays_manual() -> None:
    """ukpga/1990/8: '(the title of which becomes "X") is amended as follows'
    is a body-amendment instruction carrying a parenthetical title note; the
    heading change is inferred from a body-only source, not an explicit
    heading-facet substitution. It must stay manual."""
    text = (
        "1 Section 217 of TCPA 1990 (the title of which becomes "
        '"Appeal against a section 215 notice") is amended as follows.'
    )
    assert _heading_facet_full_replacement_fragment(text) is None
    assert _is_heading_facet_word_patch_supported("substituted", text) is False

def test_for_the_heading_without_substitute_stays_unmatched() -> None:
    """A heading reference with no 'substitute' action must not be coerced into
    a full replacement."""
    assert (
        _heading_facet_full_replacement_fragment(
            "For the heading to Part 1 of this Act, see the note below."
        )
        is None
    )

# --------------------------------------------------------------------------
# Cross-heading inserts: heading-only target must not become a body insert
# --------------------------------------------------------------------------

def test_crossheading_only_insert_without_pblock_payload_stays_residue() -> None:
    """ukpga/2003/1 + Finance Act 2013 Sch. 23 para. 4(b):
    'before section 221 insert the heading "Payments".'

    The effect feed names a cross-heading facet ('s. 221 cross-heading') and the
    source carries only inline heading text — no standalone cross-heading Pblock
    carrier. Lowering must NOT coerce the heading instruction into a body
    paragraph insert (which mis-resolves to an unrelated section and corrupts
    the tree); it must stay typed residue under a distinct rejection rule.
    """
    extracted_el = ET.fromstring(
        f"""
        <P3 xmlns="{_LEG_NS}" id="schedule-23-paragraph-4-b">
          <Pnumber>b</Pnumber>
          <Text>before section 221 insert the heading "Payments".</Text>
        </P3>
        """
    )
    effect = UKEffectRecord(
        effect_id="uk_test_crossheading_only_insert",
        effect_type="inserted",
        applied=True,
        requires_applied=True,
        modified="2013-07-17",
        affected_uri="/id/ukpga/2003/1",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="2003",
        affected_number="1",
        affected_provisions="s. 221 cross-heading",
        affecting_uri="/id/ukpga/2013/29",
        affecting_class="UnitedKingdomPublicGeneralAct",
        affecting_year="2013",
        affecting_number="29",
        affecting_provisions="Sch. 23 para. 4",
        affecting_title="Finance Act 2013",
        comments="",
        in_force_dates=[{"date": "2013-07-17", "prospective": "false"}],
    )
    lowering_rejections: list[dict[str, object]] = []
    ops = compile_effect_to_ir_ops(
        effect, extracted_el, sequence=0, lowering_rejections_out=lowering_rejections
    )

    assert ops == []
    assert any(
        record["rule_id"] == "uk_effect_crossheading_insert_rejected"
        for record in lowering_rejections
    )

def test_structural_insert_with_crossheading_carrier_still_lowers() -> None:
    """A combined 'structural provision AND its cross-heading' insert
    ('Sch. 6 para. 43A and cross-heading') carries a real Pblock/P1group payload
    and must still lower to a structural op — the cross-heading-only rejection
    must not fire on the combined form.
    """
    extracted_el = ET.fromstring(
        f"""
        <P1 xmlns="{_LEG_NS}">
          <Pnumber>1</Pnumber>
          <Text>After paragraph 43 insert-</Text>
          <BlockAmendment>
            <P1group>
              <Title>Electronic monitoring: general</Title>
              <P1 eId="schedule-6-paragraph-43A">
                <Pnumber>43A</Pnumber>
                <Text>Where a youth rehabilitation order imposes an electronic monitoring requirement.</Text>
              </P1>
            </P1group>
          </BlockAmendment>
        </P1>
        """
    )
    effect = UKEffectRecord(
        effect_id="uk_test_structural_plus_crossheading_insert",
        effect_type="inserted",
        applied=True,
        requires_applied=True,
        modified="2022-06-28",
        affected_uri="/id/ukpga/2020/17/schedule/6",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="2020",
        affected_number="17",
        affected_provisions="Sch. 6 para. 43A and cross-heading",
        affecting_uri="/id/ukpga/2022/32",
        affecting_class="UnitedKingdomPublicGeneralAct",
        affecting_year="2022",
        affecting_number="32",
        affecting_provisions="Sch. 17 para. 1",
        affecting_title="Police, Crime, Sentencing and Courts Act 2022",
        comments="",
        in_force_dates=[{"date": "2022-06-28", "prospective": "false"}],
    )
    lowering_rejections: list[dict[str, object]] = []
    ops = compile_effect_to_ir_ops(
        effect, extracted_el, sequence=0, lowering_rejections_out=lowering_rejections
    )

    assert len(ops) == 1
    assert ops[0].target == LegalAddress((("schedule", "6"), ("paragraph", "43a")), root="supplements")
    assert not any(
        record["rule_id"] == "uk_effect_crossheading_insert_rejected"
        for record in lowering_rejections
    )


# --------------------------------------------------------------------------
# "Insert the heading" is a new cross-heading, not a heading replacement
# --------------------------------------------------------------------------

_HEADING_ONLY_REF_RULE = "uk_effect_heading_only_ref_rejected"


@pytest.mark.parametrize(
    "text",
    [
        'before section 221 insert the heading "Payments".',
        'After section 220 insert the italic heading "Payments".',
        'before section 221 insert the sidenote "Payments".',
    ],
)
def test_insert_the_heading_is_not_lowered_as_heading_replacement(text: str) -> None:
    """An insert verb naming a heading before or after a provision adds a new
    cross-heading. Lowering it as a TEXT_ALL replacement of the provision's own
    heading would overwrite that heading, so it stays typed residue."""
    assert _heading_facet_full_replacement_fragment(text) is None
    effect, extracted_el = _heading_substitute_effect(
        text, provisions="s. 221 heading", effect_type="inserted"
    )
    lowering_rejections: list[dict[str, object]] = []
    ops = compile_effect_to_ir_ops(
        effect, extracted_el, sequence=0, lowering_rejections_out=lowering_rejections
    )
    assert ops == []
    assert not any(
        record["rule_id"] == "uk_effect_heading_facet_full_replacement_lowered"
        for record in lowering_rejections
    )
    assert any(
        record["rule_id"] == _HEADING_ONLY_REF_RULE and record["blocking"] is True
        for record in lowering_rejections
    )


def test_strict_profile_rejects_insert_the_heading(monkeypatch) -> None:
    monkeypatch.setenv("LAWVM_UK_STRICT_PROFILE", "uk_ingestion_v1")
    effect, extracted_el = _heading_substitute_effect(
        'before section 221 insert the heading "Payments".',
        provisions="s. 221 heading",
        effect_type="inserted",
    )
    lowering_rejections: list[dict[str, object]] = []
    ops = compile_effect_to_ir_ops(
        effect, extracted_el, sequence=0, lowering_rejections_out=lowering_rejections
    )
    assert ops == []
    assert any(
        record["rule_id"] == _HEADING_ONLY_REF_RULE and record["blocking"] is True
        for record in lowering_rejections
    )


@pytest.mark.skipif(not _DB_PATH.exists(), reason="UK farchive is not available")
def test_real_1970_9_cross_heading_insert_does_not_overwrite_section_heading() -> None:
    """Finance Act 1998 Sch. 19 para. 29(1): "before section 59A insert the
    heading "Income tax and capital gains tax"". The feed row names "s. 59A
    heading"; s. 59A keeps its own heading ("Payments on account of income
    tax"), so the row must not lower to a replacement of that heading."""
    from farchive import Farchive

    with Farchive(str(_DB_PATH), readonly=True) as archive:
        effect = next(
            effect
            for effect in load_effects_for_statute_from_archive("ukpga/1970/9", archive)
            if effect.effect_id == "key-41ae6a8db5362f8922d17e14b261fbe0"
        )
        selection = select_source_for_effect(
            effect=effect,
            archive=archive,
            applicability_mode="effective_date_plus_feed_applied",
            extraction_cache={},
            enacted_extraction_cache={},
            effect_diagnostics_out=[],
        )
        try:
            lowering_rejections: list[dict[str, object]] = []
            ops = compile_effect_to_ir_ops(
                effect,
                selection.extracted_el,
                source_root=selection.source_context.root,
                lowering_rejections_out=lowering_rejections,
            )
        finally:
            evict_source_root_caches(selection.source_context.root)
    assert selection.extracted_el is not None
    assert "before section 59A insert the heading" in _text_content(selection.extracted_el)
    assert ops == []
    assert any(
        record["rule_id"] == _HEADING_ONLY_REF_RULE and record["blocking"] is True
        for record in lowering_rejections
    )
