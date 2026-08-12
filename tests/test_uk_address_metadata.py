from __future__ import annotations

from typing import Any

import pytest
from lxml import etree as ET

from lawvm.core.ir import IRNode, IRStatute, LegalAddress
from lawvm.core.timeline_addresses import legal_address_identity_token
import lawvm.uk_legislation.effect_compiler as effect_compiler_mod
import lawvm.uk_legislation.effect_replace_prelude as effect_replace_prelude_mod
import lawvm.uk_legislation.source_action_inference as source_action_inference_mod
from lawvm.core.semantic_types import IRNodeKind
from lawvm.uk_legislation.effects import UKEffectRecord
from lawvm.uk_legislation.metadata_rewrites import UKUnsupportedMetadataRenumber
from lawvm.uk_legislation.effect_table_lowering import _uk_definition_pseudo_parent_target
from lawvm.uk_legislation.effect_special_lowering import _address_from_serialized_path
from lawvm.uk_legislation.effect_target_prelude import (
    refine_numbered_schedule_entry_repeal_target,
)
from lawvm.uk_legislation.replay_target_diagnostics import _uk_recovery_target
from lawvm.uk_legislation.replay_target_lookup import _target_resolution_address_for_node
from lawvm.uk_legislation.source_definition_fragments import (
    lower_metadata_pseudo_definition_entry_insertions,
    _pseudo_definition_base_target,
    _pseudo_definition_child_target_parts,
)
from lawvm.uk_legislation.source_definition_context import _source_definition_child_refined_target
from lawvm.uk_legislation.source_structural_sibling import (
    _structural_sibling_insert_from_source,
    lower_source_structural_sibling_insert,
)
from lawvm.uk_legislation.substitution_metadata import UKSourceLabelChangingSubstitution
from lawvm.uk_legislation.effect_replace_prelude import plan_replace_effect_prelude
from lawvm.uk_legislation.source_text_reclassifications import _word_level_structural_child_substitution
from lawvm.uk_legislation.table_sources import (
    _uk_repeal_table_explicit_child_structural_targets,
    _uk_table_cell_mentions_target_ancestor_container,
    _uk_table_cell_mentions_target_ancestor_container_address,
)
from lawvm.uk_legislation.table_selectors import _uk_parent_target_before_table_marker


def test_serialized_address_identity_token_round_trips_root_and_ordinals() -> None:
    address = LegalAddress(
        path=(("schedule", "1"), ("paragraph", "4"), ("item", "b")),
        ordinals=((0, 2), (2, 3)),
        root="supplements",
    )

    token = legal_address_identity_token(address)

    assert token == (
        "@supplements schedule:1/paragraph:4/item:b[ordinals:0=2,2=3]"
    )
    assert _address_from_serialized_path(token) == address


def test_serialized_address_identity_token_rejects_malformed_ordinals() -> None:
    for token in (
        "section:1[ordinals:0]",
        "section:1[ordinals:1=0]",
        "section:1[ordinals:2=1,1=2]",
    ):
        with pytest.raises(ValueError):
            _address_from_serialized_path(token)


def test_replace_prelude_projection_preserves_sparse_identity(monkeypatch) -> None:
    source_target = LegalAddress(
        path=(("schedule", "1"), ("paragraph", "4"), ("item", "b")),
        root="supplements",
        ordinals=((0, 2), (2, 3)),
    )
    replacement_target = LegalAddress(
        path=(("schedule", "1"), ("paragraph", "4"), ("item", "c")),
        root="supplements",
        ordinals=((0, 2), (2, 1)),
    )
    substitution = UKSourceLabelChangingSubstitution(
        source_ref="Sch. 1 para. 4(b)",
        source_target=source_target,
        replacement_ref="Sch. 1 para. 4(c)",
        replacement_target=replacement_target,
    )
    monkeypatch.setattr(
        effect_replace_prelude_mod,
        "_source_label_changing_substitution_series",
        lambda _effect_type, _target_refs: (substitution,),
    )
    effect = UKEffectRecord(
        effect_id="uk_test_replace_prelude_identity",
        effect_type="substituted for Sch. 1 para. 4(b)",
        applied=True,
        requires_applied=True,
        modified="2025-01-01",
        affected_uri="/id/ukpga/2020/1",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="2020",
        affected_number="1",
        affected_provisions="Sch. 1 para. 4(c)",
        affecting_uri="/id/uksi/2025/1",
        affecting_class="UnitedKingdomStatutoryInstrument",
        affecting_year="2025",
        affecting_number="1",
        affecting_provisions="reg. 1",
        affecting_title="Test Regulations",
    )
    records: list[dict[str, Any]] = []

    plan_replace_effect_prelude(
        effect=effect,
        original_targets_str=["Sch. 1 para. 4(c)"],
        extracted_el=None,
        extracted_text=None,
        source_parent_substitution_range_payload=None,
        lowering_rejections_out=records,
    )

    substitutions = records[0]["substitutions"]
    assert isinstance(substitutions, list)
    assert substitutions[0]["source_target"] == (
        "@supplements schedule:1/paragraph:4/item:b[ordinals:0=2,2=3]"
    )
    assert substitutions[0]["replacement_target"] == (
        "@supplements schedule:1/paragraph:4/item:c[ordinals:0=2,2=1]"
    )


