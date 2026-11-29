"""An unparsed instruction is a typed residual, not a whole-node replace.

A replace-family feed row whose instruction text the fragment parser cannot
turn into a text patch used to be lowered as a replace of the whole target
with the instruction element itself as the new body (root AGENTS.md §1.3,
granularity escalation).  A whole-node replace now needs a payload the source
quotes as amending structure (a ``BlockAmendment``); otherwise the row yields
no operation and a blocking lowering rejection.
"""

from typing import Any

import pytest
from lxml import etree as ET

from lawvm.corpus_store import resolve_farchive_path
from lawvm.core.ir import StructuralAction
from lawvm.uk_legislation.effect_compiler import compile_effect_to_ir_ops
from lawvm.uk_legislation.effect_source_selection import select_source_for_effect
from lawvm.uk_legislation.effects import UKEffectRecord, load_effects_for_statute_from_archive
from lawvm.uk_legislation.source_context import evict_source_root_caches

_LEG_NS = "http://www.legislation.gov.uk/namespaces/legislation"


def _effect(effect_type: str = "substituted") -> UKEffectRecord:
    return UKEffectRecord(
        effect_id="uk_test_unparsed_substitution",
        effect_type=effect_type,
        applied=True,
        requires_applied=True,
        modified="2017-04-24",
        affected_uri="/id/ukpga/2000/4/section/5/subsection/2",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="2000",
        affected_number="4",
        affected_provisions="s. 5(2)",
        affecting_uri="/id/ukpga/2007/10/section/3",
        affecting_class="UnitedKingdomPublicGeneralAct",
        affecting_year="2007",
        affecting_number="10",
        affecting_provisions="s. 3",
        affecting_title="Test Act",
        in_force_dates=[],
    )


def _compile(xml: str, effect_type: str = "substituted") -> tuple[list[Any], list[dict[str, Any]]]:
    records: list[dict[str, Any]] = []
    ops = compile_effect_to_ir_ops(
        _effect(effect_type),
        ET.fromstring(xml.format(ns=_LEG_NS)),
        sequence=0,
        lowering_rejections_out=records,
    )
    return ops, records


