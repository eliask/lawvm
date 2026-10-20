"""Source-owned quoted structural-label payload regressions."""

from typing import Any

from lxml import etree as ET
import pytest

from farchive import Farchive

from lawvm.corpus_store import resolve_farchive_path
from lawvm.uk_legislation.compiled_effect_facts import uk_compiled_effect_facts
from lawvm.uk_legislation.effect_compiler import compile_effect_to_ir_ops
from lawvm.uk_legislation.effect_source_selection import select_source_for_effect
from lawvm.uk_legislation.effects import UKEffectRecord, load_effects_for_statute_from_archive
from lawvm.uk_legislation.lowering_records import (
    append_source_pathology_filter_lowering_rejections,
)
from lawvm.uk_legislation.source_adjudication import classify_uk_effect_source_pathology
from lawvm.uk_legislation.source_context import evict_source_root_caches
from lawvm.uk_legislation.uk_amendment_replay import _classify_compiled_effect_source_pathology
from lawvm.uk_legislation.uk_grafter import _LEG_NS

_UK_ARCHIVE = resolve_farchive_path("uk_legislation.farchive", explicit_env="LAWVM_UK_LEGISLATION_FARCHIVE_DB")[0]
_DB_PATH = _UK_ARCHIVE

pytestmark = pytest.mark.skipif(
    not _DB_PATH.exists(), reason="UK farchive is not available"
)

def _effect() -> UKEffectRecord:
    return UKEffectRecord(
        effect_id="uk_test_quoted_structural_payload_label",
        effect_type="inserted",
        applied=True,
        requires_applied=True,
        modified="2009-04-01",
        affected_uri="/id/ukpga/1970/9",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="1970",
        affected_number="9",
        affected_provisions="s. 42(7)(g) and word",
        affecting_uri="/id/ukpga/2009/4",
        affecting_class="UnitedKingdomPublicGeneralAct",
        affecting_year="2009",
        affecting_number="4",
        affecting_provisions="Sch. 1 para. 302(d)",
        affecting_title="Corporation Tax Act 2009",
        in_force_dates=[{"date": "2009-04-01", "prospective": "false"}],
    )

def _source_payload(label: str = "“g") -> ET._Element:
    return ET.fromstring(
        f"""
        <P3 xmlns="{_LEG_NS}" id="schedule-1-paragraph-302-d">
          <Pnumber>d</Pnumber>
          <P3para>
            <Text>at the end insert</Text>
            <BlockAmendment>
              <Text>, and</Text>
              <P3><Pnumber>{label}</Pnumber><P3para>
                <Text>sections 109(1), 124(2), 127(2), 178 and 268 of CTA 2009.</Text>
              </P3para></P3>
            </BlockAmendment>
          </P3para>
        </P3>
        """
    )

def test_synthetic_quoted_payload_label_is_normalized_and_not_rejected() -> None:
    lowering: list[dict[str, Any]] = []
    ops = compile_effect_to_ir_ops(
        _effect(),
        _source_payload(),
        lowering_rejections_out=lowering,
    )

    assert len(ops) == 1
    assert ops[0].payload is not None
    assert ops[0].payload.label == "g"
    assert ops[0].payload.text == (
        "sections 109(1), 124(2), 127(2), 178 and 268 of CTA 2009."
    )
    assert any(
        row.get("rule_id") == "uk_effect_quoted_structural_payload_label_normalized"
        and row.get("raw_payload_label") == "“g"
        and row.get("normalized_payload_label") == "g"
        for row in lowering
    )

    facts = uk_compiled_effect_facts(ops=ops, lowering_rejections=lowering)
    assert (
        classify_uk_effect_source_pathology(
            extracted_tag="P3",
            extracted_text="d at the end insert , and “g sections 109(1), 124(2), 127(2), 178 and 268 of CTA 2009.",
            op_actions=facts.op_actions,
            payload_kinds=facts.payload_kinds,
            payload_texts=facts.payload_texts,
            target_paths=facts.target_paths,
            lowering_rule_ids=facts.lowering_rule_ids,
            effect_type=_effect().effect_type,
            is_structural=True,
        )
        == ""
    )
    filter_rows: list[dict[str, Any]] = []
    assert (
        append_source_pathology_filter_lowering_rejections(
            _effect(),
            source_pathology="",
            structural_for_replay=True,
            compiled_ops=ops,
            lowering_rejections_out=filter_rows,
        )
        is False
    )
    assert filter_rows == []

def test_synthetic_quoted_payload_label_negative_does_not_widen_to_target() -> None:
    lowering: list[dict[str, Any]] = []
    ops = compile_effect_to_ir_ops(
        _effect(),
        _source_payload("“h"),
        lowering_rejections_out=lowering,
    )

    assert not any(
        row.get("rule_id") == "uk_effect_quoted_structural_payload_label_normalized"
        for row in lowering
    )
    assert ops
    assert ops[0].payload is not None
    assert ops[0].payload.text != "sections 109(1), 124(2), 127(2), 178 and 268 of CTA 2009."

def test_real_2009_4_quoted_structural_payload_label_replays_as_child_payload() -> None:
    effect_id = "key-b23096de94f6fbb7ffa1e0c1de4f1d4a"
    with Farchive(_DB_PATH, readonly=True) as archive:
        effect = next(
            row
            for row in load_effects_for_statute_from_archive("ukpga/1970/9", archive)
            if row.effect_id == effect_id
        )
        selection = select_source_for_effect(
            effect=effect,
            archive=archive,
            applicability_mode="effective_date_plus_feed_applied",
            extraction_cache={},
            enacted_extraction_cache={},
            effect_diagnostics_out=[],
        )
        lowering: list[dict[str, Any]] = []
        try:
            ops = compile_effect_to_ir_ops(
                effect,
                selection.extracted_el,
                payload_extracted_el=selection.payload_element,
                source_root=selection.source_context.root,
                source_authority_layer=selection.source_context.authority_layer,
                lowering_rejections_out=lowering,
            )
            assert len(ops) == 1
            assert ops[0].payload is not None
            assert ops[0].payload.label == "g"
            assert ops[0].payload.text == (
                "sections 109(1), 124(2), 127(2), 178 and 268 of CTA 2009."
            )
            assert any(
                row.get("rule_id")
                == "uk_effect_quoted_structural_payload_label_normalized"
                for row in lowering
            )
            assert all(
                row.get("rule_id") != "uk_effect_instruction_text_payload_rejected"
                for row in lowering
            )
            assert (
                _classify_compiled_effect_source_pathology(
                    effect=effect,
                    extracted_tag="P3",
                    extracted_text=(
                        "d at the end insert , and “g sections 109(1), 124(2), "
                        "127(2), 178 and 268 of CTA 2009."
                    ),
                    compiled_ops=ops,
                    lowering_rejections=lowering,
                    lowering_rejection_start_index=0,
                    structural_for_replay=True,
                )
                == ""
            )
        finally:
            evict_source_root_caches(selection.source_context.root)