def test_missing_action_renumber_rejection_projection_preserves_sparse_identity(
    monkeypatch,
) -> None:
    source_target = LegalAddress(
        path=(("section", "1"), ("subsection", "1"), ("paragraph", "a")),
        root="body",
        ordinals=((0, 2), (2, 3)),
    )
    destination = LegalAddress(
        path=(("section", "1"), ("subsection", "1"), ("paragraph", "b")),
        root="body",
        ordinals=((0, 2), (2, 1)),
    )
    monkeypatch.setattr(
        source_action_inference_mod,
        "_uk_unsupported_metadata_renumber_rejection",
        lambda _effect: UKUnsupportedMetadataRenumber(
            source_target=source_target,
            destination=destination,
            rule_id="uk_effect_metadata_unsupported_renumber_rejected",
            reason_code="explicit_effect_metadata_unsupported_renumber_shape",
            reason="test witness",
        ),
    )
    effect = UKEffectRecord(
        effect_id="uk_test_unsupported_renumber_identity",
        effect_type="renumbered as something unsupported",
        applied=True,
        requires_applied=True,
        modified="2025-01-01",
        affected_uri="/id/ukpga/2020/1",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="2020",
        affected_number="1",
        affected_provisions="s. 1(1)(a)",
        affecting_uri="/id/uksi/2025/1",
        affecting_class="UnitedKingdomStatutoryInstrument",
        affecting_year="2025",
        affecting_number="1",
        affecting_provisions="reg. 1",
        affecting_title="Test Regulations",
    )
    records: list[dict[str, Any]] = []

    source_action_inference_mod.append_no_supported_action_rejection(
        effect=effect,
        effect_type="",
        extracted_el=None,
        extracted_text=None,
        lowering_rejections_out=records,
    )

    assert records[0]["source_target"] == (
        "@body section:1/subsection:1/paragraph:a[ordinals:0=2,2=3]"
    )
    assert records[0]["destination"] == (
        "@body section:1/subsection:1/paragraph:b[ordinals:0=2,2=1]"
    )


def test_source_definition_projection_preserves_target_identity_token() -> None:
    target = LegalAddress(
        path=(
            ("section", "10"),
            ("subsection", "1"),
            ("paragraph", "defn"),
            ("paragraph", "term"),
        ),
        root="body",
        ordinals=((0, 2), (1, 3)),
    )
    effect = UKEffectRecord(
        effect_id="uk_test_definition_projection_identity",
        effect_type="words inserted",
        applied=True,
        requires_applied=True,
        modified="2025-01-01",
        affected_uri="/id/ukpga/2020/1",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="2020",
        affected_number="1",
        affected_provisions="s. 10(1)",
        affecting_uri="/id/uksi/2025/1",
        affecting_class="UnitedKingdomStatutoryInstrument",
        affecting_year="2025",
        affecting_number="1",
        affecting_provisions="reg. 1",
        affecting_title="Test Regulations",
        in_force_dates=[{"date": "2025-01-01", "prospective": "false"}],
    )
    extracted_el = ET.fromstring(
        """
        <P3 xmlns="http://www.legislation.gov.uk/namespaces/legislation">
          <Text>after the definition of “term” insert— “new term” means a new term;</Text>
        </P3>
        """
    )
    records: list[dict[str, object]] = []

    result = lower_metadata_pseudo_definition_entry_insertions(
        effect=effect,
        action="insert",
        target=target,
        target_ref="s. 10(1) defn term",
        extracted_el=extracted_el,
        extracted_text="after the definition of “term” insert— “new term” means a new term;",
        lowering_rejections_out=records,
    )

    assert result is not None
    assert records[0]["original_target"] == (
        "@body section:10/subsection:1/paragraph:defn/paragraph:term[ordinals:0=2,1=3]"
    )
    assert records[0]["target"] == "@body section:10/subsection:1[ordinals:0=2,1=3]"


