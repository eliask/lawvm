from __future__ import annotations

from lawvm.core.ir import LegalAddress
from lawvm.uk_legislation.effects import UKEffectRecord
from lawvm.uk_legislation.effect_table_lowering import _uk_definition_pseudo_parent_target
from lawvm.uk_legislation.replay_target_diagnostics import _uk_recovery_target
from lawvm.uk_legislation.source_definition_fragments import (
    _pseudo_definition_base_target,
    _pseudo_definition_child_target_parts,
)
from lawvm.uk_legislation.source_definition_context import _source_definition_child_refined_target
from lawvm.uk_legislation.source_structural_sibling import (
    _structural_sibling_insert_from_source,
    lower_source_structural_sibling_insert,
)
from lawvm.uk_legislation.source_text_reclassifications import _word_level_structural_child_substitution
from lawvm.uk_legislation.table_sources import _uk_repeal_table_explicit_child_structural_targets
from lawvm.uk_legislation.table_selectors import _uk_parent_target_before_table_marker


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
