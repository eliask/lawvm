"""Owned lowering for UK ``words added`` at an explicit text end.

The source language uses both ``at the end ... there shall be added`` and
``there shall be added at the end``.  These tests keep the two word orders on
the same typed ``TEXT_END`` path and retain a negative target-binding witness.
"""

from dataclasses import replace
from typing import Any

from lxml import etree as ET
import pytest

from lawvm.corpus_store import resolve_farchive_path
from lawvm.uk_legislation.effect_compiler import compile_effect_to_ir_ops
from lawvm.uk_legislation.effect_source_selection import select_source_for_effect
from lawvm.uk_legislation.effects import UKEffectRecord, load_effects_for_statute_from_archive
from lawvm.uk_legislation.source_context import evict_source_root_caches

_LEG_NS = "http://www.legislation.gov.uk/namespaces/legislation"
_UK_ARCHIVE = resolve_farchive_path("uk_legislation.farchive", explicit_env="LAWVM_UK_LEGISLATION_FARCHIVE_DB")[0]
_DB_PATH = _UK_ARCHIVE

def _effect(*, target: str, provisions: str) -> UKEffectRecord:
    return UKEffectRecord(
        effect_id="uk_test_at_end_added_text",
        effect_type="words added",
        applied=True,
        requires_applied=True,
        modified="2020-01-01",
        affected_uri=f"/id/ukpga/1970/9/{target}",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="1970",
        affected_number="9",
        affected_provisions=provisions,
        affecting_uri="/id/ukpga/1993/8",
        affecting_class="UnitedKingdomPublicGeneralAct",
        affecting_year="1993",
        affecting_number="8",
        affecting_provisions="Sch. 6 para. 36(2)",
        affecting_title="Test Act",
        in_force_dates=[],
    )

def test_at_end_added_word_orders_lower_to_text_end_insert() -> None:
    cases = (
        (
            "section/4A/subsection/2",
            "s. 4A(2)",
            "<P2><Pnumber>2</Pnumber><Text>In section 4A of that Act, at the end of subsection (2) (which provides that a person shall not be qualified for appointment as a deputy Special Commissioner unless he is qualified for appointment as a Special Commissioner) there shall be added the words “(and, accordingly, no appointment of a person as a deputy Special Commissioner shall be such as to extend beyond the day on which he attains the age of seventy years, but subject to section 26(4) to (6) of the Judicial Pensions and Retirement Act 1993)”.</Text></P2>",
            "(and, accordingly, no appointment of a person as a deputy Special Commissioner shall be such as to extend beyond the day on which he attains the age of seventy years, but subject to section 26(4) to (6) of the Judicial Pensions and Retirement Act 1993)",
        ),
        (
            "section/56A/subsection/1/paragraph/b",
            "s. 56A(1)(b)",
            "<P1><Pnumber>3</Pnumber><Text>In section 56A(1)(b) of the Taxes Management Act 1970 there shall be added at the end the words “, other than a decision made in accordance with regulation 23(2)(b) of the Special Commissioners Regulations”.</Text></P1>",
            ", other than a decision made in accordance with regulation 23(2)(b) of the Special Commissioners Regulations",
        ),
        (
            "section/6/subsection/1",
            "s. 6(1)",
            "<P1><Pnumber>243</Pnumber><Text>In section 6(1) (declarations on taking office) at the end of paragraph (c) add “or section 704 of ITA 2007”.</Text></P1>",
            "or section 704 of ITA 2007",
        ),
        (
            "section/69",
            "s. 69",
            "<P2><Pnumber>1</Pnumber><Text>At the end of section 69 of the Management Act (recovery of interest on tax) there shall be added the words “or, if it is interest on tax which is not in fact assessed, as if it were tax charged and due and payable under an assessment”.</Text></P2>",
            "or, if it is interest on tax which is not in fact assessed, as if it were tax charged and due and payable under an assessment",
        ),
    )
    for target, provisions, xml, replacement in cases:
        extracted = ET.fromstring(f'<Legislation xmlns="{_LEG_NS}">{xml}</Legislation>')[0]
        observations: list[dict[str, Any]] = []
        ops = compile_effect_to_ir_ops(
            _effect(target=target, provisions=provisions),
            extracted,
            lowering_rejections_out=observations,
            allow_payload_identity_synthesis=False,
        )

        assert len(ops) == 1
        assert ops[0].text_patch is not None
        assert ops[0].text_patch.selector.match_text == "TEXT_END"
        assert ops[0].text_patch.replacement == replacement
        assert any(
            row.get("rule_id") == "uk_effect_metadata_carried_at_end_add_insert_text_patch"
            and row.get("blocking") is False
            for row in observations
        )
        if target == "section/6/subsection/1":
            assert str(ops[0].target) == "section:6/subsection:1/paragraph:c"
            assert any(
                row.get("rule_id") == "uk_effect_source_child_at_end_insert_target_expanded"
                and row.get("expanded_targets") == ["s. 6(1)(c)"]
                for row in observations
            )
        assert not any(row.get("blocking") for row in observations)