def _blocking(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [record for record in records if record.get("blocking") is True]


def test_unparsed_substitution_with_action_word_is_blocking_residual() -> None:
    ops, records = _compile(
        '<P1 xmlns="{ns}" id="section-3"><Pnumber>3</Pnumber><P1para><Text>'
        "In section 5(2) of the principal Act, for the words beginning "
        "“the Secretary” and ending “State” there shall be "
        "substituted the Scottish Ministers.</Text></P1para></P1>"
    )

    assert ops == []
    blocking = _blocking(records)
    assert [record["rule_id"] for record in blocking] == [
        "uk_effect_overlap_substitution_unlowered"
    ]
    record = blocking[0]
    assert record["reason_code"] == "structural_substitution_fragment_parse_failed"
    assert record["strict_disposition"] == "block"
    assert record["unlowered_target_candidates"] == ["s. 5(2)"]
    assert record["extracted_text_preview"].startswith("3 In section 5(2) of the principal Act")


def test_unparsed_instruction_without_action_word_is_blocking_residual() -> None:
    ops, records = _compile(
        '<P1 xmlns="{ns}" id="section-3"><Pnumber>3</Pnumber><P1para><Text>'
        "In section 5(2) of the principal Act the reference to the Secretary of "
        "State shall be construed as a reference to the Scottish Ministers."
        "</Text></P1para></P1>"
    )

    assert ops == []
    blocking = _blocking(records)
    assert [record["rule_id"] for record in blocking] == [
        "uk_effect_source_payload_without_instruction_context_rejected"
    ]
    assert blocking[0]["strict_disposition"] == "block"
    assert "shall be construed" in blocking[0]["extracted_text_preview"]


def test_instruction_whose_label_equals_target_label_is_not_a_payload() -> None:
    # The affecting P2 is numbered (2) like the target subsection; that label
    # coincidence does not make the instruction the replacement body.
    ops, records = _compile(
        '<P2 xmlns="{ns}" id="section-3-2"><Pnumber>2</Pnumber><P2para><Text>'
        "Subsection (2) of section 5 of the principal Act shall cease to have "
        "effect in relation to Scotland.</Text></P2para></P2>"
    )

    assert ops == []
    assert len(_blocking(records)) == 1


def test_source_quoted_payload_still_lowers_to_structural_replace() -> None:
    ops, records = _compile(
        '<P1 xmlns="{ns}" id="section-3"><Pnumber>3</Pnumber><P1para>'
        "<Text>For section 5(2) substitute—</Text><BlockAmendment><P2>"
        "<Pnumber>2</Pnumber><P2para><Text>New subsection text.</Text></P2para>"
        "</P2></BlockAmendment></P1para></P1>"
    )

    assert [op.action for op in ops] == [StructuralAction.REPLACE]
    assert ops[0].target.path == (("section", "5"), ("subsection", "2"))
    assert ops[0].payload is not None
    assert ops[0].payload.text == "New subsection text."
    assert _blocking(records) == []


def test_parsed_quoted_substitution_still_lowers_to_text_patch() -> None:
    ops, records = _compile(
        '<P1 xmlns="{ns}" id="section-3"><Pnumber>3</Pnumber><P1para><Text>'
        "In section 5(2), for “Secretary of State” substitute "
        "“Scottish Ministers”.</Text></P1para></P1>"
    )

    assert [op.action for op in ops] == [StructuralAction.TEXT_PATCH]
    assert ops[0].text_patch is not None
    assert ops[0].text_patch.selector.match_text == "Secretary of State"
    assert ops[0].text_patch.replacement == "Scottish Ministers"
    assert _blocking(records) == []


# --- Real enactments -------------------------------------------------------
# Expected outcomes are read from the affecting source text quoted in the
# comment, not from parser output.

_UK_ARCHIVE = resolve_farchive_path(
    "uk_legislation.farchive", explicit_env="LAWVM_UK_LEGISLATION_FARCHIVE_DB"
)[0]


def _compile_real(statute_id: str, effect_id: str) -> tuple[list[Any], list[dict[str, Any]]]:
    from farchive import Farchive

    with Farchive(str(_UK_ARCHIVE), readonly=True) as archive:
        effects = {
            effect.effect_id: effect
            for effect in load_effects_for_statute_from_archive(statute_id, archive)
        }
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
            records: list[dict[str, Any]] = []
            ops = compile_effect_to_ir_ops(
                effect,
                selection.extracted_el,
                payload_extracted_el=selection.payload_element,
                source_root=selection.source_context.root,
                source_authority_layer=selection.source_context.authority_layer,
                lowering_rejections_out=records,
            )
        finally:
            evict_source_root_caches(selection.source_context.root)
    return ops, records


@pytest.mark.skipif(not _UK_ARCHIVE.exists(), reason="UK farchive is not available")
@pytest.mark.parametrize(
    ("statute_id", "effect_id"),
    (
        # ukpga/1994/9 s. 5 ("Schedule 2 to this Act ... shall have effect.") is
        # the feed's source for a part-repeal of s. 3(3) of the Vehicles
        # (Excise) Act 1971; it is not the new text of s. 3(3).
        ("ukpga/1971/10", "key-1091de604d69d3a8ae81daddf1747f98"),
        # uksi/1999/1820 Sch. 2 para. 36(4)(a): 'in subsection (1), “and the
        # Scottish Law Commission” and “or the Lord Advocate, as the case may
        # be” are omitted;' omits words; it does not replace the whole of s. 4.
        ("ukpga/1965/22", "key-baa85e97ded7b3e83cec29af755b505f"),
    ),
)
def test_real_instruction_is_not_whole_node_replacement_body(
    statute_id: str, effect_id: str
) -> None:
    ops, records = _compile_real(statute_id, effect_id)

    assert ops == []
    blocking = _blocking(records)
    assert len(blocking) == 1
    assert blocking[0]["strict_disposition"] == "block"


@pytest.mark.skipif(not _UK_ARCHIVE.exists(), reason="UK farchive is not available")
@pytest.mark.parametrize(
    ("statute_id", "effect_id"),
    (
        # uksi/1994/857 inserts words at the end of sections 108 to 113. The
        # instruction is not the new text of those sections.
        ("ukpga/1845/33", "key-c846c68dc3a76915e0f37b9c1d77da87"),
        # eur/2019/2074 Art. 3(5), uksi/2020/1462 reg. 23(5)(d): 'for paragraph
        # 5 substitute—' followed by a P1 numbered 5. The payload is section-
        # shaped, so it does not match the subsection target and stays residual.
        ("eur/2019/2074", "key-f8f9eb94926a67bdbdb0f4037dd6cc5b"),
    ),
)
def test_real_unmatched_quoted_structure_stays_residual(
    statute_id: str, effect_id: str
) -> None:
    ops, records = _compile_real(statute_id, effect_id)

    assert ops == []
    blocking = _blocking(records)
    assert len(blocking) == 1
    assert blocking[0]["reason_code"] == "structural_substitution_fragment_parse_failed"
    assert blocking[0]["strict_disposition"] == "block"
    assert len(blocking[0]["extracted_text_preview"]) >= 80


@pytest.mark.skipif(not _UK_ARCHIVE.exists(), reason="UK farchive is not available")
def test_real_nested_instruction_payload_is_not_a_whole_node_replace() -> None:
    # asc/2021/1 Sch. 5 para. 3(a): 'for sub-paragraph (a) substitute— a for
    # paragraph (a) substitute—'. The carried payload text is itself an
    # instruction and has no child provision, so it is not the new text.
    ops, records = _compile_real("asc/2021/1", "key-22e1f7f2d04c766e9894e457fbe96554")

    assert ops == []
    blocking = _blocking(records)
    assert len(blocking) == 1
    assert blocking[0]["reason_code"] == "structural_substitution_fragment_parse_failed"
    assert blocking[0]["strict_disposition"] == "block"


@pytest.mark.skipif(not _UK_ARCHIVE.exists(), reason="UK farchive is not available")
def test_real_quoted_section_substitution_still_replaces_section() -> None:
    # ukpga/2003/39 s. 47(1): 'For section 51 of the 1980 Act (issue of summons
    # on complaint) substitute— Issue of summons on complaint 51 Where a
    # complaint relating to a person is made to a justice of the peace, ...'
    ops, records = _compile_real("ukpga/1980/43", "key-d86df1153bb1744bd6e83b8903ec49e8")

    assert [op.action for op in ops] == [StructuralAction.REPLACE]
    assert ops[0].target.path == (("section", "51"),)
    assert ops[0].payload is not None
    assert ops[0].payload.label == "51"
    assert _blocking(records) == []


@pytest.mark.skipif(not _UK_ARCHIVE.exists(), reason="UK farchive is not available")
def test_real_quoted_schedule_substitution_still_replaces_schedule() -> None:
    # asp/2010/13 s. 19: 'For schedule 6 to the Custodial Sentences and Weapons
    # (Scotland) Act 2007 ... substitute—' the quoted Schedule 6.
    ops, records = _compile_real("asp/2007/17", "key-8abd3505c052b2d295857fc2774124bc")

    assert [op.action for op in ops] == [StructuralAction.REPLACE]
    assert ops[0].target.path == (("schedule", "6"),)
    assert ops[0].target.root == "supplements"
    assert ops[0].payload is not None
    assert ops[0].payload.kind.value == "schedule"
    assert _blocking(records) == []
