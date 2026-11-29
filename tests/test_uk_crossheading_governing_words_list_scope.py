"""Scope of a governing-words list over later cross-heading rows.

An earlier schedule paragraph can say "In the enactments mentioned in
paragraphs 2 and 3 below, for the words "X" wherever they occur, there shall
be substituted the words "Y"".  A later paragraph's cross-heading row takes that
substitution only when its paragraph label is a member of the list.

Membership is exact: a listed whole-paragraph label, or a number inside a
numeric ``N to M`` range.  A schedule number in an "of Schedule N" tail or a
sub-paragraph reference ("3(a)") does not make paragraph 3 a member; such a
list names no member and the row stays a typed residual.
"""

from lxml import etree as ET

import pytest

from lawvm.core.ir import LegalAddress
from lawvm.core.semantic_types import FacetKind, StructuralAction
from lawvm.corpus_store import resolve_farchive_path
from lawvm.uk_legislation.effect_compiler import compile_effect_to_ir_ops
from lawvm.uk_legislation.effect_source_selection import select_source_for_effect
from lawvm.uk_legislation.effects import (
    UKEffectRecord,
    load_effects_for_statute_from_archive,
)
from lawvm.uk_legislation.source_context import evict_source_root_caches

_LEG_NS = "http://www.legislation.gov.uk/namespaces/legislation"
_GOVERNING_WORDS_RULE = (
    "uk_effect_crossheading_source_parent_governing_words_substitution_text_patch"
)
_RESIDUAL_RULE = "uk_effect_crossheading_replace_rejected"
_UK_ARCHIVE = resolve_farchive_path(
    "uk_legislation.farchive", explicit_env="LAWVM_UK_LEGISLATION_FARCHIVE_DB"
)[0]


def _compile_governed_row(refs: str, label: str) -> tuple[list, list[dict]]:
    source_root = ET.fromstring(
        f"""
        <ScheduleBody xmlns="{_LEG_NS}">
          <P1 id="schedule-paragraph-1">
            <Pnumber>1</Pnumber>
            <P1para>
              <Text>
                In the enactments mentioned in paragraphs {refs} below, for the
                words “invalid care allowance” wherever they occur, there shall be
                substituted the words “ carer’s allowance ”.
              </Text>
            </P1para>
          </P1>
          <P1 id="schedule-paragraph-{label}">
            <Pnumber>{label}</Pnumber>
            <P1para>
              <Text>In other legislation, the enactments are—</Text>
              <P3 id="schedule-paragraph-{label}-b">
                <Pnumber>b</Pnumber>
                <Text>
                  in Schedule 2 to the Social Security Act 1998, the cross-heading
                  preceding paragraph 3;
                </Text>
              </P3>
            </P1para>
          </P1>
        </ScheduleBody>
        """
    )
    extracted_el = source_root.find(f".//{{{_LEG_NS}}}P3[@id='schedule-paragraph-{label}-b']")
    assert extracted_el is not None
    effect = UKEffectRecord(
        effect_id="uk_test_governing_words_list_scope",
        effect_type="words substituted",
        applied=True,
        requires_applied=True,
        modified="2002-09-01",
        affected_uri="/id/ukpga/1998/14/schedule/2/paragraph/3/heading",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="1998",
        affected_number="14",
        affected_provisions="Sch. 2 para. 3 cross-heading",
        affecting_uri="/id/uksi/2002/1457",
        affecting_class="UnitedKingdomStatutoryInstrument",
        affecting_year="2002",
        affecting_number="1457",
        affecting_provisions=f"Sch. para. {label}(b)",
        affecting_title="Regulatory Reform (Carer's Allowance) Order 2002",
        in_force_dates=[{"date": "2002-09-01", "prospective": "false"}],
    )
    records: list[dict] = []
    ops = compile_effect_to_ir_ops(
        effect,
        extracted_el,
        sequence=0,
        lowering_rejections_out=records,
        source_root=source_root,
    )
    return ops, records


def _assert_governed(ops: list, records: list[dict]) -> None:
    assert len(ops) == 1
    assert ops[0].action is StructuralAction.TEXT_PATCH
    assert ops[0].target == LegalAddress(
        path=(("schedule", "2"), ("paragraph", "3")),
        special=FacetKind.HEADING,
        root="supplements",
    )
    assert ops[0].text_patch is not None
    assert ops[0].text_patch.replacement == "carer’s allowance"
    assert _GOVERNING_WORDS_RULE in {record["rule_id"] for record in records}


def _assert_residual(ops: list, records: list[dict]) -> None:
    assert ops == []
    rule_ids = {record["rule_id"] for record in records}
    assert _GOVERNING_WORDS_RULE not in rule_ids
    residual = [record for record in records if record["rule_id"] == _RESIDUAL_RULE]
    assert residual and residual[0]["blocking"] is True


@pytest.mark.parametrize(
    ("refs", "label"),
    [
        ("2 and 3", "3"),
        ("2, 3 and 4", "3"),
        ("2, 3, and 4", "3"),
        ("1 to 4", "3"),
        # Every range in the list is expanded, not only the first one.
        ("1 to 2 and 7 to 9", "8"),
    ],
)
def test_listed_paragraph_takes_the_governing_words(refs: str, label: str) -> None:
    ops, records = _compile_governed_row(refs, label)
    _assert_governed(ops, records)


@pytest.mark.parametrize(
    ("refs", "label"),
    [
        # The schedule number in an "of Schedule N" tail is not a paragraph label.
        ("5 and 6 of Schedule 3", "3"),
        # A sub-paragraph reference does not govern the whole paragraph.
        ("3(a) and 4", "3"),
        ("2 and 4", "3"),
        ("13 and 14", "3"),
        # A range this reader cannot expand rejects the whole list.
        ("2A to 4", "3"),
        ("4 to 2", "3"),
    ],
)
def test_unlisted_paragraph_stays_residual(refs: str, label: str) -> None:
    ops, records = _compile_governed_row(refs, label)
    _assert_residual(ops, records)


def test_strict_profile_keeps_unlisted_paragraph_residual(monkeypatch) -> None:
    monkeypatch.setenv("LAWVM_UK_STRICT_PROFILE", "uk_ingestion_v1")
    ops, records = _compile_governed_row("5 and 6 of Schedule 3", "3")
    _assert_residual(ops, records)


@pytest.mark.skipif(not _UK_ARCHIVE.exists(), reason="UK farchive is not available")
def test_real_carers_allowance_order_governs_listed_crossheading() -> None:
    """uksi/2002/1457 Sch. para. 1 governs the paragraphs it lists; para. 3(b)
    names the cross-heading preceding Sch. 2 para. 3 to the 1998 Act."""
    from farchive import Farchive

    with Farchive(str(_UK_ARCHIVE), readonly=True) as archive:
        effect = next(
            effect
            for effect in load_effects_for_statute_from_archive("ukpga/1998/14", archive)
            if effect.effect_id == "key-39b1b6a79f3a066eed901cd807bb0402"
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
            records: list[dict] = []
            ops = compile_effect_to_ir_ops(
                effect,
                selection.extracted_el,
                source_root=selection.source_context.root,
                lowering_rejections_out=records,
            )
        finally:
            evict_source_root_caches(selection.source_context.root)
    _assert_governed(ops, records)
