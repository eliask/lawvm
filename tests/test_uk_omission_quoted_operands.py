"""Multi-quoted word omissions delete only the quoted operands of the omission clause.

``omit “A” and “B”`` and ``the words “A”, “B” and “C” are repealed`` delete
each listed operand.  A quoted term, title or citation elsewhere in the same
instruction (``in section 3 (which relates to the “ministerial code”)``) is
context, not an operand, and is never deleted (root AGENTS.md §0: over-repeal
is forbidden).
"""

from typing import Any

import pytest
from lxml import etree as ET

from lawvm.corpus_store import resolve_farchive_path
from lawvm.core.ir import StructuralAction
from lawvm.core.semantic_types import TextPatchKindEnum
from lawvm.uk_legislation.effect_compiler import compile_effect_to_ir_ops
from lawvm.uk_legislation.effect_source_selection import select_source_for_effect
from lawvm.uk_legislation.effects import UKEffectRecord, load_effects_for_statute_from_archive
from lawvm.uk_legislation.source_context import evict_source_root_caches

_LEG_NS = "http://www.legislation.gov.uk/namespaces/legislation"
_MULTI_RULE_ID = "uk_effect_multi_quoted_word_repeal_text_patches"


def _effect(effect_type: str = "words omitted") -> UKEffectRecord:
    return UKEffectRecord(
        effect_id="uk_test_omission_quoted_operands",
        effect_type=effect_type,
        applied=True,
        requires_applied=True,
        modified="2017-04-24",
        affected_uri="/id/asp/2000/4/section/70/subsection/1",
        affected_class="ScottishAct",
        affected_year="2000",
        affected_number="4",
        affected_provisions="s. 70(1)",
        affecting_uri="/id/asp/2007/10/section/60",
        affecting_class="ScottishAct",
        affecting_year="2007",
        affecting_number="10",
        affecting_provisions="s. 60(8)(a)",
        affecting_title="Test Act",
        in_force_dates=[],
    )


def _deleted_words(text: str, effect_type: str = "words omitted") -> tuple[list[str], list[dict[str, Any]]]:
    records: list[dict[str, Any]] = []
    element = ET.fromstring(
        f'<P3 xmlns="{_LEG_NS}"><Pnumber>a</Pnumber><P3para><Text>{text}</Text></P3para></P3>'
    )
    ops = compile_effect_to_ir_ops(
        _effect(effect_type), element, sequence=0, lowering_rejections_out=records
    )
    assert all(op.action is StructuralAction.TEXT_PATCH for op in ops)
    assert all(
        op.text_patch is not None and op.text_patch.kind is TextPatchKindEnum.DELETE
        for op in ops
    )
    assert all(op.target.path == (("section", "70"), ("subsection", "1")) for op in ops)
    return [op.text_patch.selector.match_text for op in ops if op.text_patch is not None], records


def _multi_rule_fired(records: list[dict[str, Any]]) -> bool:
    return any(record.get("rule_id") == _MULTI_RULE_ID for record in records)


def test_quoted_context_before_imperative_omission_is_not_deleted() -> None:
    deleted, records = _deleted_words(
        "2 In section 3 (which relates to the “ministerial code”), omit “and Wales”."
    )

    assert deleted == ["and Wales"]


def test_quoted_context_before_passive_omission_is_not_deleted() -> None:
    deleted, records = _deleted_words(
        "a in subsection (1), in the entry for the “Lands Tribunal”, "
        "the words “or Scotland” and “or Wales” are repealed,",
        effect_type="words repealed",
    )

    assert deleted == ["or Scotland", "or Wales"]
    assert _multi_rule_fired(records)


def test_passive_operand_list_deletes_each_listed_operand() -> None:
    deleted, records = _deleted_words(
        "a in subsection (1), the words “or by any other person”, “or other person” "
        "and “or any person named in the order” are repealed,",
        effect_type="words repealed",
    )

    assert deleted == [
        "or by any other person",
        "or other person",
        "or any person named in the order",
    ]
    assert _multi_rule_fired(records)


def test_passive_list_with_repeated_the_words_heads_deletes_both_operands() -> None:
    deleted, records = _deleted_words(
        "a in subsection (1), the words “or Scotland” and the words “or Wales” are omitted,",
    )

    assert deleted == ["or Scotland", "or Wales"]
    assert _multi_rule_fired(records)