def test_target_prelude_repeal_projection_preserves_root_and_parent_ordinals() -> None:
    target = LegalAddress(
        path=(("schedule", "2"), ("part", "2")),
        root="supplements",
        ordinals=((0, 2), (1, 3)),
    )
    effect = UKEffectRecord(
        effect_id="uk_test_target_prelude_identity",
        effect_type="",
        applied=True,
        requires_applied=True,
        modified="2025-01-01",
        affected_uri="/id/ukpga/2020/1",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="2020",
        affected_number="1",
        affected_provisions="Sch. 2 Pt. 2",
        affecting_uri="/id/uksi/2025/1",
        affecting_class="UnitedKingdomStatutoryInstrument",
        affecting_year="2025",
        affecting_number="1",
        affecting_provisions="reg. 1",
        affecting_title="Test Regulations",
    )
    records: list[dict[str, object]] = []

    refined = refine_numbered_schedule_entry_repeal_target(
        effect=effect,
        action="repeal",
        t_str="Sch. 2 Pt. 2",
        target=target,
        extracted_el=None,
        extracted_text=(
            "Part 2 of Schedule 2 is amended by omitting the entry in relation "
            "to Traffic Commissioner (numbered 86)."
        ),
        lowering_rejections_out=records,
    )

    assert refined == LegalAddress(
        path=(("schedule", "2"), ("part", "2"), ("paragraph", "86")),
        root="supplements",
        ordinals=((0, 2), (1, 3)),
    )
    row = next(
        item
        for item in records
        if item["rule_id"] == "uk_effect_numbered_schedule_entry_repeal_target_refined"
    )
    assert row["original_target"] == "@supplements schedule:2/part:2[ordinals:0=2,1=3]"
    assert row["refined_target"] == (
        "@supplements schedule:2/part:2/paragraph:86[ordinals:0=2,1=3]"
    )


