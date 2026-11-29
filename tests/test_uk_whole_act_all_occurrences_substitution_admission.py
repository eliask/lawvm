"""Whole-Act word substitutions are admitted only on a closed sentence form.

A whole-Act "words substituted" effect lowers to a document-wide text patch
only when the affecting instruction is exactly a bare all-occurrences
substitution: "For "X" in each place substitute "Y"." or "In the <short
title> for "X" wherever it occurs substitute "Y".", with its own enumerator
and closing punctuation.  Any other leading or trailing material (a saving, an
exclusion, a narrower target, a carve-out in the title slot) keeps the effect
a typed residual, whatever words that material uses.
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
_ADMIT_RULE = "uk_effect_simple_whole_act_all_occurrences_substitution_text_patch"
_REJECT_RULE = "uk_effect_whole_act_word_level_text_patch_rejected"
_UK_ARCHIVE = resolve_farchive_path(
    "uk_legislation.farchive", explicit_env="LAWVM_UK_LEGISLATION_FARCHIVE_DB"
)[0]


def _compile_whole_act_words_substituted(text: str) -> tuple[list, list[dict]]:
    extracted_el = ET.fromstring(
        f"""
        <P1 xmlns="{_LEG_NS}" id="schedule-2-paragraph-3">
          <Pnumber>3</Pnumber>
          <Text>{text}</Text>
        </P1>
        """
    )
    effect = UKEffectRecord(
        effect_id="uk_test_whole_act_all_occurrences_substitution",
        effect_type="words substituted",
        applied=True,
        requires_applied=True,
        modified="2010-05-05",
        affected_uri="/id/ukpga/1986/61",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="1986",
        affected_number="61",
        affected_provisions="Act",
        affecting_uri="/id/uksi/2010/1158",
        affecting_class="UnitedKingdomStatutoryInstrument",
        affecting_year="2010",
        affecting_number="1158",
        affecting_provisions="Sch. 2 para. 3",
        affecting_title="Test Order 2010",
    )
    records: list[dict] = []
    ops = compile_effect_to_ir_ops(effect, extracted_el, sequence=0, lowering_rejections_out=records)
    return ops, records


def _assert_admitted(ops: list, records: list[dict], original: str) -> None:
    assert len(ops) == 1
    assert ops[0].action is StructuralAction.TEXT_PATCH
    assert ops[0].target == LegalAddress(path=(), special=FacetKind.WHOLE_ACT)
    assert ops[0].text_patch is not None
    assert ops[0].text_patch.selector.match_text == original
    assert ops[0].witness_rule_id == _ADMIT_RULE


@pytest.mark.parametrize(
    "text",
    [
        "For “the Board” in each place substitute “the Authority”.",
        "For “the Board” (in each place) substitute “the Authority”.",
        "For “the Board” wherever it occurs substitute “the Authority”;",
        "(a) for “the Board” wherever it occurs substitute “the Authority”; and",
        "In the Police, Crime, Sentencing and Courts Act 2022, for “the Board” "
        "wherever it occurs substitute “the Authority”.",
        "In the Education (No 2) Act 1986 for “the Board” in each place where "
        "those words occur substitute “the Authority”.",
    ],
)
def test_closed_sentence_is_admitted(text: str) -> None:
    ops, records = _compile_whole_act_words_substituted(text)
    _assert_admitted(ops, records, "the Board")


@pytest.mark.parametrize(
    "text",
    [
        # Trailing qualifiers the former exclusion word list did not name.
        "For “the Board” in each place substitute “the Authority”, save in Part 2.",
        "For “the Board” in each place substitute “the Authority” apart from in section 4.",
        "For “the Board” in each place substitute “the Authority” in so far as it extends to Wales.",
        "For “the Board” in each place substitute “the Authority” except in section 4.",
        # Leading material narrowing or conditioning the instruction.
        "Subject to paragraph 4, for “the Board” in each place substitute “the Authority”.",
        "In section 3, for “the Board” in each place substitute “the Authority”.",
        # A carve-out sitting in the short-title slot.
        "In the Education Act 1996 (other than section 3 of the Interpretation Act 1978) "
        "for “the Board” wherever it occurs substitute “the Authority”.",
        "In the Education Act 1996 as inserted by the Children Act 2004 for “the Board” "
        "wherever it occurs substitute “the Authority”.",
    ],
)
def test_qualified_substitution_stays_residual(text: str) -> None:
    ops, records = _compile_whole_act_words_substituted(text)
    assert ops == []
    rule_ids = {record["rule_id"] for record in records}
    assert _ADMIT_RULE not in rule_ids
    rejection = next(record for record in records if record["rule_id"] == _REJECT_RULE)
    assert rejection["blocking"] is True
    assert "the Board" in rejection["extracted_text_preview"]


def test_strict_profile_keeps_qualified_substitution_residual(monkeypatch) -> None:
    monkeypatch.setenv("LAWVM_UK_STRICT_PROFILE", "uk_ingestion_v1")
    ops, records = _compile_whole_act_words_substituted(
        "For “the Board” in each place substitute “the Authority”, save in Part 2."
    )
    assert ops == []
    assert any(
        record["rule_id"] == _REJECT_RULE and record["blocking"] is True for record in records
    )


@pytest.mark.skipif(not _UK_ARCHIVE.exists(), reason="UK farchive is not available")
@pytest.mark.parametrize(
    ("statute_id", "effect_id", "original"),
    [
        # Constitutional Reform Act 2005 Sch. 11: "For "Supreme Court" in each
        # place substitute "Senior Courts"." against older whole Acts.
        ("ukpga/1826/16", "key-e007e6aad3e0a1c53b2f12b391bb889c", "Supreme Court"),
        ("ukpga/1842/26", "key-9d5f5835a6d05ab6dc6715c289a5ef7a", "Supreme Court"),
        # The same Act, titled form with a comma: "In the Supreme Court
        # (Offices) Act 1997, for "Supreme Court" in each place substitute ...".
        ("ukpga/1997/69", "key-31e2f1caa72896434b988df97795890b", "Supreme Court"),
    ],
)
def test_real_whole_act_substitution_is_admitted(
    statute_id: str, effect_id: str, original: str
) -> None:
    from farchive import Farchive

    with Farchive(str(_UK_ARCHIVE), readonly=True) as archive:
        effect = next(
            effect
            for effect in load_effects_for_statute_from_archive(statute_id, archive)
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
            records: list[dict] = []
            ops = compile_effect_to_ir_ops(
                effect,
                selection.extracted_el,
                source_root=selection.source_context.root,
                lowering_rejections_out=records,
            )
        finally:
            evict_source_root_caches(selection.source_context.root)
    _assert_admitted(ops, records, original)