def test_imperative_operand_list_stops_at_first_non_separator() -> None:
    deleted, records = _deleted_words(
        "2 In subsection (1), omit “first” and “second”, and in the heading of "
        "the section “third”."
    )

    assert "third" not in deleted
    assert deleted[:2] == ["first", "second"]
    assert _multi_rule_fired(records)


# --- Real enactments -------------------------------------------------------
# Each expected deletion list is read from the affecting source text quoted in
# the comment, not from parser output.

_UK_ARCHIVE = resolve_farchive_path(
    "uk_legislation.farchive", explicit_env="LAWVM_UK_LEGISLATION_FARCHIVE_DB"
)[0]

_REAL_WITNESSES = (
    # ssi/2006/536 Sch. 1 para. 2(2): 'In section 1(4)(b) (...), after “1911”,
    # omit “, and the Protection of Animals (Scotland) Act 1912”.'  “1911” is
    # the anchor, not an operand.
    (
        "ukpga/1937/59",
        "key-91336601dece12b0eee934627bc3ecd5",
        (("section", "1"), ("subsection", "4"), ("paragraph", "b")),
        [", and the Protection of Animals (Scotland) Act 1912"],
    ),
    # asc/2025/3 Sch. 1 para. 1(4): 'In section 49(8) (...), in paragraph (i)
    # of the definition of “appropriate tribunal” omit “and Wales”.'  The
    # defined term stays.
    (
        "ukpga/1967/22",
        "key-ee0647ddad64b04500297d2f131323b3",
        (("section", "49"), ("subsection", "8")),
        ["and Wales"],
    ),
    # ssi/2008/260 art. 5: 'In paragraph 6(a) omit “of an educational
    # establishment” and insert “, or member of a governing body, ...”.'  The
    # inserted words are not deleted.
    (
        "asp/2003/5",
        "key-63d5404a34974be4fc8506aa82d41c79",
        (("schedule", "2"), ("paragraph", "6"), ("item", "a")),
        ["of an educational establishment"],
    ),
    # uksi/2025/915 reg. 2(8)(b): 'in the definitions of “event” and
    # “occurrence” omit “(1ZAA),” and “, (3BD)”.'  Both listed operands are
    # deleted; the defined terms are not.
    (
        "ukpga/1965/57",
        "key-94c6055c279168797b7483e746719138",
        (("section", "26"), ("subsection", "1")),
        ["(1ZAA),", ", (3BD)"],
    ),
    # ssi/2020/91 reg. 3(2)(h)(i): 'after “Fiscal Service” omit “(and the
    # office of Queen’s and Lord Treasurer’s Remembrancer)”,'  The anchor stays
    # and the whole operand, apostrophes included, is deleted.
    (
        "asp/2019/3",
        "key-535726ff0b453828be27508c35fd03a0",
        (("schedule", "1"), ("paragraph", "table")),
        ["(and the office of Queen’s and Lord Treasurer’s Remembrancer)"],
    ),
    # asp/2021/15 sch. 2 para. 3(2): 'In schedule 2, under the heading
    # “Offices”, the words “NCF Head and any other member of the National
    # Confidential Forum established under section 4ZA(1) of the Mental Health
    # (Care and Treatment) (Scotland) Act 2003” are repealed.'  The heading stays.
    (
        "asp/2003/4",
        "key-ff60aaa635f9bbd017e22a58ce3442ea",
        (("schedule", "2"),),
        [
            "NCF Head and any other member of the National Confidential Forum "
            "established under section 4ZA(1) of the Mental Health (Care and "
            "Treatment) (Scotland) Act 2003"
        ],
    ),
)


@pytest.mark.skipif(not _UK_ARCHIVE.exists(), reason="UK farchive is not available")
@pytest.mark.parametrize(("statute_id", "effect_id", "target_path", "expected"), _REAL_WITNESSES)
def test_real_omission_deletes_only_clause_operands(
    statute_id: str,
    effect_id: str,
    target_path: tuple[tuple[str, str], ...],
    expected: list[str],
) -> None:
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

    assert all(op.action is StructuralAction.TEXT_PATCH for op in ops)
    assert all(op.target.path == target_path for op in ops)
    assert all(
        op.text_patch is not None and op.text_patch.kind is TextPatchKindEnum.DELETE
        for op in ops
    )
    assert [op.text_patch.selector.match_text for op in ops if op.text_patch is not None] == expected
    assert not [record for record in records if record.get("blocking")]