def test_at_end_added_named_unit_requires_matching_target() -> None:
    extracted = ET.fromstring(
        f'<P2 xmlns="{_LEG_NS}"><Pnumber>2</Pnumber><Text>'
        "In section 4A of that Act, at the end of subsection (2) there shall be "
        'added the words “new text”.</Text></P2>'
    )
    observations: list[dict[str, Any]] = []
    ops = compile_effect_to_ir_ops(
        _effect(target="section/4A/subsection/3", provisions="s. 4A(3)"),
        extracted,
        lowering_rejections_out=observations,
        allow_payload_identity_synthesis=False,
    )

    assert ops == []
    assert any(
        row.get("rule_id") == "uk_effect_overlap_substitution_unlowered"
        and row.get("blocking") is True
        for row in observations
    )

def test_at_end_child_target_expansion_rejects_parent_mismatch() -> None:
    extracted = ET.fromstring(
        f'<P1 xmlns="{_LEG_NS}"><Pnumber>243</Pnumber><Text>'
        'In section 6(1) at the end of paragraph (c) add “new text”.'
        "</Text></P1>"
    )
    observations: list[dict[str, Any]] = []
    ops = compile_effect_to_ir_ops(
        _effect(target="section/6", provisions="s. 6"),
        extracted,
        lowering_rejections_out=observations,
        allow_payload_identity_synthesis=False,
    )

    assert ops == []
    assert not any(
        row.get("rule_id") == "uk_effect_source_child_at_end_insert_target_expanded"
        for row in observations
    )

@pytest.mark.skipif(not _DB_PATH.exists(), reason="UK farchive is not available")
def test_real_historical_section69_at_end_source_does_not_mine_sibling_instruction() -> None:
    """Finance Act 1987 s. 86(1) must append its own words to TMA s. 69.

    The enacted source contains neighbouring amendment rows under section 86;
    before the bare-section grammar was owned, ancestor scanning incorrectly
    borrowed the sibling ``in relation to`` instruction.  This exercises the
    archive extraction and compiler seam with the missing historical effect
    represented as a source-pinned test witness, without admitting it to the
    default effect feed.
    """
    from farchive import Farchive

    archive = Farchive(str(_DB_PATH), readonly=True)
    try:
        effects = load_effects_for_statute_from_archive("ukpga/1970/9", archive)
        base = next(
            effect
            for effect in effects
            if str(effect.effect_id) == "key-367ecd3694b43ed7e7db816c3d9efe86"
        )
        historical = replace(
            base,
            affecting_uri="http://www.legislation.gov.uk/id/ukpga/1987/51",
            affecting_year="1987",
            affecting_number="51",
            affecting_provisions="s. 86(1)",
            affected_provisions="s. 69",
            effect_type="words inserted",
            in_force_dates=[
                {"date": "1987-07-23", "applied": "true", "prospective": "false"}
            ],
        )
        observations: list[dict[str, Any]] = []
        selection = select_source_for_effect(
            effect=historical,
            archive=archive,
            applicability_mode="effective_date_plus_feed_applied",
            extraction_cache={},
            enacted_extraction_cache={},
            effect_diagnostics_out=[],
        )
        assert selection.extracted_el is not None
        assert selection.extracted_el.get("id") == "section-86-1"
        try:
            ops = compile_effect_to_ir_ops(
                historical,
                selection.extracted_el,
                source_root=selection.source_context.root,
                lowering_rejections_out=observations,
                allow_payload_identity_synthesis=False,
            )
        finally:
            evict_source_root_caches(selection.source_context.root)
        assert len(ops) == 1
        assert ops[0].text_patch is not None
        assert ops[0].text_patch.selector.match_text == "TEXT_END"
        replacement = ops[0].text_patch.replacement
        assert replacement is not None
        assert replacement.startswith(
            "or, if it is interest on tax which is not in fact assessed"
        )
        assert not any(
            row.get("rule_id")
            == "uk_effect_source_carried_after_quoted_anchor_insert_text_patch"
            for row in observations
        )
        assert any(
            row.get("rule_id") == "uk_effect_metadata_carried_at_end_add_insert_text_patch"
            for row in observations
        )
        assert not any(row.get("blocking") for row in observations)
    finally:
        close = getattr(archive, "close", None)
        if callable(close):
            close()

@pytest.mark.skipif(not _DB_PATH.exists(), reason="UK farchive is not available")
def test_real_at_end_added_and_apostrophe_anchor_rows_lower() -> None:
    from farchive import Farchive

    effect_ids = (
        "key-a7858912543b31c037f503358d458e82",
        "key-bba8",
        "key-b837",
        "key-4c0d",
    )
    archive = Farchive(str(_DB_PATH), readonly=True)
    try:
        effects = load_effects_for_statute_from_archive("ukpga/1970/9", archive)
        for prefix in effect_ids:
            effect = next(item for item in effects if item.effect_id.startswith(prefix))
            selection = select_source_for_effect(
                effect=effect,
                archive=archive,
                applicability_mode="effective_date_plus_feed_applied",
                extraction_cache={},
                enacted_extraction_cache={},
                effect_diagnostics_out=[],
            )
            assert selection.extracted_el is not None
            assert selection.source_context.root is not None
            observations: list[dict[str, Any]] = []
            try:
                ops = compile_effect_to_ir_ops(
                    effect,
                    selection.extracted_el,
                    source_root=selection.source_context.root,
                    lowering_rejections_out=observations,
                    allow_payload_identity_synthesis=False,
                )
                assert len(ops) == 1
                assert not any(row.get("blocking") for row in observations)
            finally:
                evict_source_root_caches(selection.source_context.root)
    finally:
        close = getattr(archive, "close", None)
        if callable(close):
            close()
