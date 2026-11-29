"""Quoted words repealed inside one definition stay scoped to that entry.

``in the definition of “X”, the words “Y” are repealed`` deletes Y inside the
entry for X. It does not repeal the entry, and a second quote around the
defined term does not turn Y into an unscoped deletion of the host provision.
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
from lawvm.uk_legislation.nlp_parser import UK_IN_DEFINITION_QUOTED_WORDS_REPEAL_RULE_ID, US
from lawvm.uk_legislation.source_context import evict_source_root_caches

_LEG_NS = "http://www.legislation.gov.uk/namespaces/legislation"
_SCOPED = (
    f"TEXT_IN_DEFINITION_unqualified person{US}DELETE{US}"
    ", other than a multi-disciplinary practice,"
)


def _effect() -> UKEffectRecord:
    return UKEffectRecord(
        effect_id="uk_test_definition_scoped_word_repeal",
        effect_type="words repealed",
        applied=True,
        requires_applied=True,
        modified="2011-10-01",
        affected_uri="/id/ukpga/1980/46/section/65/subsection/1",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="1980",
        affected_number="46",
        affected_provisions="s. 65(1)",
        affecting_uri="/id/asp/2010/16/section/124",
        affecting_class="ScottishAct",
        affecting_year="2010",
        affecting_number="16",
        affecting_provisions="s. 124(2)(e)(ii)",
        affecting_title="Test Act",
        in_force_dates=[],
    )


def _compile(xml: str) -> tuple[list[Any], list[dict[str, Any]]]:
    records: list[dict[str, Any]] = []
    ops = compile_effect_to_ir_ops(
        _effect(),
        ET.fromstring(xml.format(ns=_LEG_NS)),
        sequence=0,
        lowering_rejections_out=records,
    )
    return ops, records


def test_definition_scoped_word_repeal_is_one_scoped_deletion() -> None:
    ops, records = _compile(
        '<P3 xmlns="{ns}"><Pnumber>ii</Pnumber><P3para><Text>'
        "in the definition of “unqualified person”, the words "
        "“, other than a multi-disciplinary practice,” are repealed,"
        "</Text></P3para></P3>"
    )

    assert len(ops) == 1
    op = ops[0]
    assert op.action is StructuralAction.TEXT_PATCH
    assert op.text_patch is not None
    assert op.text_patch.kind is TextPatchKindEnum.DELETE
    assert op.text_patch.selector.match_text == _SCOPED
    assert (
        f"text_rewrite_rule:{UK_IN_DEFINITION_QUOTED_WORDS_REPEAL_RULE_ID}"
        in op.provenance_tags
    )
    assert op.target.path == (("section", "65"), ("subsection", "1"))
    assert not [record for record in records if record.get("blocking")]


_UK_ARCHIVE = resolve_farchive_path(
    "uk_legislation.farchive", explicit_env="LAWVM_UK_LEGISLATION_FARCHIVE_DB"
)[0]


@pytest.mark.skipif(not _UK_ARCHIVE.exists(), reason="UK farchive is not available")
def test_real_solicitors_act_definition_word_repeal_is_one_scoped_op() -> None:
    # asp/2010/16 s. 124(2)(e)(ii): 'in the definition of “unqualified person”,
    # the words “, other than a multi-disciplinary practice,” are repealed,'.
    from farchive import Farchive

    with Farchive(str(_UK_ARCHIVE), readonly=True) as archive:
        effects = {
            effect.effect_id: effect
            for effect in load_effects_for_statute_from_archive("ukpga/1980/46", archive)
        }
        effect = effects["key-af6f0fb77c043ff5aa81bca3307d2bdf"]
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

    assert len(ops) == 1
    op = ops[0]
    assert op.action is StructuralAction.TEXT_PATCH
    assert op.text_patch is not None
    assert op.text_patch.kind is TextPatchKindEnum.DELETE
    assert op.text_patch.selector.match_text == _SCOPED
    assert "TEXT_DEFINITION_ENTRY_unqualified person" not in op.text_patch.selector.match_text
    assert (
        f"text_rewrite_rule:{UK_IN_DEFINITION_QUOTED_WORDS_REPEAL_RULE_ID}"
        in op.provenance_tags
    )
    assert not [record for record in records if record.get("blocking")]