def test_compile_rejects_path_only_anchor_when_target_has_duplicate_ordinal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A legacy display anchor cannot authorize an ambiguous duplicate write."""

    extracted_el = ET.fromstring(
        """
        <P3 xmlns="http://www.legislation.gov.uk/namespaces/legislation" id="section-127-7-source">
          <Pnumber>b</Pnumber>
          <P3para><Text>b after paragraph (b) insert , or c inserted condition.</Text></P3para>
        </P3>
        """
    )
    effect = UKEffectRecord(
        effect_id="uk_test_ordinal_anchor_scope_guard",
        effect_type="words inserted",
        applied=True,
        requires_applied=True,
        modified="2017-04-06",
        affected_uri="/id/ukpga/2012/5/section/127/subsection/7",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="2012",
        affected_number="5",
        affected_provisions="s. 127(7)",
        affecting_uri="/id/ukpga/2017/2",
        affecting_class="UnitedKingdomPublicGeneralAct",
        affecting_year="2017",
        affecting_number="2",
        affecting_provisions="Sch. 2 para. 17(8)(b)",
        affecting_title="Savings (Government Contributions) Act 2017",
        in_force_dates=[],
    )
    duplicate_target = LegalAddress(
        path=(("section", "127"), ("subsection", "7")),
        ordinals=((0, 2),),
        root="body",
    )
    monkeypatch.setattr(
        effect_compiler_mod,
        "_parse_affected_target",
        lambda _reference: duplicate_target,
    )
    monkeypatch.setattr(
        effect_compiler_mod,
        "_source_after_paragraph_insert_connector_sibling",
        lambda **_kwargs: {
            "rule_id": "uk_effect_after_paragraph_insert_connector_sibling_lowered",
            "anchor_target": "section:127/subsection:7/paragraph:b",
            "anchor_patch": ", or",
            "payload": {
                "kind": "paragraph",
                "label": "c",
                "text": "inserted condition",
                "target": "section:127/subsection:7/paragraph:c",
            },
        },
    )
    lowering_records: list[dict[str, object]] = []

    ops = effect_compiler_mod.compile_effect_to_ir_ops(
        effect,
        extracted_el,
        sequence=0,
        lowering_rejections_out=lowering_records,
    )

    assert ops == []
    assert any(
        row.get("reason_code") == "typed_anchor_target_scope_mismatch"
        and row.get("blocking") is True
        for row in lowering_records
    )


def test_definition_child_refinement_preserves_root_and_parent_ordinal() -> None:
    target = LegalAddress(
        path=(("section", "48"), ("paragraph", "a")),
        ordinals=((0, 2), (1, 3)),
        root="supplements",
    )

    refined = _source_definition_child_refined_target(
        target=target,
        fragment={
            "rule_id": "uk_effect_source_parent_definition_child_after_quoted_anchor_insert_text_patch",
            "source_child_label": "a",
        },
    )

    assert refined == LegalAddress(
        path=(("section", "48"),),
        ordinals=((0, 2),),
        root="supplements",
    )


def test_word_level_child_refinement_preserves_root_and_ancestor_ordinals() -> None:
    target = LegalAddress(
        path=(("section", "48"), ("subsection", "1")),
        ordinals=((0, 2), (1, 3)),
        root="supplements",
    )

    result = _word_level_structural_child_substitution(
        effect_type="words substituted",
        extracted_text="for paragraph (a) substitute— a new operative rule",
        target=target,
    )

    assert result is not None
    _detail, refined = result
    assert refined == LegalAddress(
        path=(("section", "48"), ("subsection", "1"), ("paragraph", "a")),
        ordinals=((0, 2), (1, 3)),
        root="supplements",
    )


def test_source_sibling_insert_preserves_root_and_ordinal_witness() -> None:
    target = LegalAddress(
        path=(("schedule", "1"), ("paragraph", "4")),
        ordinals=((0, 2), (1, 3)),
        root="supplements",
    )

    detail = _structural_sibling_insert_from_source(
        extracted_text="after paragraph (4), insert— a a new item",
        target=target,
    )

    assert detail is not None
    assert detail["new_target"] == "@supplements schedule:1/paragraph:4/item:a"


def test_lowered_source_sibling_carrier_preserves_root_and_ancestor_ordinals() -> None:
    target = LegalAddress(
        path=(("schedule", "1"), ("paragraph", "4")),
        ordinals=((0, 2), (1, 3)),
        root="supplements",
    )
    effect = UKEffectRecord(
        effect_id="uk_test_metadata_source_sibling",
        effect_type="words inserted",
        applied=True,
        requires_applied=False,
        modified="2026-01-01",
        affected_uri="/id/ukpga/2020/1",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="2020",
        affected_number="1",
        affected_provisions=str(target),
        affecting_uri="/id/ukpga/2026/1",
        affecting_class="UnitedKingdomPublicGeneralAct",
        affecting_year="2026",
        affecting_number="1",
        affecting_provisions="s. 1",
        affecting_title="Test Act",
    )

    lowered = lower_source_structural_sibling_insert(
        effect=effect,
        effect_type="words inserted",
        curr_action="insert",
        target=target,
        content_ir=None,
        target_ref=str(target),
        extracted_el=None,
        extracted_text="after paragraph (4), insert— a a new item",
        lowering_rejections_out=[],
    )

    assert lowered.target == LegalAddress(
        path=(("schedule", "1"), ("paragraph", "4"), ("item", "a")),
        ordinals=((0, 2), (1, 3)),
        root="supplements",
    )


def test_table_marker_parent_refinement_preserves_root_and_prefix_ordinals() -> None:
    target = LegalAddress(
        path=(("section", "98"), ("subsection", "1"), ("table", "1"), ("row", "2")),
        ordinals=((0, 2), (1, 3), (2, 4), (3, 5)),
        root="supplements",
    )

    assert _uk_parent_target_before_table_marker(target) == LegalAddress(
        path=(("section", "98"), ("subsection", "1")),
        ordinals=((0, 2), (1, 3)),
        root="supplements",
    )


def test_table_ancestor_candidates_preserve_explicit_root_and_prefix_ordinals(
    monkeypatch,
) -> None:
    target = LegalAddress(
        path=(
            ("section", "98"),
            ("subsection", "1"),
            ("paragraph", "a"),
        ),
        ordinals=((0, 2), (1, 3), (2, 4)),
        root="supplements",
    )
    captured: list[LegalAddress] = []

    def _capture(_cell_text: str, *, target: LegalAddress, affected_year: str) -> bool:
        captured.append(target)
        return True

    monkeypatch.setattr(
        "lawvm.uk_legislation.table_sources._uk_table_cell_mentions_target",
        _capture,
    )

    assert _uk_table_cell_mentions_target_ancestor_container(
        "section 98",
        target=target,
        affected_year="2020",
    ) == "@supplements section:98"
    assert captured[0] == LegalAddress(
        path=(("section", "98"),),
        ordinals=((0, 2),),
        root="supplements",
    )


def test_table_ancestor_typed_carrier_preserves_root_and_prefix_ordinals() -> None:
    target = LegalAddress(
        path=(("schedule", "7"), ("paragraph", "32")),
        ordinals=((0, 2), (1, 4)),
        root="body",
    )

    ancestor = _uk_table_cell_mentions_target_ancestor_container_address(
        "Schedule 7.",
        target=target,
        affected_year="2020",
    )

    assert ancestor == LegalAddress(
        path=(("schedule", "7"),),
        ordinals=((0, 2),),
        root="body",
    )


def test_target_resolution_diagnostic_preserves_recovery_root() -> None:
    schedule = IRNode(kind=IRNodeKind.SCHEDULE, label="1")
    statute = IRStatute(
        statute_id="ukpga/2020/1",
        title="Test Act",
        body=IRNode(kind=IRNodeKind.BODY),
        supplements=(schedule,),
    )

    assert _target_resolution_address_for_node(
        statute,
        schedule,
        path_resolver=lambda _node: (("schedule", "1"),),
        root_selector="supplements",
    ) == "@supplements schedule:1"


def test_target_resolution_diagnostic_infers_supplements_root_for_legacy_callers() -> None:
    """A direct diagnostic helper must not erase a selected forest root."""
    schedule = IRNode(kind=IRNodeKind.SCHEDULE, label="1")
    statute = IRStatute(
        statute_id="ukpga/2020/1",
        title="Test Act",
        body=IRNode(kind=IRNodeKind.BODY),
        supplements=(schedule,),
    )

    assert _target_resolution_address_for_node(
        statute,
        schedule,
        path_resolver=None,
    ) == "@supplements schedule:1"

def test_definition_pseudo_parent_refinement_preserves_root_and_prefix_ordinals() -> None:
    target = LegalAddress(
        path=(("section", "167"), ("paragraph", "defn")),
        ordinals=((0, 2), (1, 3)),
        root="supplements",
    )

    assert _uk_definition_pseudo_parent_target(target) == LegalAddress(
        path=(("section", "167"),),
        ordinals=((0, 2),),
        root="supplements",
    )


def test_replay_recovery_prefix_preserves_root_and_prefix_ordinals() -> None:
    target = LegalAddress(
        path=(("schedule", "1"), ("part", "2"), ("paragraph", "4"), ("item", "a")),
        ordinals=((0, 2), (1, 3), (2, 4), (3, 5)),
        root="supplements",
    )

    assert _uk_recovery_target(target, target.path[:-1]) == LegalAddress(
        path=(("schedule", "1"), ("part", "2"), ("paragraph", "4")),
        ordinals=((0, 2), (1, 3), (2, 4)),
        root="supplements",
    )


def test_pseudo_definition_base_refinement_preserves_root_and_prefix_ordinals() -> None:
    target = LegalAddress(
        path=(("schedule", "1"), ("paragraph", "defn"), ("paragraph", "term")),
        ordinals=((0, 2), (1, 3), (2, 4)),
        root="supplements",
    )

    assert _pseudo_definition_base_target(target) == LegalAddress(
        path=(("schedule", "1"),),
        ordinals=((0, 2),),
        root="supplements",
    )


def test_pseudo_definition_child_parts_preserve_root_and_prefix_ordinals() -> None:
    target = LegalAddress(
        path=(
            ("schedule", "1"),
            ("paragraph", "defn"),
            ("paragraph", "term"),
            ("paragraph", "a"),
        ),
        ordinals=((0, 2), (1, 3), (2, 4), (3, 5)),
        root="supplements",
    )

    parts = _pseudo_definition_child_target_parts(target)

    assert parts is not None
    assert parts.base_target == LegalAddress(
        path=(("schedule", "1"),),
        ordinals=((0, 2),),
        root="supplements",
    )


def test_table_child_target_expansion_preserves_root_and_parent_ordinals() -> None:
    parent = LegalAddress(
        path=(("section", "98"), ("subsection", "1")),
        ordinals=((0, 2), (1, 3)),
        root="supplements",
    )

    targets = _uk_repeal_table_explicit_child_structural_targets(
        "and paragraphs (a) and (b)",
        parent_target=parent,
    )

    assert targets == (
        LegalAddress(
            path=(("section", "98"), ("subsection", "1"), ("paragraph", "a")),
            ordinals=((0, 2), (1, 3)),
            root="supplements",
        ),
        LegalAddress(
            path=(("section", "98"), ("subsection", "1"), ("paragraph", "b")),
            ordinals=((0, 2), (1, 3)),
            root="supplements",
        ),
    )
