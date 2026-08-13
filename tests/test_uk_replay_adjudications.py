"""UK replay adjudication emission tests."""
from __future__ import annotations
from dataclasses import replace as dc_replace
import json
from lxml import etree as ET
from pathlib import Path
from typing import Any, cast

import pytest

from lawvm.core.adjudication_evidence import adjudication_finding_evidence_rows
from lawvm.core.ir import IRStatute, LegalAddress, LegalOperation, OperationSource, TextPatchKindEnum, TextPatchSpec, TextSelector, StructuralAction
from lawvm.core.mutation_events import MutationEvent
from lawvm.core.statute_tree_paths import root_statute_tree_path, statute_forest_root_path
from lawvm.core.timeline_addresses import legal_address_identity_token
from lawvm.core.tree_ops import TreeInvariantViolation

from lawvm.core.ir import IRNode
from lawvm.core.semantic_types import FacetKind, IRNodeKind
from lawvm.replay_adjudication import CompileAdjudication
from lawvm.uk_legislation.definition_anchors import _uk_definition_term_lexical_variants
from lawvm.uk_legislation.effect_payload_normalization import prepare_uk_operation_payload_node
from lawvm.uk_legislation.apply_rebuild import (
    uk_insert_child_sorted_cow,
    uk_insert_node_at_index_cow,
    uk_ir_node_kind,
)
from lawvm.uk_legislation.nlp_parser import US
from lawvm.uk_legislation.ordinals import _uk_ordinal_to_int
from lawvm.uk_legislation.replay_text_apply import (
    _collect_descendant_paths_by_label_and_kinds,
    _delete_source_carried_child_text,
    _definition_child_insert_payload,
    _find_descendant_path_by_kind_label,
    _find_text_range_start_index,
    _insert_at_end_of_definition_text,
    _insert_after_definition_text,
    _remove_trailing_context_word,
    _rewrite_after_anchor_to_before_final_word_text,
    _rewrite_after_anchor_to_end_text,
    _rewrite_anchor_in_definition_entry_text,
    _rewrite_definition_entry_text,
    _rewrite_definition_range_text,
    _rewrite_definition_range_to_end_text,
    _rewrite_each_anchor_in_definition_entry_text,
    _rewrite_flat_definition_child_inner_text,
    _rewrite_flat_definition_child_ordinal_text,
)
from lawvm.uk_legislation.replay_state import NodeLookupResult
from lawvm.uk_legislation.replay_target_gaps import uk_item_order_shape_gap
from lawvm.uk_legislation.replay_conserved import replay_uk_ops_conserved
from lawvm.uk_legislation.replay_table_geometry import UKTableRowInsertResolution
import lawvm.uk_legislation.replay_table_apply as replay_table_apply
from lawvm.uk_legislation.source_adjudication import classify_uk_replay_adjudication_bucket
from lawvm.uk_legislation.uk_amendment_replay import (
    UKReplayExecutor,
    UKReplayPipeline,
    UKEffectRecord,
    compile_effect_to_ir_ops,
    _prepare_replay_uk_ops,
    replay_uk_ops,
)


def _body_path(path: tuple[tuple[str, str], ...]) -> tuple[tuple[str, str], ...]:
    return root_statute_tree_path(path, root="body")


def _supplements_path(path: tuple[tuple[str, str], ...]) -> tuple[tuple[str, str], ...]:
    return root_statute_tree_path(path, root="supplements")


def _base_statute() -> IRStatute:
    return IRStatute(
        statute_id="ukpga/2000/1",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="Section one."),),
        ),
        supplements=(),
    )


def _base_statute_with_schedule_1() -> IRStatute:
    return IRStatute(
        statute_id="ukpga/2000/1",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="Section one."),),
        ),
        supplements=(IRNode(kind=IRNodeKind.SCHEDULE, label="1", text="Existing schedule."),),
    )


def _base_statute_sections_1_2() -> IRStatute:
    return IRStatute(
        statute_id="ukpga/2000/1",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(kind=IRNodeKind.SECTION, label="1", text="Section one."),
                IRNode(kind=IRNodeKind.SECTION, label="2", text="Section two."),
            ),
        ),
        supplements=(),
    )


def _source() -> OperationSource:
    return OperationSource(
        statute_id="ukpga/2026/1",
        title="Amending Act",
    )


def _schedule_entry_statute() -> IRStatute:
    return IRStatute(
        statute_id="ukpga/2000/1",
        title="Test Act",
        body=IRNode(kind=IRNodeKind.BODY, children=()),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="1",
                children=(
                    IRNode(kind=IRNodeKind.SCHEDULE_ENTRY, text="Alpha entry"),
                    IRNode(kind=IRNodeKind.SCHEDULE_ENTRY, text="Beta entry"),
                ),
            ),
        ),
    )


def _duplicate_text_statute() -> IRStatute:
    shared_text = " ".join(["same", "text"] * 45)
    return IRStatute(
        statute_id="ukpga/2000/1",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text=shared_text),
                IRNode(kind=IRNodeKind.SECTION, label="2", text=shared_text),),
        ),
        supplements=(),
    )


def test_replay_honors_explicit_sibling_ordinal_through_replace() -> None:
    """An ordinal selects the requested duplicate before the EID fast path."""

    statute = IRStatute(
        statute_id="ukpga/2000/1",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(kind=IRNodeKind.SECTION, label="1", text="first section."),
                IRNode(kind=IRNodeKind.SECTION, label="1", text="second section."),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute)
    first_target = LegalAddress(
        path=(("section", "1"),),
        ordinals=((0, 1),),
    )
    second_target = LegalAddress(
        path=(("section", "1"),),
        ordinals=((0, 2),),
    )

    first, first_parent, first_index = executor._find_node_by_target(first_target)
    second, second_parent, second_index = executor._find_node_by_target(second_target)
    assert first is not None and first.text == "first section."
    assert second is not None and second.text == "second section."
    assert first_parent is executor.statute.body
    assert second_parent is executor.statute.body
    assert first_index == 0
    assert second_index == 1
    # Distinct sparse ordinals must not collide in the resolver cache.
    assert len(executor._target_lookup_cache) == 2

    op = LegalOperation(
        op_id="uk-test-duplicate-section-ordinal-replace",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=second_target,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="changed second."),
        source=_source(),
    )
    executor.apply_op(op)

    assert executor.statute.body.children[0].text == "first section."
    assert executor.statute.body.children[1].text == "changed second."


def test_repealed_prefix_tracking_preserves_duplicate_ordinals_and_roots() -> None:
    """A repealed occurrence covers only its typed occurrence and compartment."""

    executor = UKReplayExecutor(_base_statute())
    repealed = LegalAddress(
        path=(("section", "1"),),
        ordinals=((0, 1),),
        root="body",
    )
    same_occurrence_child = LegalAddress(
        path=(("section", "1"), ("subsection", "1")),
        ordinals=((0, 1), (1, 1)),
        root="body",
    )
    other_occurrence_child = LegalAddress(
        path=(("section", "1"), ("subsection", "1")),
        ordinals=((0, 2), (1, 1)),
        root="body",
    )
    supplements_child = LegalAddress(
        path=(("section", "1"), ("subsection", "1")),
        ordinals=((0, 1), (1, 1)),
        root="supplements",
    )

    executor._record_repealed_target(repealed)

    assert executor._target_under_repealed_prefix(same_occurrence_child) is True
    assert executor._target_under_repealed_prefix(other_occurrence_child) is False
    assert executor._target_under_repealed_prefix(supplements_child) is False


def test_replay_recovery_adjudications_preserve_duplicate_ordinal_identity() -> None:
    """Recovery evidence identifies the ordinal-selected node below a Part."""

    statute = IRStatute(
        statute_id="ukpga/2000/1",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.PART,
                    label="I",
                    children=(
                        IRNode(kind=IRNodeKind.SECTION, label="1", text="first."),
                        IRNode(kind=IRNodeKind.SECTION, label="1", text="second."),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    adjudications: list[CompileAdjudication] = []
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)
    target = LegalAddress(
        path=(("section", "1"),),
        ordinals=((0, 2),),
    )
    op = LegalOperation(
        op_id="uk-test-part-wrapper-ordinal-replace",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=target,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="changed."),
        source=_source(),
    )

    executor.apply_op(op)

    assert executor.statute.body.children[0].children[0].text == "first."
    assert executor.statute.body.children[0].children[1].text == "changed."
    identity = "part:I/section:1[ordinals:1=2]"
    recursive = [
        row
        for row in adjudications
        if row.kind == "uk_replay_target_resolved_by_recursive_descent"
    ]
    assert recursive
    assert recursive[0].detail["target"] == "section:1[ordinals:0=2]"
    assert recursive[0].detail["recovered_target"] == identity
    assert recursive[0].detail["target_resolution"]["source_target"] == (
        "section:1[ordinals:0=2]"
    )
    assert recursive[0].detail["target_resolution"]["selected_target"] == identity
    physical = [
        row
        for row in adjudications
        if row.kind == "uk_replay_target_physical_path_bound"
    ]
    assert physical
    assert physical[0].detail["target_resolution"]["selected_target"] == identity


def test_replay_honors_explicit_schedule_root_ordinal() -> None:
    """Duplicate schedule labels remain addressable in the supplements root."""

    statute = IRStatute(
        statute_id="ukpga/2000/1",
        title="Test Act",
        body=IRNode(kind=IRNodeKind.BODY, label=None, text="", children=()),
        supplements=(
            IRNode(kind=IRNodeKind.SCHEDULE, label="1", text="first schedule."),
            IRNode(kind=IRNodeKind.SCHEDULE, label="1", text="second schedule."),
        ),
    )
    executor = UKReplayExecutor(statute)
    rooted_target = LegalAddress(
        path=(("schedule", "1"),),
        root="supplements",
        ordinals=((0, 2),),
    )
    legacy_target = LegalAddress(
        path=(("schedule", "1"),),
        ordinals=((0, 2),),
    )

    rooted, rooted_parent, rooted_index = executor._find_node_by_target(rooted_target)
    legacy, legacy_parent, legacy_index = executor._find_node_by_target(legacy_target)
    assert rooted is executor.statute.supplements[1]
    assert legacy is executor.statute.supplements[1]
    assert rooted_parent is None
    assert legacy_parent is None
    assert rooted_index == 1
    assert legacy_index == 1


def test_conserved_partition_keeps_same_id_prepare_rejection_positional() -> None:
    """A filtered duplicate id must not consume a sibling's landed outcome."""

    malformed = LegalOperation(
        op_id="uk-test-same-id-prepare-then-land",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=cast(LegalAddress, object()),
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="must not land."),
        source=_source(),
    )
    landed = LegalOperation(
        op_id=malformed.op_id,
        sequence=2,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "1"),)),
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="landed."),
        source=_source(),
    )
    adjudications: list[CompileAdjudication] = []

    result = replay_uk_ops_conserved(
        _base_statute(),
        [malformed, landed],
        adjudications_out=adjudications,
    )

    assert result.applied_ops == (landed,)
    assert len(result.skipped_items) == 1
    skipped = result.skipped_items[0]
    assert skipped.item is malformed
    assert skipped.reason_code == "uk_replay_malformed_target_address"
    assert result.statute.body.children[0].text == "landed."
    assert [row.kind for row in adjudications] == [
        "uk_replay_malformed_target_address",
    ]


def test_replay_uk_ops_can_emit_core_mutation_event_for_node_replace() -> None:
    mutation_events: list[MutationEvent] = []
    op = LegalOperation(
        op_id="uk-test-replace-section-1",
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "1"),)),
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="Replacement text."),
        source=_source(),
        sequence=1,
    )

    replayed = replay_uk_ops(_base_statute(), [op], mutation_events_out=mutation_events)

    assert replayed.body.children[0].text == "Replacement text."
    assert len(mutation_events) == 1
    event = mutation_events[0]
    assert event.op_id == "uk-test-replace-section-1"
    assert event.source_statute == "ukpga/2026/1"
    assert event.action == "replace"
    assert event.helper == "_replace_node_in_statute"
    assert event.outcome == "replaced_node"
    assert event.resolved_target_path == _body_path((("section", "1"),))
    assert event.parent_path == _body_path(())
    assert event.replaced_paths == (_body_path((("section", "1"),)),)
    assert event.created_paths == ()
    assert event.removed_paths == ()


def test_replay_uk_ops_records_content_payload_replace_as_node_replacement() -> None:
    mutation_events: list[MutationEvent] = []
    statute = IRStatute(
        statute_id="ukpga/2000/1",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="1",
                    text="Old section lead.",
                    children=(IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="Child text."),),
                ),
            ),
        ),
    )
    op = LegalOperation(
        op_id="uk-test-replace-section-1-content",
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "1"),)),
        payload=IRNode(kind=IRNodeKind.CONTENT, text="Replacement section lead."),
        source=_source(),
        sequence=1,
    )

    replayed = replay_uk_ops(statute, [op], mutation_events_out=mutation_events)

    section = replayed.body.children[0]
    assert section.text == "Replacement section lead."
    assert section.children == (IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="Child text."),)
    assert len(mutation_events) == 1
    event = mutation_events[0]
    assert event.op_id == "uk-test-replace-section-1-content"
    assert event.helper == "_replace_node_in_statute"
    assert event.outcome == "replaced_node"
    assert event.resolved_target_path == _body_path((("section", "1"),))
    assert event.replaced_paths == (_body_path((("section", "1"),)),)


def test_replay_uk_ops_rescans_invariants_after_label_changing_replace() -> None:
    statute = IRStatute(
        statute_id="ukpga/2000/1",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(kind=IRNodeKind.SECTION, label="1", text="Section one."),
                IRNode(kind=IRNodeKind.SECTION, label="2", text="Section two."),
            ),
        ),
    )
    adjudications: list[CompileAdjudication] = []
    mutation_events: list[MutationEvent] = []
    op = LegalOperation(
        op_id="uk-test-label-changing-replace",
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "1"),)),
        payload=IRNode(kind=IRNodeKind.SECTION, label="2", text="Replacement section."),
        source=_source(),
        sequence=1,
    )

    replayed = replay_uk_ops(
        statute,
        [op],
        adjudications_out=adjudications,
        mutation_events_out=mutation_events,
    )

    assert [child.label for child in replayed.body.children] == ["2", "2"]
    invariant_adjudication = next(
        adjudication
        for adjudication in adjudications
        if adjudication.kind == "uk_replay_tree_invariant_violation"
    )
    assert "duplicate section:2" in str(invariant_adjudication.detail["violation"])
    assert invariant_adjudication.detail["mutation_event_helper"] == "_replace_node_in_statute"
    assert invariant_adjudication.detail["mutation_event_outcome"] == "replaced_node"
    assert invariant_adjudication.detail["mutation_event_touched_paths"] == (
        (("section", "2"),),
        (("section", "1"),),
    )


def _sort_order_statute() -> IRStatute:
    return IRStatute(
        statute_id="ukpga/2000/1",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                # Deliberately out of canonical label order; source inserts section:3 here.
                IRNode(kind=IRNodeKind.SECTION, label="2", text="Section two."),
                IRNode(kind=IRNodeKind.SECTION, label="1", text="Section one."),
            ),
        ),
    )


def _insertion_anchor_witness_attrs(
    *,
    preceding_eid: str,
    target: LegalAddress | None = None,
) -> dict[str, Any]:
    """Build a payload sidecar witness carrying a source insertion anchor.

    Mirrors the dict shape that ``_witness_for_op`` rehydrates; the required
    ``effect_witness``/``extraction_witness``/``target_expansion_witness`` keys
    are present so the witness is recognised, and the insertion anchor records a
    source-declared position (the source-order evidence the downgrade requires).
    """
    from lawvm.uk_legislation.witness_sidecars import _lowered_witness_to_payload_data
    from lawvm.uk_legislation.witnesses import (
        UKApplicabilityWitness,
        UKEffectWitness,
        UKInsertionAnchorWitness,
        UKLoweredOperationWitness,
        UKProvisionExtractionWitness,
        UKTargetExpansionWitness,
    )

    witness = UKLoweredOperationWitness(
        op_id="uk-test-sort-order-observation",
        sequence=1,
        action=StructuralAction.INSERT,
        target=target or LegalAddress(path=(("section", "3"),)),
        payload=None,
        source=_source(),
        effect_witness=UKEffectWitness(
            effect_id="e1",
            affected_provisions_raw="",
            affecting_provisions_raw="",
            effect_type_raw="inserted",
            comments_raw="",
            authority_layer="EFFECT_FEED_INDEX",
            applicability=UKApplicabilityWitness(
                effective_date=None,
                in_force_dates=(),
                requires_applied=False,
                applied=False,
                effect_type_raw="inserted",
            ),
        ),
        extraction_witness=UKProvisionExtractionWitness(
            effect_id="e1",
            authority_layer="EFFECT_FEED_INDEX",
            extracted_tag=None,
            extracted_text="",
            extracted_source_present=True,
            metadata_fallback_used=False,
            extraction_failure_kind=None,
        ),
        target_expansion_witness=UKTargetExpansionWitness(
            original_ref="s. 3",
            expanded_refs=(),
            expansion_source="effect",
        ),
        text_rewrite_witness=None,
        insertion_anchor_witness=UKInsertionAnchorWitness(
            preceding_eid=preceding_eid,
            anchor_source="effect",
        ),
    )
    return {"rewrite_witness": _lowered_witness_to_payload_data(witness)}


def _structured_tail_witness_attrs(
    *,
    target: LegalAddress,
    trim_selector: str,
    source_anchor: str,
    trim_mode: str,
) -> dict[str, Any]:
    """Build the typed source-tail carrier used by replay recovery tests."""
    from lawvm.uk_legislation.witness_sidecars import _lowered_witness_to_payload_data
    from lawvm.uk_legislation.witnesses import (
        UKApplicabilityWitness,
        UKEffectWitness,
        UKLoweredOperationWitness,
        UKProvisionExtractionWitness,
        UKStructuredTailSubstitutionWitness,
        UKTargetExpansionWitness,
    )

    witness = UKLoweredOperationWitness(
        op_id="uk-test-structured-tail",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=target,
        payload=None,
        source=_source(),
        effect_witness=UKEffectWitness(
            effect_id="structured-tail",
            affected_provisions_raw="",
            affecting_provisions_raw="",
            effect_type_raw="words substituted",
            comments_raw="",
            authority_layer="EFFECT_FEED_INDEX",
            applicability=UKApplicabilityWitness(
                effective_date=None,
                in_force_dates=(),
                requires_applied=False,
                applied=False,
                effect_type_raw="words substituted",
            ),
        ),
        extraction_witness=UKProvisionExtractionWitness(
            effect_id="structured-tail",
            authority_layer="EFFECT_FEED_INDEX",
            extracted_tag=None,
            extracted_text="",
            extracted_source_present=True,
            metadata_fallback_used=False,
            extraction_failure_kind=None,
        ),
        target_expansion_witness=UKTargetExpansionWitness(
            original_ref="",
            expanded_refs=(),
            expansion_source="source",
        ),
        text_rewrite_witness=None,
        insertion_anchor_witness=None,
        structured_tail_witness=UKStructuredTailSubstitutionWitness(
            trim_selector=trim_selector,
            source_anchor=source_anchor,
            trim_mode=trim_mode,
        ),
    )
    return {"rewrite_witness": _lowered_witness_to_payload_data(witness)}


def test_lowered_witness_sidecar_round_trips_root_and_ordinals() -> None:
    from lawvm.uk_legislation.witness_sidecars import _lowered_witness_from_payload_data

    attrs = _insertion_anchor_witness_attrs(
        preceding_eid="schedule-1-paragraph-3",
        target=LegalAddress(
            path=(("schedule", "1"), ("paragraph", "4")),
            ordinals=((0, 2), (1, 3)),
            root="supplements",
        ),
    )

    witness = _lowered_witness_from_payload_data(cast(dict[str, Any], attrs["rewrite_witness"]))

    assert witness.target == LegalAddress(
        path=(("schedule", "1"), ("paragraph", "4")),
        ordinals=((0, 2), (1, 3)),
        root="supplements",
    )


def test_replay_uk_ops_classifies_witnessed_sort_order_as_source_anchored_observation() -> None:
    """A sort-order invariant whose affected sibling carries a source insertion anchor
    is owned as a (non-blocking) source-anchored observation, never the generic bug."""
    from lawvm.uk_legislation.source_adjudication import classify_uk_replay_adjudication_bucket

    statute = _sort_order_statute()
    adjudications: list[CompileAdjudication] = []
    op = LegalOperation(
        op_id="uk-test-sort-order-observation",
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "3"),)),
        payload=IRNode(
            kind=IRNodeKind.SECTION,
            label="3",
            text="Section three.",
            attrs=_insertion_anchor_witness_attrs(preceding_eid="section-2"),
        ),
        source=_source(),
        sequence=1,
    )

    replay_uk_ops(statute, [op], adjudications_out=adjudications)

    anchored_adjs = [
        adjudication
        for adjudication in adjudications
        if adjudication.kind == "uk_replay_source_anchored_order_observed"
    ]
    assert len(anchored_adjs) == 1, [
        adj.kind for adj in adjudications if "order" in adj.kind or "invariant" in adj.kind
    ]
    assert "section out of order:" in str(anchored_adjs[0].detail["violation"])
    assert classify_uk_replay_adjudication_bucket(anchored_adjs[0].kind) == "nonblocking_observation"
    assert anchored_adjs[0].detail["blocking"] is False
    # Neither the generic sort-order downgrade nor the bug kind is emitted: the
    # source anchor proves the order, so the witness-pertaining branch owns it.
    assert not [
        adjudication
        for adjudication in adjudications
        if adjudication.kind
        in {"uk_replay_sort_order_observation", "uk_replay_tree_invariant_violation"}
    ]


def test_replay_accepts_legacy_text_patch_action_in_rewrite_witness() -> None:
    """Persisted pre-collapse witness actions remain decodable at replay."""

    attrs = _insertion_anchor_witness_attrs(preceding_eid="section-2")
    witness_data = cast(dict[str, Any], attrs["rewrite_witness"])
    witness_data["action"] = "text_replace"
    adjudications: list[CompileAdjudication] = []
    op = LegalOperation(
        op_id="uk-test-legacy-rewrite-witness-action",
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "3"),)),
        payload=IRNode(
            kind=IRNodeKind.SECTION,
            label="3",
            text="Section three.",
            attrs=attrs,
        ),
        source=_source(),
        sequence=1,
    )

    replay_uk_ops(_sort_order_statute(), [op], adjudications_out=adjudications)

    assert any(
        adjudication.kind == "uk_replay_source_anchored_order_observed"
        for adjudication in adjudications
    )
    assert not any(
        adjudication.kind == "uk_replay_malformed_rewrite_witness_provenance"
        for adjudication in adjudications
    )


def test_replay_uk_ops_classifies_unwitnessed_sort_order_as_bug() -> None:
    """Without a source insertion-anchor witness for the affected siblings the order
    claim is unprovable; the sort-order violation must stay classified as a bug."""
    from lawvm.uk_legislation.source_adjudication import classify_uk_replay_adjudication_bucket

    statute = _sort_order_statute()
    adjudications: list[CompileAdjudication] = []
    op = LegalOperation(
        op_id="uk-test-sort-order-no-witness",
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "3"),)),
        payload=IRNode(kind=IRNodeKind.SECTION, label="3", text="Section three."),
        source=_source(),
        sequence=1,
    )

    replay_uk_ops(statute, [op], adjudications_out=adjudications)

    # No unfalsifiable "retained source insertion order" downgrade without evidence.
    assert not [
        adjudication
        for adjudication in adjudications
        if adjudication.kind
        in {"uk_replay_sort_order_observation", "uk_replay_source_anchored_order_observed"}
    ], [adj.kind for adj in adjudications if "order" in adj.kind or "invariant" in adj.kind]
    bug_adjs = [
        adjudication
        for adjudication in adjudications
        if adjudication.kind == "uk_replay_tree_invariant_violation"
    ]
    assert len(bug_adjs) == 1
    assert "section out of order:" in str(bug_adjs[0].detail["violation"])
    assert classify_uk_replay_adjudication_bucket(bug_adjs[0].kind) == "replay_bug"


def test_replay_uk_ops_rescans_invariants_after_descendant_shape_replace() -> None:
    statute = IRStatute(
        statute_id="ukpga/2000/1",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="1",
                    children=(
                        IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="First subsection."),
                    ),
                ),
            ),
        ),
    )
    adjudications: list[CompileAdjudication] = []
    op = LegalOperation(
        op_id="uk-test-descendant-shape-replace",
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "1"),)),
        payload=IRNode(
            kind=IRNodeKind.SECTION,
            label="1",
            children=(
                IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="First replacement."),
                IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="Second replacement."),
            ),
        ),
        source=_source(),
        sequence=1,
    )

    replayed = replay_uk_ops(statute, [op], adjudications_out=adjudications)

    assert [child.label for child in replayed.body.children[0].children] == ["1", "1"]
    assert any(
        adjudication.kind == "uk_replay_payload_shape_gap"
        and "duplicate subsection:1" in str(adjudication.detail["violation"])
        for adjudication in adjudications
    )


def test_replay_uk_ops_can_emit_core_mutation_event_for_node_repeal() -> None:
    mutation_events: list[MutationEvent] = []
    op = LegalOperation(
        op_id="uk-test-repeal-section-1",
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=(("section", "1"),)),
        source=_source(),
        sequence=1,
    )

    replayed = replay_uk_ops(_base_statute(), [op], mutation_events_out=mutation_events)

    assert replayed.body.children == ()
    assert len(mutation_events) == 1
    event = mutation_events[0]
    assert event.op_id == "uk-test-repeal-section-1"
    assert event.source_statute == "ukpga/2026/1"
    assert event.action == "repeal"
    assert event.helper == "_remove_node"
    assert event.outcome == "removed_node"
    assert event.resolved_target_path == _body_path((("section", "1"),))
    assert event.parent_path == _body_path(())
    assert event.removed_paths == (_body_path((("section", "1"),)),)
    assert event.created_paths == ()
    assert event.replaced_paths == ()


def test_replay_uk_ops_can_emit_core_mutation_event_for_node_insert() -> None:
    mutation_events: list[MutationEvent] = []
    op = LegalOperation(
        op_id="uk-test-insert-section-2",
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "2"),)),
        payload=IRNode(kind=IRNodeKind.SECTION, label="2", text="Inserted text."),
        source=_source(),
        sequence=1,
    )

    replayed = replay_uk_ops(_base_statute(), [op], mutation_events_out=mutation_events)

    assert [child.label for child in replayed.body.children] == ["1", "2"]
    assert len(mutation_events) == 1
    event = mutation_events[0]
    assert event.op_id == "uk-test-insert-section-2"
    assert event.source_statute == "ukpga/2026/1"
    assert event.action == "insert"
    assert event.helper == "_record_child_inserted"
    assert event.outcome == "inserted_node"
    assert event.resolved_target_path == _body_path((("section", "2"),))
    assert event.parent_path == _body_path(())
    assert event.created_paths == (_body_path((("section", "2"),)),)
    assert event.removed_paths == ()
    assert event.replaced_paths == ()


def test_uk_mutable_sorted_insert_refuses_same_label_replacement() -> None:
    """CoW-variant regression for the duplicate-(kind,label) insert guard.

    Sub-PR F (mutable_ir Wave N3d): the legacy in-place ``uk_insert_child_sorted``
    helper was deleted with ``mutable_ir.py``; the CoW variant
    ``uk_insert_child_sorted_cow`` owns the same invariant and signals rejection
    via ``inserted_idx is None`` rather than returning ``False``.
    """
    parent = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(
            IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="Existing text."),
        ),
    )
    new_node = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="1",
        text="Replacement text.",
    )

    new_parent, inserted_idx = uk_insert_child_sorted_cow(parent, new_node)

    assert inserted_idx is None
    # CoW: the input parent's children tuple is unchanged (rejection did not
    # build a fresh parent — the caller is expected to keep using ``parent``).
    assert new_parent is parent or [child.text for child in parent.children] == ["Existing text."]


def test_uk_mutable_index_insert_refuses_same_label_replacement() -> None:
    """CoW-variant sibling test guarding ``uk_insert_node_at_index_cow``.

    The CoW variant returns ``(new_children, success)``; the duplicate-guard
    rejection surfaces as the ``False`` success bool (matching the legacy
    in-place ``uk_insert_node_at_index`` semantics that were deleted with
    ``mutable_ir.py``).
    """
    children = [
        IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="Existing text."),
    ]
    new_node = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="1",
        text="Replacement text.",
    )

    new_children, inserted = uk_insert_node_at_index_cow(children, 0, new_node)

    assert inserted is False
    assert [child.text for child in new_children] == ["Existing text."]


def test_replay_uk_ops_emit_mutation_event_for_fallback_schedule_insert() -> None:
    mutation_events: list[MutationEvent] = []
    adjudications: list[CompileAdjudication] = []
    op = LegalOperation(
        op_id="uk-test-fallback-insert-schedule",
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "99"), ("subsection", "1"))),
        payload=IRNode(kind=IRNodeKind.SCHEDULE, label="1", text="Inserted schedule."),
        source=_source(),
        sequence=1,
    )

    replayed = replay_uk_ops(
        _base_statute(),
        [op],
        adjudications_out=adjudications,
        mutation_events_out=mutation_events,
    )

    assert [schedule.label for schedule in replayed.supplements] == ["1"]
    assert [item.kind for item in replayed.body.children] == [IRNodeKind.SECTION]
    assert [adjudication.kind for adjudication in adjudications] == ["uk_replay_body_root_fallback_insert_resolved"]
    assert len(mutation_events) == 1
    event = mutation_events[0]
    assert event.op_id == "uk-test-fallback-insert-schedule"
    assert event.helper == "_record_supplement_inserted"
    assert event.outcome == "inserted_node"
    assert event.resolved_target_path == _body_path((("section", "99"), ("subsection", "1")))
    assert event.parent_path == _body_path(())
    assert event.created_paths == (_supplements_path((("schedule", "1"),)),)


def test_replay_uk_ops_refuses_duplicate_fallback_schedule_insert() -> None:
    mutation_events: list[MutationEvent] = []
    adjudications: list[CompileAdjudication] = []
    op = LegalOperation(
        op_id="uk-test-duplicate-fallback-insert-schedule",
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "99"), ("subsection", "1"))),
        payload=IRNode(kind=IRNodeKind.SCHEDULE, label="1", text="Replacement schedule."),
        source=_source(),
        sequence=1,
    )

    replayed = replay_uk_ops(
        _base_statute_with_schedule_1(),
        [op],
        adjudications_out=adjudications,
        mutation_events_out=mutation_events,
    )

    assert [schedule.text for schedule in replayed.supplements] == ["Existing schedule."]
    assert mutation_events == []
    kinds = [adjudication.kind for adjudication in adjudications]
    assert "uk_replay_body_root_fallback_insert_resolved" not in kinds
    assert kinds == ["uk_replay_missing_root_parent_shape_gap"]


def test_replay_uk_ops_refuses_duplicate_indexed_section_insert() -> None:
    mutation_events: list[MutationEvent] = []
    adjudications: list[CompileAdjudication] = []
    op = LegalOperation(
        op_id="uk-test-duplicate-indexed-insert-section",
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "3"),)),
        payload=IRNode(kind=IRNodeKind.SECTION, label="2", text="Duplicate section two."),
        source=_source(),
        sequence=1,
    )

    replayed = replay_uk_ops(
        _base_statute_sections_1_2(),
        [op],
        adjudications_out=adjudications,
        mutation_events_out=mutation_events,
    )

    assert [section.label for section in replayed.body.children] == ["1", "2"]
    assert [section.text for section in replayed.body.children] == ["Section one.", "Section two."]
    assert mutation_events == []
    assert [adjudication.kind for adjudication in adjudications] == ["uk_replay_payload_mismatch"]


def test_replace_descendant_at_path_is_copy_on_write() -> None:
    executor = UKReplayExecutor(_base_statute_sections_1_2())
    old_body = executor.statute.body
    old_section = old_body.children[0]
    replacement = IRNode(kind=IRNodeKind.SECTION, label="1", text="Replacement section one.")

    rebuilt = executor._replace_descendant_at_path(old_body, (0,), replacement)

    assert old_body.children[0] is old_section
    assert old_body.children[0].text == "Section one."
    assert rebuilt is not old_body
    assert rebuilt.children[0] is replacement


def test_replay_uk_ops_emit_mutation_event_for_table_row_insert() -> None:
    mutation_events: list[MutationEvent] = []
    selector = {"selector_mode": "row_number", "direction": "after", "row_number": 1}
    op = LegalOperation(
        op_id="uk-test-insert-table-row",
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "159"), ("subsection", "5"))),
        payload=IRNode(
            kind=IRNodeKind.ROW,
            children=(
                IRNode(kind=IRNodeKind.CELL, text="Inserted first column."),
                IRNode(kind=IRNodeKind.CELL, text="Inserted second column."),
            ),
        ),
        source=_source(),
        sequence=1,
        provenance_tags=(f"table_row_insert_selector:{json.dumps(selector)}",),
    )

    replayed = replay_uk_ops(_table_cell_statute(), [op], mutation_events_out=mutation_events)

    table = replayed.body.children[0].children[0].children[0]
    assert [row.children[0].text for row in table.children] == [
        "The Welsh Ministers",
        "Inserted first column.",
        "Functions under Chapter 1 of Part 6 (performance of principal councils).",
    ]
    assert len(mutation_events) == 1
    event = mutation_events[0]
    table_path = (("section", "159"), ("subsection", "5"), ("table", ""))
    assert event.op_id == "uk-test-insert-table-row"
    assert event.helper == "_insert_table_entry_row"
    assert event.outcome == "table_rows_inserted"
    assert event.resolved_target_path == _body_path((("section", "159"), ("subsection", "5")))
    assert event.parent_path == _body_path(table_path)
    assert event.replaced_paths == (_body_path(table_path),)
    assert event.reason_code == "source_owned_table_entry_selector"


def test_replay_table_row_insert_strips_payload_identity_attrs_copy_on_write() -> None:
    selector = {"selector_mode": "row_number", "direction": "after", "row_number": 1}
    payload = IRNode(
        kind=IRNodeKind.ROW,
        attrs={"eId": "source-row", "id": "source-row-id", "source_marker": "keep"},
        children=(
            IRNode(
                kind=IRNodeKind.CELL,
                text="Inserted row.",
                attrs={"eId": "source-cell", "id": "source-cell-id"},
            ),
        ),
    )
    op = LegalOperation(
        op_id="uk-test-table-row-identity-strip",
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "159"), ("subsection", "5"))),
        payload=payload,
        source=_source(),
        sequence=1,
        provenance_tags=(f"table_row_insert_selector:{json.dumps(selector)}",),
    )

    replayed = replay_uk_ops(_table_cell_statute(), [op])

    inserted = replayed.body.children[0].children[0].children[0].children[1]
    assert inserted.attrs == {"source_marker": "keep"}
    assert inserted.children[0].attrs == {}
    # The operation payload remains untouched; replay owns sanitized clones.
    assert payload.attrs["eId"] == "source-row"
    assert payload.children[0].attrs["id"] == "source-cell-id"


def test_replay_table_row_replace_strips_payload_identity_attrs_copy_on_write() -> None:
    selector = {
        "selector_mode": "relating_entries",
        "relating_texts": ("The Welsh Ministers",),
    }
    payload = IRNode(
        kind=IRNodeKind.ROW,
        attrs={"eId": "replacement-row", "id": "replacement-row-id"},
        children=(
            IRNode(
                kind=IRNodeKind.CELL,
                text="Replacement row.",
                attrs={"eId": "replacement-cell", "id": "replacement-cell-id"},
            ),
        ),
    )
    op = LegalOperation(
        op_id="uk-test-table-row-replace-identity-strip",
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "159"), ("subsection", "5"))),
        payload=payload,
        source=_source(),
        sequence=1,
        provenance_tags=(f"table_row_replace_selector:{json.dumps(selector)}",),
    )

    replayed = replay_uk_ops(_table_cell_statute(), [op])

    replaced = replayed.body.children[0].children[0].children[0].children[0]
    assert replaced.attrs == {}
    assert replaced.children[0].attrs.get("eId") is None
    assert replaced.children[0].attrs.get("id") is None
    assert payload.attrs["eId"] == "replacement-row"
    assert payload.children[0].attrs["id"] == "replacement-cell-id"


def test_replay_table_row_expansion_requires_typed_resolution_width(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The replay path must not recover expansion scope from detail JSON."""

    base = _table_cell_statute()
    selector = {
        "selector_mode": "each_column_final_entry",
        "direction": "after",
        "source_payload_mode": "each_column_entry_text",
        "allow_unique_descendant_table": True,
    }
    op = LegalOperation(
        op_id="uk-test-missing-typed-table-column-count",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "159"), ("subsection", "5"))),
        payload=IRNode(
            kind=IRNodeKind.ROW,
            children=(IRNode(kind=IRNodeKind.CELL, text="new entry"),),
        ),
        source=_source(),
        provenance_tags=(f"table_row_insert_selector:{json.dumps(selector)}",),
    )
    table = base.body.children[0].children[0].children[0]
    monkeypatch.setattr(
        replay_table_apply,
        "resolve_uk_table_entry_row_insert_index",
        lambda _node, _selector: UKTableRowInsertResolution(
            table=table,
            insert_index=len(table.children),
            reason_code="",
            detail={"table_column_count": "2"},
        ),
    )
    adjudications: list[CompileAdjudication] = []

    replayed = replay_uk_ops(base, [op], adjudications_out=adjudications)

    assert replayed == base
    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_table_entry_row_insert_unresolved"
    assert adjudications[0].detail["reason_code"] == "missing_typed_table_column_count"
    assert adjudications[0].detail["table_column_count_raw"] == "2"


def _malformed_table_geometry_statute() -> IRStatute:
    table = IRNode(
        kind=IRNodeKind.TABLE,
        children=(
            IRNode(
                kind=IRNodeKind.ROW,
                children=(
                    IRNode(
                        kind=IRNodeKind.CELL,
                        text="The Welsh Ministers",
                        attrs={"rowspan": "not-a-number"},
                    ),
                    IRNode(kind=IRNodeKind.CELL, text="Keep this cell."),
                ),
            ),
        ),
    )
    return IRStatute(
        statute_id="asc/2021/1",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="159",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="5",
                            text="The following table has effect.",
                            children=(table,),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )


def _table_row_insert_op(*, payload: IRNode | None = None) -> LegalOperation:
    selector = {"selector_mode": "row_number", "direction": "after", "row_number": 1}
    return LegalOperation(
        op_id="uk-test-malformed-table-geometry",
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "159"), ("subsection", "5"))),
        payload=payload
        or IRNode(
            kind=IRNodeKind.ROW,
            children=(
                IRNode(kind=IRNodeKind.CELL, text="Inserted first column."),
                IRNode(kind=IRNodeKind.CELL, text="Inserted second column."),
            ),
        ),
        source=_source(),
        sequence=1,
        provenance_tags=(f"table_row_insert_selector:{json.dumps(selector)}",),
    )


def test_replay_blocks_malformed_table_geometry_before_table_write() -> None:
    statute = _malformed_table_geometry_statute()
    adjudications: list[CompileAdjudication] = []

    replayed = replay_uk_ops(
        statute,
        [_table_row_insert_op()],
        adjudications_out=adjudications,
    )

    assert replayed == statute
    assert [row.kind for row in adjudications] == [
        "uk_replay_malformed_table_geometry",
    ]
    detail = adjudications[0].detail
    assert detail["reason_code"] == "malformed_table_geometry_attribute"
    assert detail["geometry_scope"] == "target"
    assert detail["geometry_attribute"] == "rowspan"
    assert detail["geometry_raw_value"] == "not-a-number"
    assert detail["geometry_path"] == "subsection:5/table:/row:/cell:"
    assert detail["geometry_issue_count"] == 1
    assert detail["strict_disposition"] == "block"


def test_replay_blocks_malformed_payload_geometry_and_preserves_witness() -> None:
    statute = _table_cell_statute()
    payload = IRNode(
        kind=IRNodeKind.ROW,
        children=(
            IRNode(
                kind=IRNodeKind.CELL,
                text="Bad payload",
                attrs={"colspan": "0"},
            ),
        ),
    )
    adjudications: list[CompileAdjudication] = []

    replayed = replay_uk_ops(
        statute,
        [_table_row_insert_op(payload=payload)],
        adjudications_out=adjudications,
    )

    assert replayed == statute
    assert len(adjudications) == 1
    detail = adjudications[0].detail
    assert adjudications[0].kind == "uk_replay_malformed_table_geometry"
    assert detail["geometry_scope"] == "payload"
    assert detail["geometry_attribute"] == "colspan"
    assert detail["geometry_raw_value"] == "0"


def test_non_table_text_patch_is_not_blocked_by_unrelated_bad_table_geometry() -> None:
    statute = _malformed_table_geometry_statute()
    op = LegalOperation(
        op_id="uk-test-non-table-text-with-bad-table",
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(("section", "159"), ("subsection", "5"))),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="The following table has effect."),
            replacement="The table is in force.",
        ),
        source=_source(),
        sequence=1,
    )

    replayed = replay_uk_ops(statute, [op])

    assert replayed.body.children[0].children[0].text == "The table is in force."


def test_replay_rejects_malformed_source_table_column_witness() -> None:
    selector = {
        "selector_mode": "row_number",
        "direction": "after",
        "row_number": 1,
        "source_table_entry_group_column_rule_id": (
            "uk_effect_table_entry_group_source_column_witness_recovered"
        ),
        "source_table_entry_group_column_index": "not-an-integer",
    }
    op = LegalOperation(
        op_id="uk-test-malformed-source-table-column-witness",
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "159"), ("subsection", "5"))),
        payload=IRNode(
            kind=IRNodeKind.ROW,
            children=(IRNode(kind=IRNodeKind.CELL, text="Must not be inserted."),),
        ),
        source=_source(),
        sequence=1,
        provenance_tags=(f"table_row_insert_selector:{json.dumps(selector)}",),
    )
    adjudications: list[CompileAdjudication] = []

    replayed = replay_uk_ops(_table_cell_statute(), [op], adjudications_out=adjudications)

    assert replayed == _table_cell_statute()
    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_malformed_provenance_selector"
    assert adjudications[0].detail["reason"] == (
        "invalid_typed_shape:source_table_entry_group_column_index_not_integer"
    )
    assert adjudications[0].detail["selector_field"] == (
        "source_table_entry_group_column_index"
    )
    assert adjudications[0].detail["selector_field_raw"] == "not-an-integer"
    assert adjudications[0].detail["strict_disposition"] == "block"


def test_replay_rejects_boolean_source_table_column_witness() -> None:
    selector = {
        "selector_mode": "row_number",
        "direction": "after",
        "row_number": 1,
        "source_table_entry_group_column_rule_id": (
            "uk_effect_table_entry_group_source_column_witness_recovered"
        ),
        "source_table_entry_group_column_index": True,
    }
    op = LegalOperation(
        op_id="uk-test-boolean-source-table-column-witness",
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "159"), ("subsection", "5"))),
        payload=IRNode(
            kind=IRNodeKind.ROW,
            children=(IRNode(kind=IRNodeKind.CELL, text="Must not be inserted."),),
        ),
        source=_source(),
        sequence=1,
        provenance_tags=(f"table_row_insert_selector:{json.dumps(selector)}",),
    )
    adjudications: list[CompileAdjudication] = []

    replayed = replay_uk_ops(
        _table_cell_statute(), [op], adjudications_out=adjudications
    )

    assert replayed == _table_cell_statute()
    assert len(adjudications) == 1
    detail = adjudications[0].detail
    assert adjudications[0].kind == "uk_replay_malformed_provenance_selector"
    assert detail["reason"] == (
        "invalid_typed_shape:source_table_entry_group_column_index_not_integer"
    )
    assert detail["selector_field"] == "source_table_entry_group_column_index"
    assert detail["selector_field_raw"] == "True"
    assert detail["strict_disposition"] == "block"


def test_replay_blocks_malformed_selector_note_without_generic_fallback() -> None:
    """A corrupt typed selector must not silently become an ordinary insert."""

    statute = _table_cell_statute()
    op = LegalOperation(
        op_id="uk-test-malformed-table-row-selector",
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "159"), ("subsection", "5"))),
        payload=IRNode(
            kind=IRNodeKind.ROW,
            children=(
                IRNode(kind=IRNodeKind.CELL, text="Should not be inserted."),
            ),
        ),
        source=_source(),
        sequence=1,
        provenance_tags=("table_row_insert_selector:{not-json",),
    )
    adjudications: list[CompileAdjudication] = []

    replayed = replay_uk_ops(statute, [op], adjudications_out=adjudications)

    assert replayed == statute
    assert [row.kind for row in replayed.body.children[0].children[0].children[0].children] == [
        IRNodeKind.ROW,
        IRNodeKind.ROW,
    ]
    assert [row.kind for row in adjudications] == [
        "uk_replay_malformed_provenance_selector",
    ]
    detail = adjudications[0].detail
    assert detail["selector_prefix"] == "table_row_insert_selector:"
    assert detail["reason"] == "invalid_json"
    assert detail["raw_note_preview"] == "table_row_insert_selector:{not-json"
    assert detail["strict_disposition"] == "block"

    conserved_adjudications: list[CompileAdjudication] = []
    conserved = replay_uk_ops_conserved(
        statute,
        [op],
        adjudications_out=conserved_adjudications,
    )
    assert conserved.statute == statute
    assert conserved.filter_result.accepted_items == ()
    assert len(conserved.filter_result.rejected_items) == 1
    rejected = conserved.filter_result.rejected_items[0]
    assert rejected.item.op_id == op.op_id
    assert rejected.reason_code == "uk_apply_no_write"
    assert rejected.blocking is False
    assert conserved_adjudications[0].kind == "uk_replay_malformed_provenance_selector"
    assert conserved_adjudications[0].detail["strict_disposition"] == "block"


def test_replay_blocks_non_object_selector_note() -> None:
    """A JSON scalar/list is not a selector carrier and cannot authorize replay."""

    op = LegalOperation(
        op_id="uk-test-non-object-table-row-selector",
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "159"), ("subsection", "5"))),
        payload=IRNode(kind=IRNodeKind.ROW, text="Should not be inserted."),
        source=_source(),
        sequence=1,
        provenance_tags=("table_row_insert_selector:[]",),
    )
    adjudications: list[CompileAdjudication] = []

    replayed = replay_uk_ops(_table_cell_statute(), [op], adjudications_out=adjudications)

    assert replayed == _table_cell_statute()
    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_malformed_provenance_selector"
    assert adjudications[0].detail["reason"] == "non_object_payload"


def test_replay_blocks_coercive_table_boolean_selector_witnesses() -> None:
    """Recovery flags must remain booleans across the provenance boundary."""

    statute = _table_cell_statute()
    for malformed_field in ("source_names_table", "allow_unique_descendant_table"):
        selector: dict[str, object] = {
            "selector_mode": "row_number",
            "direction": "after",
            "row_number": 1,
            "source_names_table": True,
            "allow_unique_descendant_table": True,
        }
        selector[malformed_field] = "false"
        op = LegalOperation(
            op_id=f"uk-test-coercive-table-boolean-{malformed_field}",
            action=StructuralAction.INSERT,
            # The missing leaf makes the unique-descendant recovery branch
            # observable: before this guard, bool("false") admitted the
            # operation and inserted a row into the table under subsection 5.
            target=LegalAddress(
                path=(
                    ("section", "159"),
                    ("subsection", "5"),
                    ("paragraph", "a"),
                )
            ),
            payload=IRNode(
                kind=IRNodeKind.ROW,
                children=(
                    IRNode(kind=IRNodeKind.CELL, text="Must not be inserted."),
                ),
            ),
            source=_source(),
            sequence=1,
            provenance_tags=(f"table_row_insert_selector:{json.dumps(selector)}",),
        )
        adjudications: list[CompileAdjudication] = []

        replayed = replay_uk_ops(statute, [op], adjudications_out=adjudications)

        assert replayed == statute
        assert len(adjudications) == 1
        detail = adjudications[0].detail
        assert adjudications[0].kind == "uk_replay_malformed_provenance_selector"
        assert detail["reason"] == f"invalid_typed_shape:{malformed_field}_not_boolean"
        assert detail["selector_field"] == malformed_field
        assert detail["selector_field_raw"] == "false"
        assert detail["strict_disposition"] == "block"


@pytest.mark.parametrize(
    ("field_name", "bad_anchor"),
    (
        ("selected_column_anchor_texts", 42),
        ("selected_column_anchor_match_texts", False),
    ),
)
def test_replay_blocks_coercive_selected_column_anchor_witnesses(
    field_name: str, bad_anchor: object
) -> None:
    """Anchor carriers must not stringify into a different table preimage."""

    selector: dict[str, object] = {
        "selector_mode": "selected_columns_entry",
        "source_payload_mode": "selected_columns_entry_list_rows",
        "direction": "after",
        "column_indices": [1],
        field_name: [[1, bad_anchor]],
        "source_names_table": True,
        "allow_unique_descendant_table": True,
    }
    op = LegalOperation(
        op_id=f"uk-test-coercive-selected-column-anchor-{field_name}",
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "159"), ("subsection", "5"))),
        payload=IRNode(
            kind=IRNodeKind.ROW,
            children=(IRNode(kind=IRNodeKind.CELL, text="Must not be inserted."),),
        ),
        source=_source(),
        sequence=1,
        provenance_tags=(f"table_row_insert_selector:{json.dumps(selector)}",),
    )
    adjudications: list[CompileAdjudication] = []

    replayed = replay_uk_ops(_table_cell_statute(), [op], adjudications_out=adjudications)

    assert replayed == _table_cell_statute()
    assert len(adjudications) == 1
    detail = adjudications[0].detail
    assert adjudications[0].kind == "uk_replay_malformed_provenance_selector"
    assert detail["reason"] == f"invalid_typed_shape:{field_name}_anchor_not_string"
    assert detail["selector_field"] == field_name
    assert detail["selector_field_raw"] == "anchor_not_string"
    assert detail["strict_disposition"] == "block"


@pytest.mark.parametrize(
    ("field_name", "bad_value", "expected_reason"),
    (
        ("column_indices", [False], "column_indices_item_not_integer"),
        (
            "selected_column_live_anchor_indices",
            [[1, False]],
            "selected_column_live_anchor_indices_live_column_not_integer",
        ),
        (
            "selected_column_live_anchor_indices",
            [[1]],
            "selected_column_live_anchor_indices_item_not_pair",
        ),
    ),
)
def test_replay_blocks_coercive_selected_column_integer_carriers(
    field_name: str, bad_value: object, expected_reason: str
) -> None:
    """Nested source/live column carriers retain integer shape at replay."""

    selector: dict[str, object] = {
        "selector_mode": "selected_columns_entry",
        "source_payload_mode": "selected_columns_entry_list_rows",
        "direction": "after",
        "column_indices": [1],
        "source_names_table": True,
        "allow_unique_descendant_table": True,
        field_name: bad_value,
    }
    op = LegalOperation(
        op_id=f"uk-test-coercive-selected-column-integer-{field_name}",
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "159"), ("subsection", "5"))),
        payload=IRNode(
            kind=IRNodeKind.ROW,
            children=(IRNode(kind=IRNodeKind.CELL, text="Must not be inserted."),),
        ),
        source=_source(),
        sequence=1,
        provenance_tags=(f"table_row_insert_selector:{json.dumps(selector)}",),
    )
    adjudications: list[CompileAdjudication] = []

    replayed = replay_uk_ops(_table_cell_statute(), [op], adjudications_out=adjudications)

    assert replayed == _table_cell_statute()
    assert len(adjudications) == 1
    detail = adjudications[0].detail
    assert adjudications[0].kind == "uk_replay_malformed_provenance_selector"
    assert detail["reason"] == f"invalid_typed_shape:{expected_reason}"
    assert detail["selector_field"] == field_name
    assert detail["selector_field_raw"] == expected_reason.removeprefix(
        f"{field_name}_"
    )
    assert detail["strict_disposition"] == "block"


@pytest.mark.parametrize(
    ("field_name", "bad_value"),
    (
        ("anchor_entry_label", 0),
        ("source_anchor_normalized_text", 1),
        ("source_anchor_rule_id", False),
        ("source_anchor_text", 2),
        ("source_context", 3),
        ("source_context_rule_id", 4),
        ("source_construct_rule_id", 5),
        ("source_column_preservation_rule_id", 6),
        ("source_payload_element_id", 7),
        ("source_payload_shape", 8),
        ("source_reference_group_act", 9),
        ("source_reference_group_text", 10),
        ("source_sibling_id", 11),
        ("source_sibling_label", 12),
        ("source_table_section", 13),
        ("table_carrier_rule_id", 14),
        ("table_carrier_source", 15),
        ("table_column_text_action", 16),
        ("table_label", 17),
        ("original_target", 18),
        ("preimage_mode", 19),
    ),
)
def test_replay_blocks_coercive_table_geometry_string_witnesses(
    field_name: str, bad_value: object
) -> None:
    """Table geometry/source-context strings must retain their typed shape."""

    selector: dict[str, object] = {
        "rule_id": "uk_effect_table_entry_row_insert",
        "selector_mode": "relating_entry",
        "direction": "after",
        "column_index": 1,
        "entry_index": 1,
        "relating_text": "0",
        "source_payload_mode": "single_table_row",
        "source_names_table": True,
        "target": "section:1",
    }
    selector[field_name] = bad_value
    op = LegalOperation(
        op_id=f"uk-test-coercive-table-geometry-{field_name}",
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "1"),)),
        payload=IRNode(
            kind=IRNodeKind.ROW,
            children=(IRNode(kind=IRNodeKind.CELL, text="Inserted row"),),
        ),
        source=_source(),
        sequence=1,
        provenance_tags=(f"table_row_insert_selector:{json.dumps(selector)}",),
    )
    statute = IRStatute(
        statute_id="ukpga/2000/1",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="1",
                    children=(
                        IRNode(
                            kind=IRNodeKind.TABLE,
                            children=(
                                IRNode(
                                    kind=IRNodeKind.ROW,
                                    children=(IRNode(kind=IRNodeKind.CELL, text="0"),),
                                ),
                                IRNode(
                                    kind=IRNodeKind.ROW,
                                    children=(IRNode(kind=IRNodeKind.CELL, text="Beta"),),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    adjudications: list[CompileAdjudication] = []

    replayed = replay_uk_ops(statute, [op], adjudications_out=adjudications)

    assert replayed == statute
    assert len(adjudications) == 1
    detail = adjudications[0].detail
    assert adjudications[0].kind == "uk_replay_malformed_provenance_selector"
    assert detail["reason"] == f"invalid_typed_shape:{field_name}_not_string"
    assert detail["selector_field"] == field_name
    assert detail["selector_field_raw"] == str(bad_value)
    assert detail["strict_disposition"] == "block"


@pytest.mark.parametrize(
    ("field_name", "bad_value", "reason"),
    (
        ("entry_labels", [False], "entry_labels_item_not_string"),
        ("relating_texts", [False], "relating_texts_item_not_string"),
        ("row_anchor_texts", [0], "row_anchor_texts_item_not_string"),
        ("source_payload_entries", [False], "source_payload_entries_item_not_string"),
    ),
)
def test_replay_blocks_coercive_table_geometry_string_lists(
    field_name: str, bad_value: object, reason: str
) -> None:
    """Table row-anchor/source-payload collections retain string members."""

    selector: dict[str, object] = {
        "rule_id": "uk_effect_table_entry_row_insert",
        "selector_mode": "relating_entry",
        "direction": "after",
        "column_index": 1,
        "entry_index": 1,
        "relating_text": "0",
        "source_payload_mode": "single_table_row",
        "source_names_table": True,
        "target": "section:1",
        "row_anchor_texts": ["0"],
        "entry_labels": ["0"],
        "source_payload_entries": ["payload"],
    }
    selector[field_name] = bad_value
    op = LegalOperation(
        op_id=f"uk-test-coercive-table-geometry-list-{field_name}",
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "1"),)),
        payload=IRNode(
            kind=IRNodeKind.ROW,
            children=(IRNode(kind=IRNodeKind.CELL, text="Inserted row"),),
        ),
        source=_source(),
        sequence=1,
        provenance_tags=(f"table_row_insert_selector:{json.dumps(selector)}",),
    )
    statute = IRStatute(
        statute_id="ukpga/2000/1",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="1",
                    children=(
                        IRNode(
                            kind=IRNodeKind.TABLE,
                            children=(
                                IRNode(
                                    kind=IRNodeKind.ROW,
                                    children=(IRNode(kind=IRNodeKind.CELL, text="0"),),
                                ),
                                IRNode(
                                    kind=IRNodeKind.ROW,
                                    children=(IRNode(kind=IRNodeKind.CELL, text="Beta"),),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    adjudications: list[CompileAdjudication] = []

    replayed = replay_uk_ops(statute, [op], adjudications_out=adjudications)

    assert replayed == statute
    assert len(adjudications) == 1
    detail = adjudications[0].detail
    assert adjudications[0].kind == "uk_replay_malformed_provenance_selector"
    assert detail["reason"] == f"invalid_typed_shape:{reason}"
    assert detail["selector_field"] == field_name
    assert detail["selector_field_raw"] == "item_not_string"
    assert detail["strict_disposition"] == "block"


@pytest.mark.parametrize(
    ("field_name", "bad_value", "reason"),
    (
        ("claim_id", 0, "invalid_typed_shape:claim_id_not_string"),
        ("section_label", 1, "invalid_typed_shape:section_label_not_string"),
        ("source_sha256", False, "invalid_typed_shape:source_sha256_not_string"),
        (
            "expected_table_count",
            True,
            "invalid_typed_shape:expected_table_count_not_integer",
        ),
    ),
)
def test_replay_blocks_coercive_historical_table_selector_carriers(
    field_name: str, bad_value: object, reason: str
) -> None:
    """Historical table claims must retain typed source-pinned selector keys."""

    selector: dict[str, object] = {
        "rule_id": "uk_historical_table_chain_substitution_replay",
        "claim_id": "historical-claim",
        "section_label": "1",
        "source_sha256": "a" * 64,
        "expected_table_count": 1,
    }
    selector[field_name] = bad_value
    op = LegalOperation(
        op_id=f"uk-test-coercive-historical-table-{field_name}",
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(("section", "1"), ("subsection", "table"))
        ),
        payload=IRNode(
            kind=IRNodeKind.TABLE,
            children=(
                IRNode(
                    kind=IRNodeKind.ROW,
                    children=(IRNode(kind=IRNodeKind.CELL, text="Replacement"),),
                ),
            ),
        ),
        source=_source(),
        sequence=1,
        provenance_tags=(
            f"historical_table_replace_selector:{json.dumps(selector)}",
        ),
    )
    statute = IRStatute(
        statute_id="ukpga/2000/1",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="1",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="table",
                            children=(
                                IRNode(
                                    kind=IRNodeKind.TABLE,
                                    children=(
                                        IRNode(
                                            kind=IRNodeKind.ROW,
                                            children=(
                                                IRNode(kind=IRNodeKind.CELL, text="Existing"),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    adjudications: list[CompileAdjudication] = []

    replayed = replay_uk_ops(statute, [op], adjudications_out=adjudications)

    assert replayed == statute
    assert len(adjudications) == 1
    detail = adjudications[0].detail
    assert adjudications[0].kind == "uk_replay_malformed_provenance_selector"
    assert detail["reason"] == reason
    assert detail["selector_field"] == field_name
    assert detail["selector_field_raw"] == str(bad_value)
    assert detail["strict_disposition"] == "block"


@pytest.mark.parametrize(
    ("field_name", "bad_value"),
    (
        ("selector_mode", 1),
        ("source_payload_mode", False),
        ("direction", 2),
        ("match_scope", 3),
        ("source_live_column_recovery_rule_id", 5),
        ("source_table_entry_group_column_rule_id", 6),
        ("table_column_entry_action", 4),
        ("rule_id", 7),
    ),
)
def test_replay_blocks_coercive_table_routing_witnesses(
    field_name: str, bad_value: object
) -> None:
    """Routing fields must not stringify into a different table replay lane."""

    selector: dict[str, object] = {
        "selector_mode": "row_number",
        "source_payload_mode": "row",
        "direction": "after",
        "match_scope": "full_cell",
        "table_column_entry_action": "insert_entry_text",
        "row_number": 1,
        "source_names_table": True,
        "allow_unique_descendant_table": True,
        "source_live_column_recovery_rule_id": "uk_table_source_live_column_recovery",
        "source_table_entry_group_column_rule_id": "uk_table_entry_group_column",
    }
    selector[field_name] = bad_value
    op = LegalOperation(
        op_id=f"uk-test-coercive-table-routing-{field_name}",
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "159"), ("subsection", "5"))),
        payload=IRNode(
            kind=IRNodeKind.ROW,
            children=(IRNode(kind=IRNodeKind.CELL, text="Must not be inserted."),),
        ),
        source=_source(),
        sequence=1,
        provenance_tags=(f"table_row_insert_selector:{json.dumps(selector)}",),
    )
    adjudications: list[CompileAdjudication] = []

    replayed = replay_uk_ops(_table_cell_statute(), [op], adjudications_out=adjudications)

    assert replayed == _table_cell_statute()
    assert len(adjudications) == 1
    detail = adjudications[0].detail
    assert adjudications[0].kind == "uk_replay_malformed_provenance_selector"
    assert detail["reason"] == f"invalid_typed_shape:{field_name}_not_string"
    assert detail["selector_field"] == field_name
    assert detail["strict_disposition"] == "block"


@pytest.mark.parametrize(
    ("field_name", "bad_value"),
    (
        ("match_text", 1),
        ("relating_text", False),
        ("source_deictic_antecedent_id", 2),
        ("source_table_witness_text", 3),
    ),
)
def test_replay_blocks_coercive_table_preimage_text_witnesses(
    field_name: str, bad_value: object
) -> None:
    """Preimage/context text must remain typed before table resolution."""

    selector: dict[str, object] = {
        "selector_mode": "unique_column_text",
        "match_scope": "full_cell",
        "match_text": "old",
        "relating_text": "old",
        "source_deictic_antecedent_id": "source-antecedent",
        "source_table_witness_text": "source witness",
        "source_names_containing_target": True,
        "allow_unique_descendant_table": True,
    }
    selector[field_name] = bad_value
    op = LegalOperation(
        op_id=f"uk-test-coercive-table-preimage-text-{field_name}",
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(("section", "159"), ("subsection", "5"))),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="old", occurrence=0),
            replacement="updated",
        ),
        source=_source(),
        sequence=1,
        provenance_tags=(f"table_cell_selector:{json.dumps(selector)}",),
    )
    adjudications: list[CompileAdjudication] = []

    replayed = replay_uk_ops(_table_cell_statute(), [op], adjudications_out=adjudications)

    assert replayed == _table_cell_statute()
    assert len(adjudications) == 1
    detail = adjudications[0].detail
    assert adjudications[0].kind == "uk_replay_malformed_provenance_selector"
    assert detail["reason"] == f"invalid_typed_shape:{field_name}_not_string"
    assert detail["selector_field"] == field_name
    assert detail["strict_disposition"] == "block"


@pytest.mark.parametrize(
    ("field_name", "bad_value"),
    (
        ("anchor", 1),
        ("anchor_text", 0),
        ("connector_text", False),
        ("direction", 2),
        ("entry_carrier_family", 3),
        ("heading_text", 4),
        ("inserted_label", 5),
        ("inserted_text", 6),
        ("placement_family", 7),
        ("replacement_payload_form", 8),
        ("replacement_text", 9),
        ("source_anchor_form", 10),
        ("source_anchor_child_label", 11),
        ("source_antecedent_id", 12),
        ("source_antecedent_text", 13),
        ("source_deictic_antecedent", 14),
        ("source_deictic_resolution", 15),
        ("source_deictic_sibling_id", 16),
        ("source_deictic_source_id", 17),
        ("source_deictic_source_ref", 18),
        ("source_deictic_source_title", 19),
        ("source_inserted_text", 20),
        ("source_parent_id", 21),
        ("source_parent_instruction", 22),
        ("source_parent_range_start", 23),
        ("source_parent_section_label", 24),
        ("source_parent_subsection_label", 25),
        ("source_principal_act_witness", 26),
        ("source_recovery_rule_id", 27),
        ("source_row_id", 28),
        ("source_row_text", 29),
        ("source_table_context_instruction", 30),
        ("source_table_context_parent_id", 31),
        ("source_table_context_rule_id", 32),
        ("source_table_context_section", 33),
        ("source_target_title", 34),
        ("source_target_title_witness", 35),
    ),
)
def test_replay_blocks_coercive_schedule_string_witnesses(
    field_name: str, bad_value: object
) -> None:
    """Schedule selectors must not stringify source/action string carriers."""

    statute = IRStatute(
        statute_id="ukpga/2000/1",
        title="Test Act",
        body=IRNode(kind=IRNodeKind.BODY, children=()),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="1",
                children=(
                    IRNode(kind=IRNodeKind.SCHEDULE_ENTRY, text="0"),
                    IRNode(kind=IRNodeKind.SCHEDULE_ENTRY, text="Beta entry"),
                ),
            ),
        ),
    )
    selector: dict[str, object] = {
        "rule_id": "uk_effect_schedule_list_entry_insert",
        "direction": "after",
        "anchor_text": "0",
        "inserted_text": "Inserted entry",
        "target": "schedule:1",
    }
    selector[field_name] = bad_value
    op = LegalOperation(
        op_id=f"uk-test-coercive-schedule-string-{field_name}",
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("schedule", "1"),)),
        payload=IRNode(kind=IRNodeKind.SCHEDULE_ENTRY, text="Inserted entry"),
        source=_source(),
        sequence=1,
        provenance_tags=(f"schedule_list_entry_selector:{json.dumps(selector)}",),
    )
    adjudications: list[CompileAdjudication] = []

    replayed = replay_uk_ops(statute, [op], adjudications_out=adjudications)

    assert replayed == statute
    assert len(adjudications) == 1
    detail = adjudications[0].detail
    assert adjudications[0].kind == "uk_replay_malformed_provenance_selector"
    assert detail["reason"] == f"invalid_typed_shape:{field_name}_not_string"
    assert detail["selector_field"] == field_name
    assert detail["selector_field_raw"] == str(bad_value)
    assert detail["strict_disposition"] == "block"


@pytest.mark.parametrize(
    ("field_name", "bad_value", "reason"),
    (
        ("anchors", 0, "anchors_not_list"),
        ("anchors", [False], "anchors_item_not_string"),
        ("replacement_texts", 0, "replacement_texts_not_list"),
        ("replacement_texts", [False], "replacement_texts_item_not_string"),
        (
            "source_deictic_source_id_witness",
            [False],
            "source_deictic_source_id_witness_item_not_string",
        ),
    ),
)
def test_replay_blocks_coercive_schedule_string_lists(
    field_name: str, bad_value: object, reason: str
) -> None:
    """Plural schedule anchors/replacements retain list and member types."""

    selector: dict[str, object]
    if field_name == "anchors":
        action = StructuralAction.REPEAL
        payload = None
        prefix = "schedule_list_entry_repeal_selector:"
        selector = {
            "rule_id": "uk_effect_schedule_list_entry_repeal",
            "anchors": ["0"],
            "target": "schedule:1",
        }
    else:
        action = StructuralAction.REPLACE
        payload = IRNode(kind=IRNodeKind.SCHEDULE_ENTRY, text="Replacement entry")
        prefix = "schedule_list_entry_replace_selector:"
        selector = {
            "rule_id": "uk_effect_schedule_list_entry_replace",
            "anchor": "0",
            "anchors": ["0"],
            "replacement_text": "Replacement entry",
            "replacement_texts": ["Replacement entry"],
            "target": "schedule:1",
        }
    selector[field_name] = bad_value
    op = LegalOperation(
        op_id=f"uk-test-coercive-schedule-list-{field_name}-{reason}",
        action=action,
        target=LegalAddress(path=(("schedule", "1"),)),
        payload=payload,
        source=_source(),
        sequence=1,
        provenance_tags=(f"{prefix}{json.dumps(selector)}",),
    )
    statute = _schedule_entry_statute()
    adjudications: list[CompileAdjudication] = []

    replayed = replay_uk_ops(statute, [op], adjudications_out=adjudications)

    assert replayed == statute
    assert len(adjudications) == 1
    detail = adjudications[0].detail
    assert adjudications[0].kind == "uk_replay_malformed_provenance_selector"
    assert detail["reason"] == f"invalid_typed_shape:{reason}"
    assert detail["selector_field"] == field_name
    assert detail["selector_field_raw"] == reason.removeprefix(f"{field_name}_")
    assert detail["strict_disposition"] == "block"


@pytest.mark.parametrize("bad_value", (True, 1.5, "2"))
def test_replay_blocks_coercive_schedule_anchor_ordinal(bad_value: object) -> None:
    """A duplicate-anchor ordinal must remain a JSON integer carrier."""

    selector: dict[str, object] = {
        "rule_id": "uk_effect_schedule_list_entry_insert",
        "direction": "after",
        "anchor_text": "the Act of 2003",
        "inserted_text": "Inserted entry",
        "anchor_ordinal": bad_value,
    }
    op = LegalOperation(
        op_id="uk-test-coercive-schedule-anchor-ordinal",
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("schedule", "1"),)),
        payload=IRNode(kind=IRNodeKind.SCHEDULE_ENTRY, text="Inserted entry"),
        source=_source(),
        sequence=1,
        provenance_tags=(
            f"schedule_list_entry_selector:{json.dumps(selector)}",
        ),
    )
    statute = IRStatute(
        statute_id="ukpga/2000/1",
        title="Test Act",
        body=IRNode(kind=IRNodeKind.BODY, children=()),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="1",
                children=(
                    IRNode(
                        kind=IRNodeKind.SCHEDULE_ENTRY,
                        text="the Act of 2003: first entry",
                    ),
                    IRNode(
                        kind=IRNodeKind.SCHEDULE_ENTRY,
                        text="the Act of 2003: second entry",
                    ),
                ),
            ),
        ),
    )
    adjudications: list[CompileAdjudication] = []

    replayed = replay_uk_ops(statute, [op], adjudications_out=adjudications)

    assert replayed == statute
    assert len(adjudications) == 1
    detail = adjudications[0].detail
    assert adjudications[0].kind == "uk_replay_malformed_provenance_selector"
    assert detail["reason"] == "invalid_typed_shape:anchor_ordinal_not_integer"
    assert detail["selector_field"] == "anchor_ordinal"
    assert detail["selector_field_raw"] == str(bad_value)
    assert detail["strict_disposition"] == "block"


def test_replay_accepts_legacy_historical_table_count_string() -> None:
    """The historical ``"1"`` count compatibility carrier remains valid."""

    selector = {
        "rule_id": "uk_historical_table_chain_substitution_replay",
        "claim_id": "historical-claim",
        "section_label": "1",
        "expected_table_count": "1",
    }
    op = LegalOperation(
        op_id="uk-test-legacy-historical-table-count",
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(("section", "1"), ("subsection", "table"))
        ),
        payload=IRNode(
            kind=IRNodeKind.TABLE,
            children=(
                IRNode(
                    kind=IRNodeKind.ROW,
                    children=(IRNode(kind=IRNodeKind.CELL, text="Replacement"),),
                ),
            ),
        ),
        source=_source(),
        sequence=1,
        provenance_tags=(
            f"historical_table_replace_selector:{json.dumps(selector)}",
        ),
    )
    statute = IRStatute(
        statute_id="ukpga/2000/1",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="1",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="table",
                            children=(
                                IRNode(
                                    kind=IRNodeKind.TABLE,
                                    children=(
                                        IRNode(
                                            kind=IRNodeKind.ROW,
                                            children=(
                                                IRNode(
                                                    kind=IRNodeKind.CELL,
                                                    text="Existing",
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    adjudications: list[CompileAdjudication] = []

    replayed = replay_uk_ops(statute, [op], adjudications_out=adjudications)

    table = replayed.body.children[0].children[0].children[0]
    assert table.children[0].children[0].text == "Replacement"
    assert [adj.kind for adj in adjudications] == [
        "uk_replay_historical_table_chain_substitution_applied"
    ]
    assert adjudications[0].detail["claim_id"] == "historical-claim"


def test_replay_blocks_malformed_fragment_substitution_note() -> None:
    """A corrupt fragment carrier cannot disappear into the primary text path."""

    op = LegalOperation(
        op_id="uk-test-malformed-fragment-provenance",
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(("section", "1"),)),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="not present", occurrence=0),
            replacement="Changed",
        ),
        source=_source(),
        sequence=1,
        provenance_tags=("fragment_substitution:{not-json",),
    )
    statute = _base_statute()
    adjudications: list[CompileAdjudication] = []

    replayed = replay_uk_ops(statute, [op], adjudications_out=adjudications)

    assert replayed == statute
    assert len(adjudications) == 1
    assert adjudications[0].kind == (
        "uk_replay_malformed_fragment_substitution_provenance"
    )
    detail = adjudications[0].detail
    assert detail["reason"] == "invalid_json"
    assert detail["raw_note_preview"] == "fragment_substitution:{not-json"
    assert detail["strict_disposition"] == "block"


def test_replay_blocks_non_numeric_fragment_occurrence_witness() -> None:
    """Optional fragment indices are typed selectors, not free-form text."""

    op = LegalOperation(
        op_id="uk-test-malformed-fragment-occurrence",
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(("section", "1"),)),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="Section one.", occurrence=0),
            replacement="Changed.",
        ),
        source=_source(),
        sequence=1,
        provenance_tags=(
            "fragment_substitution:"
            + json.dumps(
                [
                    {
                        "original": "Section one.",
                        "replacement": "Changed.",
                        "occurrence": "not-a-number",
                    }
                ]
            ),
        ),
    )
    adjudications: list[CompileAdjudication] = []

    replayed = replay_uk_ops(_base_statute(), [op], adjudications_out=adjudications)

    assert replayed == _base_statute()
    assert len(adjudications) == 1
    assert adjudications[0].kind == (
        "uk_replay_malformed_fragment_substitution_provenance"
    )
    detail = adjudications[0].detail
    assert detail["reason"] == "item_occurrence_not_integer"
    assert detail["item_index"] == 0


def test_replay_blocks_malformed_rewrite_witness_note_without_text_fallback() -> None:
    """A corrupt rewrite witness cannot disappear into the primary selector."""

    op = LegalOperation(
        op_id="uk-test-malformed-rewrite-witness",
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(("section", "1"),)),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="Section one.", occurrence=0),
            replacement="Changed.",
        ),
        source=_source(),
        sequence=1,
        provenance_tags=("rewrite_witness:{not-json",),
    )
    statute = _base_statute()
    adjudications: list[CompileAdjudication] = []

    replayed = replay_uk_ops(statute, [op], adjudications_out=adjudications)

    assert replayed == statute
    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_malformed_rewrite_witness_provenance"
    detail = adjudications[0].detail
    assert detail["carrier"] == "provenance_tag"
    assert detail["reason"] == "invalid_json"
    assert detail["raw_note_preview"] == "rewrite_witness:{not-json"
    assert detail["strict_disposition"] == "block"

    conserved_adjudications: list[CompileAdjudication] = []
    conserved = replay_uk_ops_conserved(
        statute,
        [op],
        adjudications_out=conserved_adjudications,
    )
    assert conserved.statute == statute
    assert conserved.filter_result.accepted_items == ()
    assert len(conserved.filter_result.rejected_items) == 1
    assert conserved.filter_result.rejected_items[0].reason_code == "uk_apply_no_write"
    assert conserved_adjudications[0].kind == (
        "uk_replay_malformed_rewrite_witness_provenance"
    )


def test_replay_blocks_non_object_rewrite_witness_sidecar() -> None:
    """A payload sidecar with the wrong JSON shape is blocking evidence."""

    op = LegalOperation(
        op_id="uk-test-non-object-rewrite-witness",
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(("section", "1"),)),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="Section one.", occurrence=0),
            replacement="Changed.",
        ),
        payload=IRNode(
            kind=IRNodeKind.SECTION,
            label="1",
            attrs={"rewrite_witness": []},
        ),
        source=_source(),
        sequence=1,
    )
    adjudications: list[CompileAdjudication] = []

    replayed = replay_uk_ops(_base_statute(), [op], adjudications_out=adjudications)

    assert replayed == _base_statute()
    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_malformed_rewrite_witness_provenance"
    assert adjudications[0].detail["carrier"] == "payload.rewrite_witness"
    assert adjudications[0].detail["reason"] == "non_object_payload"


def test_replay_blocks_malformed_rewrite_witness_typed_shape() -> None:
    """Required top-level keys do not authorize malformed nested JSON shape."""

    witness_payload = {
        "effect_witness": {},
        "extraction_witness": {},
        "target_expansion_witness": {},
        "text_rewrite_witness": [],
    }
    op = LegalOperation(
        op_id="uk-test-malformed-rewrite-witness-shape",
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(("section", "1"),)),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="Section one.", occurrence=0),
            replacement="Changed.",
        ),
        source=_source(),
        sequence=1,
        provenance_tags=("rewrite_witness:" + json.dumps(witness_payload),),
    )
    adjudications: list[CompileAdjudication] = []

    replayed = replay_uk_ops(_base_statute(), [op], adjudications_out=adjudications)

    assert replayed == _base_statute()
    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_malformed_rewrite_witness_provenance"
    assert adjudications[0].detail["reason"] == (
        "invalid_typed_shape:text_rewrite_witness_not_object"
    )


def test_replay_blocks_coercive_rewrite_witness_fields() -> None:
    """Typed witness fields cannot silently become defaults or coerced values."""

    cases: tuple[tuple[str, object, str], ...] = (
        ("op_id", 1, "invalid_typed_shape:op_id_not_string"),
        ("sequence", True, "invalid_typed_shape:sequence_not_integer"),
        (
            "source_statute_id",
            1,
            "invalid_typed_shape:statute_id_not_string",
        ),
        (
            "effect_id",
            1,
            "invalid_typed_shape:effect_id_not_string",
        ),
        (
            "text_rewrite_witness",
            {"occurrence": "1"},
            "invalid_typed_shape:occurrence_not_integer",
        ),
        (
            "effect_witness",
            [],
            "invalid_typed_shape:effect_witness_not_object",
        ),
        (
            "effect_applicability",
            "false",
            "invalid_typed_shape:applied_not_boolean",
        ),
        (
            "effect_in_force_dates",
            [1],
            "invalid_typed_shape:in_force_dates_entry_not_string",
        ),
        (
            "effect_effective_date",
            1,
            "invalid_typed_shape:effective_date_not_string",
        ),
        (
            "target_expanded_refs",
            [2],
            "invalid_typed_shape:expanded_refs_entry_not_string",
        ),
        (
            "target_original_ref",
            1,
            "invalid_typed_shape:original_ref_not_string",
        ),
        (
            "extraction_tag",
            1,
            "invalid_typed_shape:extracted_tag_not_string",
        ),
        (
            "text_primary_match",
            1,
            "invalid_typed_shape:primary_match_not_string",
        ),
        (
            "text_rewrite_source",
            1,
            "invalid_typed_shape:rewrite_source_not_string",
        ),
        (
            "target_path",
            [["section", 3]],
            "invalid_typed_shape:target_path_entry_not_string",
        ),
        (
            "anchor_preceding_eid",
            2,
            "invalid_typed_shape:preceding_eid_not_string",
        ),
        (
            "anchor_source",
            1,
            "invalid_typed_shape:anchor_source_not_string",
        ),
        (
            "action",
            "not-a-structural-action",
            "invalid_typed_shape:action_unknown",
        ),
        (
            "target_special",
            "not-a-facet",
            "invalid_typed_shape:target_special_unknown",
        ),
        (
            "target_root",
            "",
            "invalid_typed_shape:target_root_not_nonempty_string",
        ),
        (
            "target_ordinals",
            [[0, "2"]],
            "invalid_typed_shape:target_ordinal_entry_not_integer",
        ),
        (
            "extraction_source_present",
            "false",
            "invalid_typed_shape:extracted_source_present_not_boolean",
        ),
    )

    for index, (field_name, value, expected_reason) in enumerate(cases):
        attrs = _insertion_anchor_witness_attrs(preceding_eid="section-2")
        witness_data = cast(dict[str, Any], attrs["rewrite_witness"])
        if field_name == "effect_applicability":
            effect_data = cast(dict[str, Any], witness_data["effect_witness"])
            applicability = cast(dict[str, Any], effect_data["applicability"])
            applicability["applied"] = value
        elif field_name == "effect_effective_date":
            effect_data = cast(dict[str, Any], witness_data["effect_witness"])
            applicability = cast(dict[str, Any], effect_data["applicability"])
            applicability["effective_date"] = value
        elif field_name == "effect_in_force_dates":
            effect_data = cast(dict[str, Any], witness_data["effect_witness"])
            applicability = cast(dict[str, Any], effect_data["applicability"])
            applicability["in_force_dates"] = value
        elif field_name == "target_expanded_refs":
            expansion = cast(
                dict[str, Any], witness_data["target_expansion_witness"]
            )
            expansion["expanded_refs"] = value
        elif field_name == "target_original_ref":
            expansion = cast(
                dict[str, Any], witness_data["target_expansion_witness"]
            )
            expansion["original_ref"] = value
        elif field_name == "source_statute_id":
            source = cast(dict[str, Any], witness_data["source"])
            source["statute_id"] = value
        elif field_name == "effect_id":
            effect_data = cast(dict[str, Any], witness_data["effect_witness"])
            effect_data["effect_id"] = value
        elif field_name == "extraction_tag":
            extraction = cast(
                dict[str, Any], witness_data["extraction_witness"]
            )
            extraction["extracted_tag"] = value
        elif field_name == "text_primary_match":
            witness_data["text_rewrite_witness"] = {"primary_match": value}
        elif field_name == "text_rewrite_source":
            witness_data["text_rewrite_witness"] = {"rewrite_source": value}
        elif field_name == "target_path":
            target = cast(dict[str, Any], witness_data["target"])
            target["path"] = value
        elif field_name == "target_root":
            target = cast(dict[str, Any], witness_data["target"])
            target["root"] = value
        elif field_name == "target_ordinals":
            target = cast(dict[str, Any], witness_data["target"])
            target["ordinals"] = value
        elif field_name == "anchor_preceding_eid":
            anchor = cast(
                dict[str, Any], witness_data["insertion_anchor_witness"]
            )
            anchor["preceding_eid"] = value
        elif field_name == "anchor_source":
            anchor = cast(
                dict[str, Any], witness_data["insertion_anchor_witness"]
            )
            anchor["anchor_source"] = value
        elif field_name == "target_special":
            target = cast(dict[str, Any], witness_data["target"])
            target["special"] = value
        elif field_name == "extraction_source_present":
            extraction = cast(
                dict[str, Any], witness_data["extraction_witness"]
            )
            extraction["extracted_source_present"] = value
        else:
            witness_data[field_name] = value
        op = LegalOperation(
            op_id=f"uk-test-coercive-rewrite-witness-{index}",
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("section", "3"),)),
            payload=IRNode(
                kind=IRNodeKind.SECTION,
                label="3",
                text="Section three.",
                attrs=attrs,
            ),
            source=_source(),
            sequence=1,
        )
        adjudications: list[CompileAdjudication] = []

        replayed = replay_uk_ops(
            _sort_order_statute(), [op], adjudications_out=adjudications
        )

        assert replayed == _sort_order_statute()
        assert len(adjudications) == 1
        assert adjudications[0].kind == (
            "uk_replay_malformed_rewrite_witness_provenance"
        )
        assert adjudications[0].detail["reason"] == expected_reason


def test_replay_keeps_valid_fragment_substitution_fallback() -> None:
    """A well-formed fragment carrier remains the explicitly owned recovery lane."""

    op = LegalOperation(
        op_id="uk-test-valid-fragment-provenance",
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(("section", "1"),)),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="not present", occurrence=0),
            replacement="Changed",
        ),
        source=_source(),
        sequence=1,
        provenance_tags=(
            "fragment_substitution:"
            + json.dumps([{"original": "Section one.", "replacement": "Changed."}]),
        ),
    )
    adjudications: list[CompileAdjudication] = []

    replayed = replay_uk_ops(_base_statute(), [op], adjudications_out=adjudications)

    assert replayed.body.children[0].text == "Changed."
    assert [row.kind for row in adjudications] == [
        "uk_replay_text_fragment_substitution_fallback_applied",
    ]


def test_replay_uk_ops_emit_mutation_event_for_table_row_replace() -> None:
    mutation_events: list[MutationEvent] = []
    statute = IRStatute(
        statute_id="asc/2021/1",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="159",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="5",
                            children=(
                                IRNode(
                                    kind=IRNodeKind.TABLE,
                                    children=(
                                        IRNode(
                                            kind=IRNodeKind.ROW,
                                            children=(
                                                IRNode(kind=IRNodeKind.CELL, text="Alpha entry"),
                                                IRNode(kind=IRNodeKind.CELL, text="Alpha detail"),
                                            ),
                                        ),
                                        IRNode(
                                            kind=IRNodeKind.ROW,
                                            children=(
                                                IRNode(kind=IRNodeKind.CELL, text="Beta entry"),
                                                IRNode(kind=IRNodeKind.CELL, text="Beta detail"),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    selector = {
        "selector_mode": "relating_entries",
        "relating_texts": (
            "Alpha entry",
            "Beta entry",
        ),
    }
    op = LegalOperation(
        op_id="uk-test-replace-table-rows",
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "159"), ("subsection", "5"))),
        payload=IRNode(
            kind=IRNodeKind.TABLE,
            children=(
                IRNode(
                    kind=IRNodeKind.ROW,
                    children=(
                        IRNode(kind=IRNodeKind.CELL, text="Replacement first column."),
                        IRNode(kind=IRNodeKind.CELL, text="Replacement second column."),
                    ),
                ),
            ),
        ),
        source=_source(),
        sequence=1,
        provenance_tags=(f"table_row_replace_selector:{json.dumps(selector)}",),
    )

    replayed = replay_uk_ops(statute, [op], mutation_events_out=mutation_events)

    table = replayed.body.children[0].children[0].children[0]
    assert len(table.children) == 1
    assert table.children[0].children[0].text == "Replacement first column."
    assert len(mutation_events) == 1
    event = mutation_events[0]
    table_path = (("section", "159"), ("subsection", "5"), ("table", ""))
    assert event.op_id == "uk-test-replace-table-rows"
    assert event.helper == "_replace_table_entry_rows"
    assert event.outcome == "table_rows_replaced"
    assert event.resolved_target_path == _body_path((("section", "159"), ("subsection", "5")))
    assert event.parent_path == _body_path(table_path)
    assert event.replaced_paths == (_body_path(table_path),)
    assert event.reason_code == "source_owned_table_entry_selector"


def test_replay_accounts_malformed_table_row_replace_column_index() -> None:
    """A JSON-valid but non-numeric column field remains a typed residual."""

    statute = IRStatute(
        statute_id="asc/2021/1",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="159",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="5",
                            children=(
                                IRNode(
                                    kind=IRNodeKind.TABLE,
                                    children=(
                                        IRNode(
                                            kind=IRNodeKind.ROW,
                                            children=(
                                                IRNode(kind=IRNodeKind.CELL, text="Alpha entry"),
                                                IRNode(kind=IRNodeKind.CELL, text="Alpha detail"),
                                            ),
                                        ),
                                        IRNode(
                                            kind=IRNodeKind.ROW,
                                            children=(
                                                IRNode(kind=IRNodeKind.CELL, text="Beta entry"),
                                                IRNode(kind=IRNodeKind.CELL, text="Beta detail"),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    selector = {
        "selector_mode": "relating_entry_column",
        "relating_texts": ("Alpha entry", "Beta entry"),
        "column_index": "not-an-integer",
    }
    op = LegalOperation(
        op_id="uk-test-malformed-table-row-replace-column",
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "159"), ("subsection", "5"))),
        payload=IRNode(
            kind=IRNodeKind.ROW,
            children=(IRNode(kind=IRNodeKind.CELL, text="Replacement"),),
        ),
        source=_source(),
        sequence=1,
        provenance_tags=(f"table_row_replace_selector:{json.dumps(selector)}",),
    )
    adjudications: list[CompileAdjudication] = []

    replayed = replay_uk_ops(statute, [op], adjudications_out=adjudications)

    assert replayed == statute
    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_malformed_provenance_selector"
    assert adjudications[0].detail["reason"] == (
        "invalid_typed_shape:column_index_not_integer"
    )
    assert adjudications[0].detail["selector_field"] == "column_index"
    assert adjudications[0].detail["selector_field_raw"] == "not-an-integer"
    assert adjudications[0].detail["strict_disposition"] == "block"


def test_replay_accounts_malformed_table_column_insert_indices() -> None:
    """Column-boundary witnesses remain visible instead of defaulting to zero."""

    selector = {
        "rule_id": "uk_effect_table_column_insert",
        "selector_mode": "between_columns",
        "after_column_index": "not-an-integer",
        "before_column_index": 2,
        "source_payload_mode": "single_column_table",
        "payload_row_count": 1,
        "allow_implicit_subsection_one_table": True,
    }
    op = LegalOperation(
        op_id="uk-test-malformed-table-column-insert-indices",
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "159"), ("subsection", "5"))),
        payload=IRNode(
            kind=IRNodeKind.TABLE,
            children=(
                IRNode(
                    kind=IRNodeKind.ROW,
                    children=(IRNode(kind=IRNodeKind.CELL, text="Inserted"),),
                ),
            ),
        ),
        source=_source(),
        sequence=1,
        provenance_tags=(f"table_column_insert_selector:{json.dumps(selector)}",),
    )
    adjudications: list[CompileAdjudication] = []

    replayed = replay_uk_ops(_table_cell_statute(), [op], adjudications_out=adjudications)

    assert replayed == _table_cell_statute()
    assert len(adjudications) == 1
    detail = adjudications[0].detail
    assert adjudications[0].kind == "uk_replay_malformed_provenance_selector"
    assert detail["reason"] == "invalid_typed_shape:after_column_index_not_integer"
    assert detail["selector_field"] == "after_column_index"
    assert detail["selector_field_raw"] == "not-an-integer"
    assert detail["strict_disposition"] == "block"


def _table_child_list_statute(metadata: str | None) -> IRStatute:
    cell_attrs = (
        {"source_ordered_list_units_json": metadata}
        if metadata is not None
        else {}
    )
    return IRStatute(
        statute_id="ukpga/2006/52",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="132",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="1",
                            children=(
                                IRNode(
                                    kind=IRNodeKind.TABLE,
                                    children=(
                                        IRNode(
                                            kind=IRNodeKind.ROW,
                                            children=(
                                                IRNode(kind=IRNodeKind.CELL, text="1"),
                                                IRNode(kind=IRNodeKind.CELL, text="detention"),
                                                IRNode(
                                                    kind=IRNodeKind.CELL,
                                                    text="leading rate;",
                                                    attrs=cell_attrs,
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )


def _table_child_list_op(
    *,
    source_row_number: object = "1",
    source_column_index: object = "3",
    anchor_kind: object = "paragraph",
    anchor_label: object = "a",
    insert_direction: object = "after",
    payload_attrs: dict[str, object] | None = None,
) -> LegalOperation:
    return LegalOperation(
        op_id="uk-test-table-cell-child-list-metadata-residual",
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "132"), ("subsection", "1"))),
        payload=IRNode(
            kind=IRNodeKind.ITEM,
            label="aa",
            text="corporal in the Royal Marines;",
            attrs=(
                payload_attrs
                if payload_attrs is not None
                else {"source_list_type": "alpha", "source_list_decoration": "parens"}
            ),
        ),
        source=_source(),
        sequence=1,
        provenance_tags=(
            "table_cell_child_list_insert_selector:"
            + json.dumps(
                {
                    "source_table_row_number": source_row_number,
                    "source_table_column_index": source_column_index,
                    "table_child_anchor_kind": anchor_kind,
                    "table_child_anchor_label": anchor_label,
                    "table_child_insert_direction": insert_direction,
                }
            ),
        ),
    )


def test_table_cell_child_list_insert_accounts_malformed_numeric_selector() -> None:
    op = _table_child_list_op(source_row_number="not-a-number")
    adjudications: list[CompileAdjudication] = []

    replayed = replay_uk_ops(
        _table_child_list_statute(
            '[{"label":"a","text":"leading rate;"}]'
        ),
        [op],
        adjudications_out=adjudications,
    )

    assert replayed == _table_child_list_statute(
        '[{"label":"a","text":"leading rate;"}]'
    )
    assert len(adjudications) == 1
    detail = adjudications[0].detail
    assert adjudications[0].kind == "uk_replay_malformed_provenance_selector"
    assert detail["reason"] == (
        "invalid_typed_shape:source_table_row_number_not_integer"
    )
    assert detail["selector_field"] == "source_table_row_number"
    assert detail["selector_field_raw"] == "not-a-number"
    assert detail["strict_disposition"] == "block"


@pytest.mark.parametrize(
    ("field_name", "bad_value"),
    (
        ("table_child_anchor_kind", 9),
        ("table_child_anchor_label", 7),
        ("table_child_insert_direction", False),
    ),
)
def test_table_cell_child_list_insert_blocks_coercive_string_witnesses(
    field_name: str, bad_value: object
) -> None:
    if field_name == "table_child_anchor_kind":
        op = _table_child_list_op(anchor_kind=bad_value)
    elif field_name == "table_child_anchor_label":
        op = _table_child_list_op(anchor_label=bad_value)
    else:
        op = _table_child_list_op(insert_direction=bad_value)
    adjudications: list[CompileAdjudication] = []

    replayed = replay_uk_ops(
        _table_child_list_statute(
            '[{"label":"a","text":"leading rate;"}]'
        ),
        [op],
        adjudications_out=adjudications,
    )

    assert replayed == _table_child_list_statute(
        '[{"label":"a","text":"leading rate;"}]'
    )
    assert len(adjudications) == 1
    detail = adjudications[0].detail
    assert adjudications[0].kind == "uk_replay_malformed_provenance_selector"
    assert detail["reason"] == f"invalid_typed_shape:{field_name}_not_string"
    assert detail["selector_field"] == field_name
    assert detail["strict_disposition"] == "block"


@pytest.mark.parametrize(
    ("field_name", "bad_value"),
    (
        ("label", False),
        ("text", 7),
        ("source_list_type", False),
        ("source_list_decoration", 3.5),
        ("source_list_type", {"unexpected": "object"}),
    ),
)
def test_table_cell_child_list_insert_blocks_coercive_payload_fields(
    field_name: str, bad_value: object
) -> None:
    payload_attrs: dict[str, object] = {
        "source_list_type": "alpha",
        "source_list_decoration": "parens",
    }
    op = _table_child_list_op(payload_attrs=payload_attrs)
    assert op.payload is not None
    payload = op.payload
    if field_name in {"label", "text"}:
        payload = dc_replace(
            payload,
            label=cast(str, bad_value)
            if field_name == "label"
            else payload.label,
            text=cast(str, bad_value) if field_name == "text" else payload.text,
        )
    else:
        payload_attrs[field_name] = bad_value
        payload = dc_replace(payload, attrs=payload_attrs)
    op = dc_replace(op, payload=payload)
    adjudications: list[CompileAdjudication] = []

    replayed = replay_uk_ops(
        _table_child_list_statute('[{"label":"a","text":"leading rate;"}]'),
        [op],
        adjudications_out=adjudications,
    )

    assert replayed == _table_child_list_statute(
        '[{"label":"a","text":"leading rate;"}]'
    )
    residual = next(
        item
        for item in adjudications
        if item.kind == "uk_replay_table_cell_child_list_insert_unresolved"
    )
    assert residual.blocking is True
    assert residual.detail["reason_code"] == "invalid_payload_string_witness"
    assert residual.detail["payload_field"] == field_name
    assert residual.detail["strict_disposition"] == "block"


def test_table_cell_child_list_insert_accepts_empty_optional_list_metadata() -> None:
    op = _table_child_list_op(
        payload_attrs={"source_list_type": "", "source_list_decoration": ""}
    )
    adjudications: list[CompileAdjudication] = []

    replayed = replay_uk_ops(
        _table_child_list_statute('[{"label":"a","text":"leading rate;"}]'),
        [op],
        adjudications_out=adjudications,
    )

    cell = replayed.body.children[0].children[0].children[0].children[0].children[2]
    units = json.loads(cell.attrs["source_ordered_list_units_json"])
    assert units[1] == {
        "source_list_type": "",
        "source_list_decoration": "",
        "label": "aa",
        "text": "corporal in the Royal Marines;",
    }
    assert any(
        item.kind == "uk_replay_table_cell_child_list_insert_resolved"
        for item in adjudications
    )


def test_table_cell_child_list_insert_accounts_ordered_list_metadata_residuals() -> None:
    cases = (
        (None, "missing"),
        ("{not-json", "invalid_json"),
        ("{}", "not_list"),
        ("[]", "empty"),
        ('[{"label":"a"}]', "item_invalid"),
    )
    for metadata, status in cases:
        adjudications: list[CompileAdjudication] = []
        replayed = replay_uk_ops(
            _table_child_list_statute(metadata),
            [_table_child_list_op()],
            adjudications_out=adjudications,
        )

        cell = replayed.body.children[0].children[0].children[0].children[0].children[2]
        assert cell.text == "leading rate;"
        residual = next(
            item
            for item in adjudications
            if item.kind == "uk_replay_table_cell_child_list_insert_unresolved"
        )
        assert residual.blocking is True
        assert residual.detail["reason_code"] == f"ordered_list_metadata_{status}"
        assert residual.detail["metadata_status"] == status


def test_replay_uk_ops_emit_mutation_event_for_table_cell_child_list_insert() -> None:
    mutation_events: list[MutationEvent] = []
    selector = {
        "source_table_row_number": "1",
        "source_table_column_index": "3",
        "table_child_anchor_kind": "paragraph",
        "table_child_anchor_label": "a",
        "table_child_insert_direction": "after",
    }
    statute = IRStatute(
        statute_id="ukpga/2006/52",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="132",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="1",
                            children=(
                                IRNode(
                                    kind=IRNodeKind.TABLE,
                                    children=(
                                        IRNode(
                                            kind=IRNodeKind.ROW,
                                            children=(
                                                IRNode(kind=IRNodeKind.CELL, text="1"),
                                                IRNode(kind=IRNodeKind.CELL, text="detention"),
                                                IRNode(
                                                    kind=IRNodeKind.CELL,
                                                    text=(
                                                        "only if-\n\n"
                                                        "leading rate;\n\n\n\n"
                                                        "lance corporal or lance bombardier;"
                                                    ),
                                                    attrs={
                                                        "source_rule_id": (
                                                            "uk_table_cell_ordered_list_units_preserved"
                                                        ),
                                                        "source_ordered_list_units_json": json.dumps(
                                                            [
                                                                {
                                                                    "source_list_type": "alpha",
                                                                    "source_list_decoration": "parens",
                                                                    "label": "a",
                                                                    "text": "leading rate;",
                                                                },
                                                                {
                                                                    "source_list_type": "alpha",
                                                                    "source_list_decoration": "parens",
                                                                    "label": "b",
                                                                    "text": (
                                                                        "lance corporal or lance bombardier;"
                                                                    ),
                                                                },
                                                            ],
                                                            separators=(",", ":"),
                                                        ),
                                                    },
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    op = LegalOperation(
        op_id="uk-test-table-cell-child-list-insert",
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "132"), ("subsection", "1"))),
        payload=IRNode(
            kind=IRNodeKind.ITEM,
            label="aa",
            text="corporal in the Royal Marines;",
            attrs={"source_list_type": "alpha", "source_list_decoration": "parens"},
        ),
        source=_source(),
        sequence=1,
        provenance_tags=(f"table_cell_child_list_insert_selector:{json.dumps(selector)}",),
    )

    replayed = replay_uk_ops(statute, [op], mutation_events_out=mutation_events)

    cell = replayed.body.children[0].children[0].children[0].children[0].children[2]
    assert " ".join(str(cell.text or "").split()) == (
        "only if- leading rate; corporal in the Royal Marines; "
        "lance corporal or lance bombardier;"
    )
    assert len(mutation_events) == 1
    event = mutation_events[0]
    cell_path = (
        ("section", "132"),
        ("subsection", "1"),
        ("table", ""),
        ("row", ""),
        ("cell", ""),
    )
    assert event.op_id == "uk-test-table-cell-child-list-insert"
    assert event.helper == "_replace_node_in_statute"
    assert event.outcome == "replaced_node"
    assert event.resolved_target_path == _body_path((("section", "132"), ("subsection", "1")))
    assert event.parent_path == _body_path(cell_path[:-1])
    assert event.replaced_paths == (_body_path(cell_path),)


def test_replay_uk_ops_emit_mutation_event_for_schedule_table_row_insert() -> None:
    mutation_events: list[MutationEvent] = []
    statute = IRStatute(
        statute_id="ukpga/2000/1",
        title="Test Act",
        body=IRNode(kind=IRNodeKind.BODY, children=()),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="1",
                children=(
                    IRNode(
                        kind=IRNodeKind.TABLE,
                        children=(
                            IRNode(
                                kind=IRNodeKind.ROW,
                                children=(IRNode(kind=IRNodeKind.CELL, text="Existing row."),),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    selector = {"direction": "end"}
    op = LegalOperation(
        op_id="uk-test-insert-schedule-table-row",
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("schedule", "1"),)),
        payload=IRNode(
            kind=IRNodeKind.TABLE,
            children=(
                IRNode(
                    kind=IRNodeKind.ROW,
                    children=(IRNode(kind=IRNodeKind.CELL, text="Inserted schedule row."),),
                ),
            ),
        ),
        source=_source(),
        sequence=1,
        provenance_tags=(f"schedule_table_end_rows_selector:{json.dumps(selector)}",),
    )

    replayed = replay_uk_ops(statute, [op], mutation_events_out=mutation_events)

    table = replayed.supplements[0].children[0]
    assert [row.children[0].text for row in table.children] == [
        "Existing row.",
        "Inserted schedule row.",
    ]
    assert len(mutation_events) == 1
    event = mutation_events[0]
    table_path = (("schedule", "1"), ("table", ""))
    assert event.op_id == "uk-test-insert-schedule-table-row"
    assert event.helper == "_insert_schedule_list_entry_table_rows"
    assert event.outcome == "schedule_table_rows_inserted"
    assert event.resolved_target_path == _supplements_path((("schedule", "1"),))
    assert event.parent_path == _supplements_path(table_path)
    assert event.replaced_paths == (_supplements_path(table_path),)
    assert event.reason_code == "explicit_schedule_end_unique_table"


def test_replay_uk_ops_emit_mutation_event_for_schedule_list_entry_insert() -> None:
    mutation_events: list[MutationEvent] = []
    selector = {
        "direction": "end",
        "placement_family": "definition_list_end_from_source_range",
    }
    op = LegalOperation(
        op_id="uk-test-insert-schedule-entry",
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("schedule", "1"),)),
        payload=IRNode(kind=IRNodeKind.SCHEDULE_ENTRY, text="Gamma entry"),
        source=_source(),
        sequence=1,
        provenance_tags=(f"schedule_list_entry_selector:{json.dumps(selector)}",),
    )

    replayed = replay_uk_ops(_schedule_entry_statute(), [op], mutation_events_out=mutation_events)

    assert [child.text for child in replayed.supplements[0].children] == [
        "Alpha entry",
        "Beta entry",
        "Gamma entry",
    ]
    assert len(mutation_events) == 1
    event = mutation_events[0]
    schedule_path = (("schedule", "1"),)
    assert event.op_id == "uk-test-insert-schedule-entry"
    assert event.helper == "_insert_schedule_list_entry"
    assert event.outcome == "schedule_list_entry_inserted"
    assert event.resolved_target_path == _supplements_path(schedule_path)
    assert event.parent_path == _supplements_path(schedule_path)
    assert event.replaced_paths == (_supplements_path(schedule_path),)
    assert event.reason_code == "definition_list_end_direct_entry_boundary"


def test_replay_uk_ops_emit_mutation_event_for_grouped_schedule_list_entry_insert() -> None:
    mutation_events: list[MutationEvent] = []
    selector = {
        "direction": "after",
        "anchor_text": "Scottish Environment Protection Agency",
        "inserted_text": "Scottish Fire and Rescue Service",
    }
    op = LegalOperation(
        op_id="uk-test-insert-grouped-schedule-entry",
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("schedule", "5"),)),
        payload=IRNode(kind=IRNodeKind.SCHEDULE_ENTRY, text="Scottish Fire and Rescue Service"),
        source=_source(),
        sequence=1,
        provenance_tags=(f"schedule_list_entry_selector:{json.dumps(selector)}",),
    )
    statute = IRStatute(
        statute_id="asp/2010/8",
        title="Test Act",
        body=IRNode(kind=IRNodeKind.BODY, children=()),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="SCHEDULE 5",
                children=(
                    IRNode(
                        kind=IRNodeKind.P1GROUP,
                        text="Scottish public authorities with mixed functions or no reserved functions",
                        children=(
                            IRNode(kind=IRNodeKind.SCHEDULE_ENTRY, text="Scottish Environment Protection Agency"),
                            IRNode(kind=IRNodeKind.SCHEDULE_ENTRY, text="Scottish Legal Aid Board"),
                        ),
                    ),
                ),
            ),
        ),
    )

    replayed = replay_uk_ops(statute, [op], mutation_events_out=mutation_events)

    group = replayed.supplements[0].children[0]
    assert [child.text for child in group.children] == [
        "Scottish Environment Protection Agency",
        "Scottish Fire and Rescue Service",
        "Scottish Legal Aid Board",
    ]
    assert len(mutation_events) == 1
    event = mutation_events[0]
    group_path = (("schedule", "SCHEDULE 5"), ("p1group", ""))
    assert event.op_id == "uk-test-insert-grouped-schedule-entry"
    assert event.helper == "_insert_schedule_list_entry"
    assert event.outcome == "schedule_list_entry_inserted"
    assert event.resolved_target_path == _supplements_path((("schedule", "5"),))
    assert event.parent_path == _supplements_path(group_path)
    assert event.replaced_paths == (_supplements_path(group_path),)
    assert event.reason_code == "anchor_unique_in_schedule_child_group"


def test_replay_uk_ops_emit_mutation_event_for_schedule_list_entry_repeal() -> None:
    mutation_events: list[MutationEvent] = []
    selector = {"anchors": ["Alpha entry"]}
    op = LegalOperation(
        op_id="uk-test-repeal-schedule-entry",
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=(("schedule", "1"),)),
        source=_source(),
        sequence=1,
        provenance_tags=(f"schedule_list_entry_repeal_selector:{json.dumps(selector)}",),
    )

    replayed = replay_uk_ops(_schedule_entry_statute(), [op], mutation_events_out=mutation_events)

    assert [child.text for child in replayed.supplements[0].children] == ["Beta entry"]
    assert len(mutation_events) == 1
    event = mutation_events[0]
    schedule_path = (("schedule", "1"),)
    assert event.op_id == "uk-test-repeal-schedule-entry"
    assert event.helper == "_repeal_schedule_list_entries"
    assert event.outcome == "schedule_list_entries_repealed"
    assert event.resolved_target_path == _supplements_path(schedule_path)
    assert event.parent_path == _supplements_path(schedule_path)
    assert event.replaced_paths == (_supplements_path(schedule_path),)
    assert event.reason_code == "explicit_entry_anchors_unique"


def test_replay_uk_ops_emit_mutation_event_for_schedule_list_entry_replace() -> None:
    mutation_events: list[MutationEvent] = []
    selector = {"anchor": "Beta entry"}
    op = LegalOperation(
        op_id="uk-test-replace-schedule-entry",
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("schedule", "1"),)),
        payload=IRNode(kind=IRNodeKind.SCHEDULE_ENTRY, text="Beta replacement"),
        source=_source(),
        sequence=1,
        provenance_tags=(f"schedule_list_entry_replace_selector:{json.dumps(selector)}",),
    )

    replayed = replay_uk_ops(_schedule_entry_statute(), [op], mutation_events_out=mutation_events)

    assert [child.text for child in replayed.supplements[0].children] == [
        "Alpha entry",
        "Beta replacement",
    ]
    assert len(mutation_events) == 1
    event = mutation_events[0]
    schedule_path = (("schedule", "1"),)
    assert event.op_id == "uk-test-replace-schedule-entry"
    assert event.helper == "_replace_schedule_list_entry"
    assert event.outcome == "schedule_list_entry_replaced"
    assert event.resolved_target_path == _supplements_path(schedule_path)
    assert event.parent_path == _supplements_path(schedule_path)
    assert event.replaced_paths == (_supplements_path(schedule_path),)
    assert event.reason_code == "explicit_entry_anchor_unique"


def test_replay_uk_ops_emit_mutation_event_for_sibling_renumber() -> None:
    mutation_events: list[MutationEvent] = []
    statute = IRStatute(
        statute_id="ukpga/2000/1",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(kind=IRNodeKind.SECTION, label="9", text="Section 9 text."),
            ),
        ),
    )
    op = LegalOperation(
        op_id="uk-test-renumber-section",
        action=StructuralAction.RENUMBER,
        target=LegalAddress(path=(("section", "9"),)),
        destination=LegalAddress(path=(("section", "8"),)),
        source=_source(),
        sequence=1,
    )

    replayed = replay_uk_ops(statute, [op], mutation_events_out=mutation_events)

    assert [child.label for child in replayed.body.children] == ["8"]
    assert len(mutation_events) == 1
    event = mutation_events[0]
    assert event.op_id == "uk-test-renumber-section"
    assert event.action == "renumber"
    assert event.helper == "_apply_same_parent_sibling_renumber"
    assert event.outcome == "renumbered_node"
    assert event.resolved_target_path == _body_path((("section", "9"),))
    assert event.parent_path == _body_path(())
    assert event.renumbered_paths == (
        (_body_path((("section", "9"),)), _body_path((("section", "8"),))),
    )
    assert event.created_paths == ()
    assert event.removed_paths == ()
    assert event.replaced_paths == ()


def test_replay_rejects_cross_root_renumber_without_relabeling_source() -> None:
    before = _base_statute()
    op = LegalOperation(
        op_id="uk-test-cross-root-renumber",
        sequence=1,
        action=StructuralAction.RENUMBER,
        target=LegalAddress(
            path=(("section", "1"),),
            root="body",
        ),
        destination=LegalAddress(
            path=(("section", "2"),),
            root="supplements",
        ),
        source=_source(),
    )
    adjudications: list[CompileAdjudication] = []

    replayed = replay_uk_ops(
        before,
        [op],
        adjudications_out=adjudications,
        allow_oracle_alignment=False,
    )

    assert replayed == before
    assert [item.kind for item in adjudications] == [
        "uk_replay_renumber_root_mismatch",
    ]
    assert adjudications[0].detail["reason_code"] == "renumber_destination_root_mismatch"


def test_same_parent_sibling_renumber_reindexes_warm_eid_lookup() -> None:
    statute = IRStatute(
        statute_id="ukpga/2000/1",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="9",
                    text="Section 9 text.",
                    attrs={"eId": "section-9"},
                ),
            ),
        ),
    )
    executor = UKReplayExecutor(statute, adjudications_out=[])
    warm_node, _warm_parent, _warm_idx = executor._find_node_and_parent_statute("section-9")
    assert warm_node is not None

    executor.apply_op(
        LegalOperation(
            op_id="uk-test-renumber-section",
            action=StructuralAction.RENUMBER,
            target=LegalAddress(path=(("section", "9"),)),
            destination=LegalAddress(path=(("section", "8"),)),
            source=_source(),
            sequence=1,
        )
    )

    old_node, _old_parent, _old_idx = executor._find_node_and_parent_statute("section-9")
    new_node, _new_parent, _new_idx = executor._find_node_and_parent_statute("section-8")
    assert old_node is None
    assert new_node is not None
    assert new_node.label == "8"
    assert executor._structure_mutation_serial == 1


def test_replay_uk_ops_emit_mutation_event_for_parent_sibling_promotion_renumber() -> None:
    mutation_events: list[MutationEvent] = []
    statute = IRStatute(
        statute_id="ukpga/2000/6",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="3A",
                    attrs={"eId": "section-3A"},
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="4",
                            text="",
                            attrs={"eId": "section-3A-4"},
                            children=(
                                IRNode(
                                    kind=IRNodeKind.PARAGRAPH,
                                    label="a",
                                    text="a Retained paragraph.",
                                    attrs={"eId": "section-3A-4-a"},
                                ),
                                IRNode(
                                    kind=IRNodeKind.PARAGRAPH,
                                    label="b",
                                    text="b Promoted paragraph.",
                                    attrs={"eId": "section-3A-4-b"},
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    op = LegalOperation(
        op_id="uk-test-renumber-3a-4-b",
        action=StructuralAction.RENUMBER,
        target=LegalAddress(
            path=(("section", "3a"), ("subsection", "4"), ("paragraph", "b"))
        ),
        destination=LegalAddress(path=(("section", "3a"), ("subsection", "4a"))),
        source=_source(),
        sequence=1,
        witness_rule_id="uk_effect_metadata_parent_sibling_promotion_renumber_lowered",
    )

    replayed = replay_uk_ops(statute, [op], mutation_events_out=mutation_events)

    section = replayed.body.children[0]
    assert [(child.kind, child.label) for child in section.children] == [
        (IRNodeKind.SUBSECTION, "4"),
        (IRNodeKind.SUBSECTION, "4a"),
    ]
    assert [(child.kind, child.label) for child in section.children[0].children] == [
        (IRNodeKind.PARAGRAPH, "a")
    ]
    assert section.children[1].text == "4aPromoted paragraph."
    assert section.children[1].attrs["eId"] == "section-3a-4a"
    assert len(mutation_events) == 1
    event = mutation_events[0]
    assert event.op_id == "uk-test-renumber-3a-4-b"
    assert event.action == "renumber"
    assert event.helper == "_apply_parent_sibling_promotion_renumber"
    assert event.outcome == "renumbered_node"
    assert event.resolved_target_path == _body_path(
        (("section", "3a"), ("subsection", "4"), ("paragraph", "b"))
    )
    assert event.parent_path == _body_path((("section", "3A"),))
    assert event.renumbered_paths == (
        (
            _body_path((("section", "3A"), ("subsection", "4"), ("paragraph", "b"))),
            _body_path((("section", "3A"), ("subsection", "4a"))),
        ),
    )


def test_definition_anchor_lexical_variants_are_narrow_and_deduplicated() -> None:
    assert _uk_definition_term_lexical_variants("") == ()
    assert _uk_definition_term_lexical_variants("education") == ("educational",)
    assert _uk_definition_term_lexical_variants("educational") == ("education",)
    assert _uk_definition_term_lexical_variants("education educational") == (
        "educational educational",
        "education education",
    )
    assert _uk_definition_term_lexical_variants("educational educational") == (
        "education educational",
        "educational education",
    )
    assert _uk_definition_term_lexical_variants("health") == ()


def test_uk_ordinal_to_int_accepts_words_adverbs_and_numeric_suffixes() -> None:
    assert _uk_ordinal_to_int("") is None
    assert _uk_ordinal_to_int("second") == 2
    assert _uk_ordinal_to_int("secondly") == 2
    assert _uk_ordinal_to_int("  3rd. ") == 3
    assert _uk_ordinal_to_int("12th") == 12
    assert _uk_ordinal_to_int("eleventh") is None


def test_rewrite_definition_entry_text_records_predicate_recovery() -> None:
    rewritten, applied, recovery_rule_ids = _rewrite_definition_entry_text(
        '"regulated activity" shall be construed as activity within section 1;',
        term="regulated activity",
        replacement="",
        allow_punctuation_spacing=False,
        allow_word_punctuation_elision=False,
    )

    assert applied is True
    assert rewritten == ""
    assert recovery_rule_ids == ("uk_replay_definition_predicate_shall_construed_normalized",)


def test_rewrite_definition_entry_text_rejects_missing_entry() -> None:
    original = '"charge" means one;'

    rewritten, applied, recovery_rule_ids = _rewrite_definition_entry_text(
        original,
        term="fee",
        replacement='"fee" means three;',
        allow_punctuation_spacing=False,
        allow_word_punctuation_elision=False,
    )

    assert applied is False
    assert rewritten == original
    assert recovery_rule_ids == ()


def test_remove_trailing_context_word_preserves_trailing_punctuation() -> None:
    assert _remove_trailing_context_word("paragraph (a), or;", "or") == (
        "paragraph (a);",
        True,
    )
    assert _remove_trailing_context_word("paragraph (a), or", "or") == (
        "paragraph (a)",
        True,
    )
    assert _remove_trailing_context_word("paragraph (a), then", "or") == (
        "paragraph (a), then",
        False,
    )


def test_delete_source_carried_child_text_uses_exact_witness_first() -> None:
    assert _delete_source_carried_child_text(
        "paragraph (a), or",
        original=", or",
        allow_punctuation_spacing=False,
        allow_word_punctuation_elision=False,
    ) == ("paragraph (a)", True)


def test_delete_source_carried_child_text_uses_patch_pattern_recovery() -> None:
    assert _delete_source_carried_child_text(
        "the Welsh  Ministers",
        original="Welsh Ministers",
        allow_punctuation_spacing=True,
        allow_word_punctuation_elision=True,
    ) == ("the ", True)


def test_delete_source_carried_child_text_rejects_missing_witness() -> None:
    original = "paragraph (a), and"

    assert _delete_source_carried_child_text(
        original,
        original=", or",
        allow_punctuation_spacing=False,
        allow_word_punctuation_elision=False,
    ) == (original, False)


def test_insert_at_end_of_definition_text_inserts_before_next_definition() -> None:
    rewritten, applied = _insert_at_end_of_definition_text(
        '"primary legislation" means an Act; "secondary legislation" means regulations;',
        term="primary legislation",
        replacement="or Measure",
        allow_punctuation_spacing=False,
        allow_word_punctuation_elision=False,
    )

    assert applied is True
    assert rewritten == (
        '"primary legislation" means an Act or Measure; '
        '"secondary legislation" means regulations;'
    )


def test_insert_at_end_of_definition_text_inserts_before_terminal_punctuation() -> None:
    rewritten, applied = _insert_at_end_of_definition_text(
        '"primary legislation" means an Act.',
        term="primary legislation",
        replacement=", Measure or Order",
        allow_punctuation_spacing=False,
        allow_word_punctuation_elision=False,
    )

    assert applied is True
    assert rewritten == '"primary legislation" means an Act, Measure or Order.'


def test_insert_at_end_of_definition_text_rejects_ambiguous_definition() -> None:
    original = '"primary legislation" means an Act; "primary legislation" includes a Measure;'

    rewritten, applied = _insert_at_end_of_definition_text(
        original,
        term="primary legislation",
        replacement="or Order",
        allow_punctuation_spacing=False,
        allow_word_punctuation_elision=False,
    )

    assert applied is False
    assert rewritten == original


def test_rewrite_definition_range_to_end_text_preserves_entry_terminator() -> None:
    rewritten, applied = _rewrite_definition_range_to_end_text(
        (
            '"primary legislation" means an Act, Measure or Order; '
            '"secondary legislation" means regulations;'
        ),
        term="primary legislation",
        start_anchor="Measure",
        replacement="instrument",
        occurrence=0,
        allow_punctuation_spacing=False,
        allow_word_punctuation_elision=False,
    )

    assert applied is True
    assert rewritten == (
        '"primary legislation" means an Act, instrument; '
        '"secondary legislation" means regulations;'
    )


def test_rewrite_definition_range_to_end_text_uses_source_occurrence() -> None:
    rewritten, applied = _rewrite_definition_range_to_end_text(
        (
            '"joint fire board" means a board constituted by a scheme, '
            'and includes a board under older law;'
        ),
        term="joint fire board",
        start_anchor="board",
        replacement="and rescue board constituted by an amalgamation scheme;",
        occurrence=2,
        allow_punctuation_spacing=False,
        allow_word_punctuation_elision=False,
    )

    assert applied is True
    assert rewritten == (
        '"joint fire board" means a and rescue board constituted by an amalgamation scheme;'
    )


def test_rewrite_definition_range_text_uses_requested_occurrence_pair() -> None:
    rewritten, applied = _rewrite_definition_range_text(
        '"entity" means firm, body, firm or partnership;',
        term="entity",
        start_anchor="firm",
        end_anchor="partnership",
        replacement="company",
        occurrence=2,
        end_occurrence=1,
        allow_punctuation_spacing=False,
        allow_word_punctuation_elision=False,
    )

    assert applied is True
    assert rewritten == '"entity" means firm, body, company;'


def test_rewrite_each_anchor_in_definition_entry_text_rewrites_all_matches() -> None:
    rewritten, applied = _rewrite_each_anchor_in_definition_entry_text(
        '"entity" means firm, body, firm or partnership;',
        term="entity",
        anchor="firm",
        replacement="company",
        allow_punctuation_spacing=False,
        allow_word_punctuation_elision=False,
    )

    assert applied is True
    assert rewritten == '"entity" means company, body, company or partnership;'


def test_rewrite_anchor_in_definition_entry_text_rejects_ambiguous_anchor() -> None:
    original = '"entity" means firm, body, firm or partnership;'

    rewritten, applied = _rewrite_anchor_in_definition_entry_text(
        original,
        term="entity",
        anchor="firm",
        replacement="company",
        allow_punctuation_spacing=False,
        allow_word_punctuation_elision=False,
    )

    assert applied is False
    assert rewritten == original


def test_rewrite_anchor_in_definition_entry_text_rewrites_unique_anchor() -> None:
    rewritten, applied = _rewrite_anchor_in_definition_entry_text(
        '"entity" means firm, body or partnership;',
        term="entity",
        anchor="body",
        replacement="company",
        allow_punctuation_spacing=False,
        allow_word_punctuation_elision=False,
    )

    assert applied is True
    assert rewritten == '"entity" means firm, company or partnership;'


def test_rewrite_after_anchor_to_end_text_uses_exact_anchor_occurrence() -> None:
    rewritten, applied = _rewrite_after_anchor_to_end_text(
        "before anchor one, before anchor two, discarded tail",
        anchor="anchor",
        replacement="kept tail",
        occurrence=2,
        allow_punctuation_spacing=False,
        allow_word_punctuation_elision=False,
    )

    assert applied is True
    assert rewritten == "before anchor one, before anchor kept tail"


def test_rewrite_after_anchor_to_before_final_word_preserves_connector() -> None:
    rewritten, applied = _rewrite_after_anchor_to_before_final_word_text(
        "if applied) old tail and",
        anchor="applied)",
        final_word="and",
        replacement="new tail",
        occurrence=0,
        allow_punctuation_spacing=False,
        allow_word_punctuation_elision=False,
    )

    assert applied is True
    assert rewritten == "if applied) new tail and"


def test_rewrite_after_anchor_to_before_final_word_rejects_missing_final_connector() -> None:
    original = "if applied) old tail or"

    rewritten, applied = _rewrite_after_anchor_to_before_final_word_text(
        original,
        anchor="applied)",
        final_word="and",
        replacement="new tail",
        occurrence=0,
        allow_punctuation_spacing=False,
        allow_word_punctuation_elision=False,
    )

    assert applied is False
    assert rewritten == original


def test_rewrite_after_anchor_to_end_text_uses_normalized_anchor() -> None:
    rewritten, applied = _rewrite_after_anchor_to_end_text(
        "prefix Welsh  Ministers old tail",
        anchor="Welsh Ministers",
        replacement="new tail",
        occurrence=0,
        allow_punctuation_spacing=True,
        allow_word_punctuation_elision=True,
    )

    assert applied is True
    assert rewritten == "prefix Welsh Ministers new tail"


def test_rewrite_after_anchor_to_end_text_rejects_missing_anchor() -> None:
    original = "prefix Scottish Ministers old tail"

    rewritten, applied = _rewrite_after_anchor_to_end_text(
        original,
        anchor="Welsh Ministers",
        replacement="new tail",
        occurrence=0,
        allow_punctuation_spacing=True,
        allow_word_punctuation_elision=True,
    )

    assert applied is False
    assert rewritten == original


def test_find_text_range_start_index_exact_anchor_has_no_recovery() -> None:
    start_idx, recovery_rule_ids = _find_text_range_start_index(
        "alpha beta alpha gamma",
        "alpha",
        occurrence=0,
        allow_punctuation_spacing=False,
        allow_word_punctuation_elision=False,
    )

    assert start_idx == 0
    assert recovery_rule_ids == ()


def test_find_text_range_start_index_word_boundary_recovery_is_visible() -> None:
    start_idx, recovery_rule_ids = _find_text_range_start_index(
        "alpha secular secularism",
        "secular",
        occurrence=1,
        allow_punctuation_spacing=False,
        allow_word_punctuation_elision=False,
    )

    assert start_idx == 6
    assert recovery_rule_ids == ("uk_replay_text_range_anchor_word_boundary_normalized",)


def test_find_text_range_start_index_patch_pattern_fallback() -> None:
    start_idx, recovery_rule_ids = _find_text_range_start_index(
        "alpha Welsh  Ministers gamma",
        "Welsh Ministers",
        occurrence=0,
        allow_punctuation_spacing=True,
        allow_word_punctuation_elision=True,
    )

    assert start_idx == 6
    assert recovery_rule_ids == ()


def test_find_text_range_start_index_rejects_missing_anchor() -> None:
    start_idx, recovery_rule_ids = _find_text_range_start_index(
        "alpha beta gamma",
        "delta",
        occurrence=0,
        allow_punctuation_spacing=True,
        allow_word_punctuation_elision=True,
    )

    assert start_idx == -1
    assert recovery_rule_ids == ()


def test_find_descendant_path_by_kind_label_returns_first_document_order_match() -> None:
    root = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(
            IRNode(kind=IRNodeKind.PARAGRAPH, label="a"),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                children=(IRNode(kind=IRNodeKind.PARAGRAPH, label="a"),),
            ),
        ),
    )

    assert _find_descendant_path_by_kind_label(root, kind="paragraph", label="a") == (0,)
    assert _find_descendant_path_by_kind_label(root, kind="paragraph", label="b") is None


def test_collect_descendant_paths_by_label_and_kinds_preserves_document_order() -> None:
    root = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(
            IRNode(kind=IRNodeKind.ITEM, label="2"),
            IRNode(kind=IRNodeKind.PARAGRAPH, label="2"),
            IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="3"),
        ),
    )

    assert _collect_descendant_paths_by_label_and_kinds(
        root,
        label="2",
        allowed_kinds={"paragraph", "item"},
    ) == [(0,), (1,)]


def test_definition_child_insert_payload_preserves_ordered_list_metadata() -> None:
    anchor_suffix, children = _definition_child_insert_payload(
        "; or c third condition; d fourth condition;",
        term="regulated activity",
    )

    assert anchor_suffix == "; or"
    assert [child.text for child in children] == ["third condition;", "fourth condition;"]
    assert [child.attrs["definition_child_label"] for child in children] == ["c", "d"]
    assert {child.attrs["definition_term"] for child in children} == {"regulated activity"}
    assert {child.attrs["source_rule_id"] for child in children} == {
        "uk_definition_ordered_list_child_preserved"
    }


def test_insert_after_definition_text_reports_anchor_recoveries_in_order() -> None:
    rewritten, applied, recovery_rule_ids = _insert_after_definition_text(
        (
            '"directed" and "intrusive", in relation to surveillance, '
            'shall be construed in accordance with section 1; "ordinary" means usual;'
        ),
        term="intrusive",
        replacement='"joint operation" means an operation involving two forces;',
        allow_punctuation_spacing=False,
        allow_word_punctuation_elision=False,
    )

    assert applied is True
    assert rewritten == (
        '"directed" and "intrusive", in relation to surveillance, '
        'shall be construed in accordance with section 1; '
        '"joint operation" means an operation involving two forces; "ordinary" means usual;'
    )
    assert recovery_rule_ids == (
        "uk_replay_definition_anchor_qualifier_phrase_normalized",
        "uk_replay_definition_anchor_conjoined_term_normalized",
        "uk_replay_after_definition_text_insert_applied",
    )


def test_insert_after_definition_text_rejects_unbounded_anchor() -> None:
    original = 'The words directed and intrusive appear in prose; "ordinary" means usual;'

    rewritten, applied, recovery_rule_ids = _insert_after_definition_text(
        original,
        term="intrusive",
        replacement='"joint operation" means an operation involving two forces;',
        allow_punctuation_spacing=False,
        allow_word_punctuation_elision=False,
    )

    assert applied is False
    assert rewritten == original
    assert recovery_rule_ids == ()


def test_rewrite_flat_definition_child_ordinal_text_replaces_segment() -> None:
    rewritten, applied = _rewrite_flat_definition_child_ordinal_text(
        (
            '"review partner" means a local authority; '
            'a clinical commissioning group; a Health Authority; a person; '
            '"other" means another value;'
        ),
        term="review partner",
        child_label="c",
        replacement="an integrated care board, or",
        allow_punctuation_spacing=False,
        allow_word_punctuation_elision=False,
    )

    assert applied is True
    assert rewritten == (
        '"review partner" means a local authority; '
        'a clinical commissioning group; an integrated care board, or; '
        'a person; "other" means another value;'
    )


def test_rewrite_flat_definition_child_ordinal_text_deletes_segment() -> None:
    rewritten, applied = _rewrite_flat_definition_child_ordinal_text(
        (
            '"relevant provision" means section 39(1); section 40(1); '
            'section 41(1); section 42(1); "other provision" means paragraph (d);'
        ),
        term="relevant provision",
        child_label="d",
        replacement="",
        allow_punctuation_spacing=False,
        allow_word_punctuation_elision=False,
    )

    assert applied is True
    assert rewritten == (
        '"relevant provision" means section 39(1); section 40(1); '
        'section 41(1); "other provision" means paragraph (d);'
    )


def test_rewrite_flat_definition_child_ordinal_text_rejects_missing_child() -> None:
    original = '"review partner" means a local authority; "other" means another value;'

    rewritten, applied = _rewrite_flat_definition_child_ordinal_text(
        original,
        term="review partner",
        child_label="c",
        replacement="an integrated care board, or",
        allow_punctuation_spacing=False,
        allow_word_punctuation_elision=False,
    )

    assert applied is False
    assert rewritten == original


def test_rewrite_flat_definition_child_inner_text_appends_at_child_end() -> None:
    rewritten, applied = _rewrite_flat_definition_child_inner_text(
        (
            '"relevant policies" means first policy; second policy; '
            '"other" means another value;'
        ),
        term="relevant policies",
        child_label="b",
        pattern="",
        replacement_text="including local plans",
        child_after_anchor=False,
        child_at_end=True,
        occurrence=0,
        allow_punctuation_spacing=False,
        allow_word_punctuation_elision=False,
    )

    assert applied is True
    assert rewritten == (
        '"relevant policies" means first policy;second policy; including local plans '
        '"other" means another value;'
    )


def test_rewrite_flat_definition_child_inner_text_replaces_unique_child_witness() -> None:
    rewritten, applied = _rewrite_flat_definition_child_inner_text(
        (
            '"relevant policies" means first policy; second policy applies; '
            '"other" means another value;'
        ),
        term="relevant policies",
        child_label="b",
        pattern="applies",
        replacement_text="is relevant",
        child_after_anchor=False,
        child_at_end=False,
        occurrence=0,
        allow_punctuation_spacing=False,
        allow_word_punctuation_elision=False,
    )

    assert applied is True
    assert rewritten == (
        '"relevant policies" means first policy; second policy is relevant; '
        '"other" means another value;'
    )


def test_rewrite_flat_definition_child_inner_text_rejects_ambiguous_child_witness() -> None:
    original = (
        '"relevant policies" means first policy; second policy and policy; '
        '"other" means another value;'
    )

    rewritten, applied = _rewrite_flat_definition_child_inner_text(
        original,
        term="relevant policies",
        child_label="b",
        pattern="policy",
        replacement_text="plan",
        child_after_anchor=False,
        child_at_end=False,
        occurrence=0,
        allow_punctuation_spacing=False,
        allow_word_punctuation_elision=False,
    )

    assert applied is False
    assert rewritten == original


def _uk_table_effect() -> UKEffectRecord:
    return UKEffectRecord(
        effect_id="key-uk-table-inline",
        effect_type="words inserted",
        applied=True,
        requires_applied=False,
        modified="2022-07-15",
        affected_uri="",
        affected_class="WelshParliamentAct",
        affected_year="2021",
        affected_number="1",
        affected_provisions="s. 159(5) Table 2",
        affecting_uri="",
        affecting_class="WelshStatutoryInstrument",
        affecting_year="2022",
        affecting_number="797",
        affecting_provisions="reg. 7(c)(ii)",
        affecting_title="Corporate Joint Committees Regulations",
        in_force_dates=[{"date": "2022-07-15", "prospective": "false"}],
    )


def _table_cell_statute(*, duplicate_table: bool = False) -> IRStatute:
    table = IRNode(
        kind=IRNodeKind.TABLE,
        label=None,
        text="",
        children=(
            IRNode(
                kind=IRNodeKind.ROW,
                label=None,
                text="",
                children=(
                    IRNode(
                        kind=IRNodeKind.CELL,
                        label=None,
                        text="The Welsh Ministers",
                        attrs={"rowspan": "2"},
                    ),
                    IRNode(
                        kind=IRNodeKind.CELL,
                        label=None,
                        text="Functions under Chapter 1 of Part 6.",
                    ),
                ),
            ),
            IRNode(
                kind=IRNodeKind.ROW,
                label=None,
                text="",
                children=(
                    IRNode(
                        kind=IRNodeKind.CELL,
                        label=None,
                        text=(
                            "Functions under Chapter 1 of Part 6 "
                            "(performance of principal councils)."
                        ),
                    ),
                ),
            ),
        ),
    )
    tables = (table, table) if duplicate_table else (table,)
    return IRStatute(
        statute_id="asc/2021/1",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="159",
                    text="",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="5",
                            text="The following table has effect.",
                            children=tables,
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )


def test_executor_records_replay_target_not_found() -> None:
    adjudications: list[CompileAdjudication] = []
    executor = UKReplayExecutor(_base_statute(), adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_replace_target_missing",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "9"),)),
            payload=IRNode(kind=IRNodeKind.SUBSECTION, label="a", text="Missing replacement"),
            source=_source(),
        )
    )

    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_replace_payload_target_leaf_mismatch_gap"
    assert adjudications[0].detail["target"] == "section:9"
    assert adjudications[0].detail["blocking"] is True
    assert adjudications[0].detail["strict_disposition"] == "block"
    assert adjudications[0].detail["quirks_disposition"] == "record"
    assert adjudications[0].source_statute == "ukpga/2026/1"


def test_executor_records_body_root_fallback_insert_recovery() -> None:
    adjudications: list[CompileAdjudication] = []
    executor = UKReplayExecutor(_base_statute(), adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_body_root_fallback_insert",
            sequence=1,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("chapter", "1"), ("section", "2"))),
            payload=IRNode(kind=IRNodeKind.SECTION, label="2", text="Inserted section."),
            source=_source(),
        )
    )

    assert [child.label for child in executor.statute.body.children] == ["1", "2"]
    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_body_root_fallback_insert_resolved"
    assert classify_uk_replay_adjudication_bucket(adjudications[0].kind) == (
        "nonblocking_observation"
    )
    assert adjudications[0].detail["family"] == "target_resolution_recovery"
    assert adjudications[0].detail["blocking"] is False
    assert adjudications[0].detail["strict_disposition"] == "block"
    assert adjudications[0].detail["quirks_disposition"] == "apply"
    assert adjudications[0].detail["target"] == "chapter:1/section:2"
    assert adjudications[0].detail["payload_kind"] == "section"
    assert adjudications[0].detail["derived_target_eid"]


def test_executor_blocks_schedule_descendant_body_root_fallback() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = _base_statute()
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_schedule_descendant_body_root_fallback_blocked",
            sequence=1,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("schedule", "5A"), ("part", "1"))),
            payload=IRNode(kind=IRNodeKind.PART, label="Part 1", text="Inserted schedule part."),
            source=_source(),
        )
    )

    assert [child.label for child in executor.statute.body.children] == ["1"]
    assert executor.statute.supplements == ()
    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_missing_schedule_branch_gap"
    assert classify_uk_replay_adjudication_bucket(adjudications[0].kind) == "source_shape"
    assert adjudications[0].detail["target"] == "@supplements schedule:5A/part:1"
    assert adjudications[0].detail["payload_kind"] == "part"
    assert adjudications[0].detail["payload_label"] == "Part 1"
    assert adjudications[0].detail["blocking"] is True
    assert adjudications[0].detail["strict_disposition"] == "block"


def test_schedule_single_letter_item_before_alpha_suffix_is_order_shape_gap() -> None:
    op = LegalOperation(
        op_id="uk_test_schedule_item_alpha_suffix_order_gap",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(
            path=(
                ("schedule", "3A"),
                ("paragraph", "1"),
                ("subparagraph", "1"),
                ("item", "v"),
            )
        ),
        payload=IRNode(kind=IRNodeKind.ITEM, label="v", text="Inserted item."),
        source=_source(),
    )

    assert uk_item_order_shape_gap(
        op,
        "schedule:SCHEDULE 3A:schedule/part:PART 1/crossheading:?/paragraph:1/"
        "subparagraph:1: item out of order: v > ja",
    )


def test_item_order_shape_gap_accepts_typed_invariant_record() -> None:
    op = LegalOperation(
        op_id="uk_test_schedule_item_typed_order_gap",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(
            path=(
                ("schedule", "3A"),
                ("paragraph", "1"),
                ("subparagraph", "1"),
                ("item", "v"),
            )
        ),
        payload=IRNode(kind=IRNodeKind.ITEM, label="v", text="Inserted item."),
        source=_source(),
    )
    violation = TreeInvariantViolation(
        kind="sort_order",
        path=(("schedule", "SCHEDULE 3A"), ("paragraph", "1"), ("subparagraph", "1")),
        child_kind="item",
        previous_label="v",
        next_label="ja",
    )

    assert uk_item_order_shape_gap(op, violation)


def test_executor_classifies_absent_child_repeal_under_present_parent() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="ukpga/2000/11",
        title="Absent Child Repeal Test Act",
        body=IRNode(kind=IRNodeKind.BODY, label=None, text="", children=()),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="3A",
                children=(
                    IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label="4",
                        children=(
                            IRNode(
                                kind=IRNodeKind.SUBPARAGRAPH,
                                label="2",
                                text="The Secretary of State is also a supervisory authority.",
                                children=(IRNode(kind=IRNodeKind.ITEM, label="da", text="Existing item."),),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_absent_child_repeal_target_gap",
            sequence=1,
            action=StructuralAction.REPEAL,
            target=LegalAddress(
                path=(
                    ("schedule", "3A"),
                    ("paragraph", "4"),
                    ("subparagraph", "2"),
                    ("item", "f"),
                )
            ),
            source=_source(),
        )
    )

    parent = executor.statute.supplements[0].children[0].children[0]
    assert [(child.kind, child.label) for child in parent.children] == [(IRNodeKind.ITEM, "da")]
    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_absent_child_repeal_target_gap"
    assert classify_uk_replay_adjudication_bucket(adjudications[0].kind) == "source_shape"
    assert adjudications[0].detail["target"] == "@supplements schedule:3A/paragraph:4/subparagraph:2/item:f"
    assert adjudications[0].detail["blocking"] is True
    assert adjudications[0].detail["strict_disposition"] == "block"


def test_executor_resolves_source_parent_range_schedule_paragraph_target_to_unique_item() -> None:
    statute = IRStatute(
        statute_id="asp/2000/4",
        title="Test Act",
        body=IRNode(kind=IRNodeKind.BODY, children=()),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="1",
                attrs={"eId": "schedule-1"},
                children=(
                    IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label="1",
                        attrs={"eId": "schedule-1-paragraph-1"},
                        children=(
                            IRNode(
                                kind=IRNodeKind.ITEM,
                                label="d",
                                text="old d",
                                attrs={"eId": "schedule-1-paragraph-1-d"},
                            ),
                            IRNode(kind=IRNodeKind.ITEM, label="e", text="old e"),
                            IRNode(kind=IRNodeKind.ITEM, label="f", text="old f"),
                            IRNode(kind=IRNodeKind.ITEM, label="g", text="old g"),
                        ),
                    ),
                ),
            ),
        ),
    )
    replacement = IRNode(
        kind=IRNodeKind.ITEM,
        label="d",
        text="new d",
        children=(
            IRNode(kind=IRNodeKind.ITEM, label="i", text="new i"),
            IRNode(kind=IRNodeKind.ITEM, label="ii", text="new ii"),
            IRNode(kind=IRNodeKind.ITEM, label="iii", text="new iii"),
        ),
    )
    adjudications: list[CompileAdjudication] = []
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)
    witness_rule = "uk_effect_source_parent_substitution_range_payload_lowered"

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_source_parent_range_replace",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("schedule", "1"), ("paragraph", "d"))),
            payload=replacement,
            source=_source(),
            witness_rule_id=witness_rule,
        )
    )
    for idx, label in enumerate(("e", "f", "g")):
        executor.apply_op(
            LegalOperation(
                op_id=f"uk_test_source_parent_range_repeal_{idx}",
                sequence=2 + idx,
                action=StructuralAction.REPEAL,
                target=LegalAddress(path=(("schedule", "1"), ("paragraph", label))),
                source=_source(),
                witness_rule_id=witness_rule,
            )
        )

    paragraph = executor.statute.supplements[0].children[0]
    assert [child.label for child in paragraph.children] == ["d"]
    assert paragraph.children[0].text == "new d"
    assert [child.label for child in paragraph.children[0].children] == ["i", "ii", "iii"]
    recovery_rows = [
        row
        for row in adjudications
        if row.kind == "uk_replay_schedule_item_target_from_parent_substitution_resolved"
    ]
    assert len(recovery_rows) == 4
    assert {row.detail["action"] for row in recovery_rows} == {"replace", "repeal"}
    assert all(row.detail["strict_disposition"] == "block" for row in recovery_rows)
    assert all(row.detail["quirks_disposition"] == "apply" for row in recovery_rows)
    assert {row.detail["target_resolution"]["selected_target"] for row in recovery_rows} == {
        "@supplements schedule:1/paragraph:1/item:d",
        "@supplements schedule:1/paragraph:1/item:e",
        "@supplements schedule:1/paragraph:1/item:f",
        "@supplements schedule:1/paragraph:1/item:g",
    }
    assert all(
        row.detail["target_resolution"]["target_resolution_status"] == "recovered"
        for row in recovery_rows
    )
    assert all(
        row.detail["target_resolution"]["scope_confidence"] == "fallback"
        for row in recovery_rows
    )


def test_source_parent_recovery_fallback_keeps_ordinal_identity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The last-resort recovery projection must not fall back to display text."""
    import lawvm.uk_legislation.replay_target_lookup as lookup_module

    statute = IRStatute(
        statute_id="asp/2000/4",
        title="Test Act",
        body=IRNode(kind=IRNodeKind.BODY, children=()),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="1",
                children=(
                    IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label="1",
                        children=(IRNode(kind=IRNodeKind.ITEM, label="d", text="old d"),),
                    ),
                ),
            ),
        ),
    )
    adjudications: list[CompileAdjudication] = []
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)
    target = LegalAddress(
        path=(("schedule", "1"), ("paragraph", "d")),
        ordinals=((0, 1),),
        root="supplements",
    )
    op = LegalOperation(
        op_id="uk_test_source_parent_range_identity_fallback",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=target,
        payload=IRNode(kind=IRNodeKind.ITEM, label="d", text="new d"),
        source=_source(),
        witness_rule_id="uk_effect_source_parent_substitution_range_payload_lowered",
    )
    monkeypatch.setattr(lookup_module, "_target_resolution_address_for_node", lambda *_args, **_kwargs: "")

    result = executor._find_unique_schedule_item_for_source_parent_substitution_range_target(
        target,
        op,
    )

    assert result.node is not None and result.node.label == "d"
    assert adjudications[0].detail["recovery_target"] == (
        "@supplements schedule:1/paragraph:d[ordinals:0=1]"
    )


def test_executor_classifies_direct_section_paragraph_missing_carrier_as_source_shape() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2001/2",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="48",
                    attrs={"eId": "section-48"},
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="1",
                            text="authority text authority text",
                            attrs={"eId": "section-48-1"},
                        ),
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="2",
                            text="authority text authority text",
                            attrs={"eId": "section-48-2"},
                        ),
                    ),
                ),
            ),
        ),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_direct_section_paragraph_missing_carrier",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "48"), ("paragraph", "a"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="authority", occurrence=2),
                replacement="authority (i) ",
            ),
            source=_source(),
        )
    )

    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_direct_section_paragraph_carrier_gap"
    assert classify_uk_replay_adjudication_bucket(adjudications[0].kind) == "source_shape"
    assert adjudications[0].detail["blocking"] is True
    assert adjudications[0].detail["strict_disposition"] == "block"


def test_uk_table_entry_inline_text_insertion_lowers_to_owned_table_cell_selector() -> None:
    lowering_records: list[dict[str, object]] = []
    extracted = ET.fromstring(
        "<P4>ii in the second column, in the second entry relating to the Welsh "
        "Ministers, after \u201c(performance of principal councils)\u201d insert "
        "\u201c, Chapter 1A of Part 6 (performance of corporate joint committees).\u201d</P4>"
    )

    ops = compile_effect_to_ir_ops(
        _uk_table_effect(),
        extracted,
        lowering_rejections_out=lowering_records,
    )

    assert len(ops) == 1
    op = ops[0]
    assert op.action is StructuralAction.TEXT_PATCH
    assert op.target == LegalAddress(path=(("section", "159"), ("subsection", "5")))
    assert op.text_patch is not None
    assert op.text_patch.selector.match_text == "(performance of principal councils)"
    assert op.text_patch.replacement == (
        "(performance of principal councils), Chapter 1A of Part 6 "
        "(performance of corporate joint committees)."
    )
    assert any(
        str(tag).startswith("table_cell_selector:")
        and '"column_index": 2' in str(tag)
        and '"entry_index": 2' in str(tag)
        for tag in op.provenance_tags
    )
    assert any(
        row.get("rule_id") == "uk_effect_table_entry_inline_text_insertion"
        and row.get("blocking") is False
        and row.get("strict_disposition") == "record"
        for row in lowering_records
    )


def test_uk_preposed_passive_word_substitution_lowers_to_text_replace() -> None:
    lowering_records: list[dict[str, object]] = []
    effect = UKEffectRecord(
        effect_id="key-b514f36ba66275b696cc718d2ec64ac2",
        effect_type="words substituted",
        applied=True,
        requires_applied=True,
        modified="2024-12-19",
        affected_uri="/id/ukpga/1990/16/section/9/5",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="1990",
        affected_number="16",
        affected_provisions="s. 9(5)",
        affecting_uri="/id/uksi/2004/3279",
        affecting_class="UnitedKingdomStatutoryInstrument",
        affecting_year="2004",
        affecting_number="3279",
        affecting_provisions="reg. 11(b)",
        affecting_title="General Food Regulations 2004",
    )
    extracted = ET.fromstring(
        "<P3>b in subsection (5) there shall be substituted for the words "
        "\u201cor 8 above\u201d the words \u201c or regulation 4(a) of the General Food "
        "Regulations 2004 \u201d .</P3>"
    )

    ops = compile_effect_to_ir_ops(
        effect,
        extracted,
        lowering_rejections_out=lowering_records,
    )

    assert len(ops) == 1
    op = ops[0]
    assert op.action is StructuralAction.TEXT_PATCH
    assert op.target == LegalAddress(path=(("section", "9"), ("subsection", "5")))
    assert op.text_patch is not None
    assert op.text_patch.selector.match_text == "or 8 above"
    assert op.text_patch.replacement == "or regulation 4(a) of the General Food Regulations 2004"
    assert lowering_records == []


def test_uk_preposed_beginning_word_insert_lowers_to_text_replace() -> None:
    lowering_records: list[dict[str, object]] = []
    effect = UKEffectRecord(
        effect_id="key-1a109cef2fe1892b82c9fa2922aec374",
        effect_type="words inserted",
        applied=True,
        requires_applied=True,
        modified="2024-12-19",
        affected_uri="/id/ukpga/1990/16/section/40/4/a",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="1990",
        affected_number="16",
        affected_provisions="s. 40(4)(a)",
        affecting_uri="/id/uksi/2004/2990",
        affecting_class="UnitedKingdomStatutoryInstrument",
        affecting_year="2004",
        affecting_number="2990",
        affecting_provisions="reg. 4(a)",
        affecting_title="General Food Regulations 2004",
    )
    extracted = ET.fromstring(
        "<P3>a in subsection (4)(a) there shall be inserted at the beginning "
        "the words \u201csubject to subsection (4B) below,\u201d;</P3>"
    )

    ops = compile_effect_to_ir_ops(
        effect,
        extracted,
        lowering_rejections_out=lowering_records,
    )

    assert len(ops) == 1
    op = ops[0]
    assert op.action is StructuralAction.TEXT_PATCH
    assert op.target == LegalAddress(path=(("section", "40"), ("subsection", "4"), ("paragraph", "a")))
    assert op.text_patch is not None
    assert op.text_patch.selector.match_text == "TEXT_BEGINNING"
    assert op.text_patch.replacement == "subject to subsection (4B) below,"
    assert lowering_records == []


def test_uk_passive_quoted_word_omission_lowers_to_text_repeal() -> None:
    lowering_records: list[dict[str, object]] = []
    effect = UKEffectRecord(
        effect_id="key-8bfffcac10012e3aab654502eb0da22b",
        effect_type="word omitted",
        applied=True,
        requires_applied=True,
        modified="2024-12-19",
        affected_uri="/id/ukpga/1990/16/section/9/1",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="1990",
        affected_number="16",
        affected_provisions="s. 9(1)",
        affecting_uri="/id/uksi/2004/3279",
        affecting_class="UnitedKingdomStatutoryInstrument",
        affecting_year="2004",
        affecting_number="3279",
        affecting_provisions="reg. 11(a)(i)",
        affecting_title="General Food Regulations 2004",
    )
    extracted = ET.fromstring(
        "<P4>i after paragraph (a) the word \u201cor\u201d shall be omitted; and</P4>"
    )

    ops = compile_effect_to_ir_ops(
        effect,
        extracted,
        lowering_rejections_out=lowering_records,
    )

    assert len(ops) == 1
    op = ops[0]
    assert op.action is StructuralAction.TEXT_PATCH
    assert op.target == LegalAddress(path=(("section", "9"), ("subsection", "1")))
    assert op.text_patch is not None
    assert op.text_patch.selector.match_text == "or"
    assert op.text_patch.replacement is None
    assert lowering_records == []


def test_uk_post_child_quoted_word_repeal_lowers_to_text_repeal() -> None:
    lowering_records: list[dict[str, object]] = []
    effect = UKEffectRecord(
        effect_id="key-1f06821a3fdd3a2ff80e11ba6a4879d1",
        effect_type="word repealed",
        applied=True,
        requires_applied=True,
        modified="2015-02-27",
        affected_uri="/id/ukpga/1997/9/section/9/3",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="1997",
        affected_number="9",
        affected_provisions="s. 9(3)",
        affecting_uri="/id/asp/2014/19",
        affecting_class="ScottishAct",
        affecting_year="2014",
        affecting_number="19",
        affecting_provisions="sch. 3 para. 9(a)(i)",
        affecting_title="Historic Environment Scotland Act 2014",
    )
    extracted = ET.fromstring(
        "<P4>i the \u201cand\u201d after paragraph (b) is repealed,</P4>"
    )

    ops = compile_effect_to_ir_ops(
        effect,
        extracted,
        lowering_rejections_out=lowering_records,
    )

    assert len(ops) == 1
    op = ops[0]
    assert op.action is StructuralAction.TEXT_PATCH
    assert op.target == LegalAddress(path=(("section", "9"), ("subsection", "3")))
    assert op.text_patch is not None
    assert op.text_patch.selector.match_text == "and"
    assert op.text_patch.replacement is None
    assert lowering_records == []


def test_uk_after_reference_section_insert_lowers_to_text_replace() -> None:
    lowering_records: list[dict[str, object]] = []
    effect = UKEffectRecord(
        effect_id="key-96f18df1604c145b2295674f533b3b38",
        effect_type="words inserted",
        applied=True,
        requires_applied=True,
        modified="2011-06-30",
        affected_uri="/id/ukpga/1997/9/section/79/1",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="1997",
        affected_number="9",
        affected_provisions="s. 79(1)",
        affecting_uri="/id/asp/2011/3",
        affecting_class="ScottishAct",
        affecting_year="2011",
        affecting_number="3",
        affecting_provisions="s. 29(1)",
        affecting_title="Historic Environment (Amendment) (Scotland) Act 2011",
    )
    extracted = ET.fromstring(
        "<P2>1 In section 79(1) of the 1997 Act, after the reference to "
        "section 273 (offences by corporations) insert\u2014 \u201c section 275A "
        "(further provision as regards regulations: inquiries, etc.), \u201d .</P2>"
    )

    ops = compile_effect_to_ir_ops(
        effect,
        extracted,
        lowering_rejections_out=lowering_records,
    )

    assert len(ops) == 1
    op = ops[0]
    assert op.action is StructuralAction.TEXT_PATCH
    assert op.target == LegalAddress(path=(("section", "79"), ("subsection", "1")))
    assert op.text_patch is not None
    assert op.text_patch.selector.match_text == "section 273 (offences by corporations),"
    assert op.text_patch.replacement == (
        "section 273 (offences by corporations), section 275A "
        "(further provision as regards regulations: inquiries, etc.),"
    )
    assert [
        row["rule_id"]
        for row in lowering_records
        if row["rule_id"] == "uk_effect_after_reference_section_insert_text_patch"
    ] == ["uk_effect_after_reference_section_insert_text_patch"]


def test_uk_from_beginning_passive_substitution_lowers_to_text_replace() -> None:
    lowering_records: list[dict[str, object]] = []
    effect = UKEffectRecord(
        effect_id="key-b6e69d8fa4c579f7b4ace4cb45cbdeb0",
        effect_type="words substituted",
        applied=True,
        requires_applied=True,
        modified="2025-08-01",
        affected_uri="/id/ukpga/1991/22/section/10/1",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="1991",
        affected_number="22",
        affected_provisions="s. 10(1)",
        affecting_uri="/id/uksi/2003/1398",
        affecting_class="UnitedKingdomStatutoryInstrument",
        affecting_year="2003",
        affecting_number="1398",
        affecting_provisions="Sch. para. 18(2)(a)",
        affecting_title="Enterprise Act 2002 (Part 8 Domestic Infringements) Order 2003",
    )
    extracted = ET.fromstring(
        "<P3>a in subsection (1) for the words from the beginning of the subsection "
        "to \u201ca person\u201d are substituted the words \u201cFor the purposes of the "
        "Enterprise Act 2002, a person\u201d; and</P3>"
    )

    ops = compile_effect_to_ir_ops(
        effect,
        extracted,
        lowering_rejections_out=lowering_records,
    )

    assert len(ops) == 1
    op = ops[0]
    assert op.action is StructuralAction.TEXT_PATCH
    assert op.target == LegalAddress(path=(("section", "10"), ("subsection", "1")))
    assert op.text_patch is not None
    assert op.text_patch.selector.match_text == "TEXT_FROM__TO_a person"
    assert op.text_patch.replacement == "For the purposes of the Enterprise Act 2002, a person"
    assert lowering_records == []


def test_uk_from_beginning_active_comma_substitution_lowers_to_text_replace() -> None:
    lowering_records: list[dict[str, object]] = []
    effect = UKEffectRecord(
        effect_id="key-544f70aa6a2a641b1cb131902613964e",
        effect_type="words substituted",
        applied=True,
        requires_applied=True,
        modified="2011-12-01",
        affected_uri="/id/ukpga/1997/9/section/34/2",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="1997",
        affected_number="9",
        affected_provisions="s. 34(2)",
        affecting_uri="/id/asp/2011/3",
        affecting_class="ScottishAct",
        affecting_year="2011",
        affecting_number="3",
        affecting_provisions="s. 22(2)(b)",
        affecting_title="Historic Environment (Amendment) (Scotland) Act 2011",
    )
    extracted = ET.fromstring(
        "<P3>b in subsection (2), for the words from the beginning to "
        "\u201ctaken\u201d, substitute \u201c Those steps are \u201d ,</P3>"
    )

    ops = compile_effect_to_ir_ops(
        effect,
        extracted,
        lowering_rejections_out=lowering_records,
    )

    assert len(ops) == 1
    op = ops[0]
    assert op.action is StructuralAction.TEXT_PATCH
    assert op.target == LegalAddress(path=(("section", "34"), ("subsection", "2")))
    assert op.text_patch is not None
    assert op.text_patch.selector.match_text == "TEXT_FROM__TO_taken"
    assert op.text_patch.replacement == "Those steps are"
    assert lowering_records == []


def test_uk_passive_range_to_end_repeal_lowers_to_text_repeal() -> None:
    lowering_records: list[dict[str, object]] = []
    effect = UKEffectRecord(
        effect_id="key-917ac841868ff6a93a8f6605650de783",
        effect_type="words repealed",
        applied=True,
        requires_applied=True,
        modified="2025-08-01",
        affected_uri="/id/ukpga/1991/22/section/114/1",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="1991",
        affected_number="22",
        affected_provisions="s. 114(1)",
        affecting_uri="/id/asp/2005/12",
        affecting_class="ScottishAct",
        affecting_year="2005",
        affecting_number="12",
        affecting_provisions="s. 19(4)(a)",
        affecting_title="Transport (Scotland) Act 2005",
    )
    extracted = ET.fromstring(
        "<P3>a in subsection (1) the words from \u201cto\u201d, where thirdly occurring, "
        "to the end are repealed; and</P3>"
    )

    ops = compile_effect_to_ir_ops(
        effect,
        extracted,
        lowering_rejections_out=lowering_records,
    )

    assert len(ops) == 1
    op = ops[0]
    assert op.action is StructuralAction.TEXT_PATCH
    assert op.target == LegalAddress(path=(("section", "114"), ("subsection", "1")))
    assert op.text_patch is not None
    assert op.text_patch.selector.match_text == "TEXT_FROM_to_TO_END"
    assert op.text_patch.selector.occurrence == 3
    assert op.text_patch.replacement is None
    assert lowering_records == []


def test_uk_after_parenthesized_anchor_insert_lowers_to_text_replace() -> None:
    lowering_records: list[dict[str, object]] = []
    effect = UKEffectRecord(
        effect_id="key-f1113ffbe8d438095b776f0d04b0fa77",
        effect_type="words inserted",
        applied=True,
        requires_applied=True,
        modified="2026-03-13",
        affected_uri="/id/ukpga/1991/22/section/48/5",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="1991",
        affected_number="22",
        affected_provisions="s. 48(5)",
        affecting_uri="/id/ukpga/2025/34",
        affecting_class="UnitedKingdomPublicGeneralAct",
        affecting_year="2025",
        affecting_number="34",
        affecting_provisions="s. 49(5)(b)",
        affecting_title="Planning and Infrastructure Act 2025",
    )
    extracted = ET.fromstring("<P3>b after (3) insert \u201cor (3ZA)\u201d .</P3>")

    ops = compile_effect_to_ir_ops(
        effect,
        extracted,
        lowering_rejections_out=lowering_records,
    )

    assert len(ops) == 1
    op = ops[0]
    assert op.action is StructuralAction.TEXT_PATCH
    assert op.target == LegalAddress(path=(("section", "48"), ("subsection", "5")))
    assert op.text_patch is not None
    assert op.text_patch.selector.match_text == "(3)"
    assert op.text_patch.replacement == "(3) or (3ZA)"
    assert lowering_records == []


def test_uk_bare_range_unquoted_substitution_lowers_to_text_replace() -> None:
    lowering_records: list[dict[str, object]] = []
    effect = UKEffectRecord(
        effect_id="key-30388dad5dbe57f6b427629a3a50cf41",
        effect_type="words substituted",
        applied=True,
        requires_applied=True,
        modified="2026-03-13",
        affected_uri="/id/ukpga/1991/22/section/48/5",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="1991",
        affected_number="22",
        affected_provisions="s. 48(5)",
        affecting_uri="/id/ukpga/2025/34",
        affecting_class="UnitedKingdomPublicGeneralAct",
        affecting_year="2025",
        affecting_number="34",
        affecting_provisions="s. 49(5)(a)",
        affecting_title="Planning and Infrastructure Act 2025",
    )
    extracted = ET.fromstring(
        "<P3>a from \u201care to\u201d to \u201clicence\u201d substitute "
        "(including public charge points) are to the person entitled, by virtue of\u2014 "
        "a a statutory right, b a street works licence, or c where the apparatus "
        "is a public charge point installed in England in pursuance of a street "
        "works permit, the permit, ;</P3>"
    )

    ops = compile_effect_to_ir_ops(
        effect,
        extracted,
        lowering_rejections_out=lowering_records,
    )

    assert len(ops) == 1
    op = ops[0]
    assert op.action is StructuralAction.TEXT_PATCH
    assert op.target == LegalAddress(path=(("section", "48"), ("subsection", "5")))
    assert op.text_patch is not None
    assert op.text_patch.selector.match_text == "TEXT_FROM_are to_TO_licence"
    assert op.text_patch.replacement == (
        "(including public charge points) are to the person entitled, by virtue of\u2014 "
        "a a statutory right, b a street works licence, or c where the apparatus "
        "is a public charge point installed in England in pursuance of a street "
        "works permit, the permit, ;"
    )
    assert lowering_records == []


def test_uk_insert_text_at_end_lowers_to_append_patch() -> None:
    lowering_records: list[dict[str, object]] = []
    effect = UKEffectRecord(
        effect_id="key-b4df2158228bbb9e4b7b6dae7b5bddeb",
        effect_type="word inserted",
        applied=True,
        requires_applied=True,
        modified="2025-08-01",
        affected_uri="/id/ukpga/1992/8/section/103/4/a/ii",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="1992",
        affected_number="8",
        affected_provisions="s. 103(4)(a)(ii)",
        affecting_uri="/id/uksi/2011/1484",
        affecting_class="UnitedKingdomStatutoryInstrument",
        affecting_year="2011",
        affecting_number="1484",
        affecting_provisions="Sch. 7 para. 15(a)(i)",
        affecting_title="Pensions Act 2008 (Abolition of Contracting-out for Defined Contribution Pension Schemes) (Consequential Amendments) Regulations 2011",
    )
    extracted = ET.fromstring("<P4>i insert \u201c or \u201d at the end of sub-paragraph (ii);</P4>")

    ops = compile_effect_to_ir_ops(
        effect,
        extracted,
        lowering_rejections_out=lowering_records,
    )

    assert len(ops) == 1
    op = ops[0]
    assert op.action is StructuralAction.TEXT_PATCH
    assert op.target == LegalAddress(
        path=(("section", "103"), ("subsection", "4"), ("paragraph", "a"), ("subparagraph", "ii"))
    )
    assert op.text_patch is not None
    assert op.text_patch.kind is TextPatchKindEnum.APPEND
    assert op.text_patch.selector.match_text == "TEXT_END"
    assert op.text_patch.replacement == "or"
    assert lowering_records == []


def test_uk_nested_quote_definition_after_anchor_insert_lowers_to_text_replace() -> None:
    lowering_records: list[dict[str, object]] = []
    effect = UKEffectRecord(
        effect_id="key-f38bfb45f70c9f787e2a554d2e4bffa2",
        effect_type="words inserted",
        applied=True,
        requires_applied=True,
        modified="2025-08-01",
        affected_uri="/id/ukpga/1992/8/section/115B/9",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="1992",
        affected_number="8",
        affected_provisions="s. 115B(9)",
        affecting_uri="/id/uksi/2014/1283",
        affecting_class="UnitedKingdomStatutoryInstrument",
        affecting_year="2014",
        affecting_number="1283",
        affecting_provisions="Sch. para. 4(c)(ii)",
        affecting_title=(
            "Social Security (Contributions) (Amendment No. 4) Regulations 2014"
        ),
    )
    extracted = ET.fromstring(
        "<P4>ii in the definition of \u201ccontributions\u201d after "
        "\u201cin respect of contributions\u201d insert \u201c(and accordingly, in the "
        "definition of \u201cthe Class 1 element\u201d given by this subsection, "
        "\u201cClass 1 contributions\u201d includes any interest or penalty in respect "
        "of Class 1 contributions)\u201d.</P4>"
    )

    ops = compile_effect_to_ir_ops(
        effect,
        extracted,
        lowering_rejections_out=lowering_records,
    )

    assert len(ops) == 1
    op = ops[0]
    assert op.action is StructuralAction.TEXT_PATCH
    assert op.target == LegalAddress(path=(("section", "115b"), ("subsection", "9")))
    assert op.text_patch is not None
    assert op.text_patch.selector.match_text == (
        "TEXT_IN_DEFINITION_contributions\x1fAFTER\x1fin respect of contributions"
    )
    assert op.text_patch.replacement == (
        "in respect of contributions (and accordingly, in the definition of "
        "\u201cthe Class 1 element\u201d given by this subsection, "
        "\u201cClass 1 contributions\u201d includes any interest or penalty in respect "
        "of Class 1 contributions)"
    )
    assert len(lowering_records) == 1
    observation = lowering_records[0]
    assert observation["rule_id"] == "uk_effect_in_definition_after_anchor_insert_text_patch"
    assert observation["reason_code"] == "explicit_definition_scoped_after_anchor_insert_text_patch"
    assert observation["blocking"] is False
    assert observation["strict_disposition"] == "record"


def test_uk_compound_subsection_child_insert_lowers_to_child_selector() -> None:
    lowering_records: list[dict[str, object]] = []
    effect = UKEffectRecord(
        effect_id="key-bf6536b7a0a6398f32dc77868e8b6bc4",
        effect_type="word inserted",
        applied=True,
        requires_applied=True,
        modified="2025-08-01",
        affected_uri="/id/ukpga/1992/8/section/103/4/a",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="1992",
        affected_number="8",
        affected_provisions="s. 103(4)(a)",
        affecting_uri="/id/uksi/2019/479",
        affecting_class="UnitedKingdomStatutoryInstrument",
        affecting_year="2019",
        affecting_number="479",
        affecting_provisions="reg. 67(a)",
        affecting_title="Social Security (Miscellaneous Amendments) Regulations 2019",
    )
    extracted = ET.fromstring("<P3>a after subsection (4)(a)(i), insert \u201c or \u201d ;</P3>")

    ops = compile_effect_to_ir_ops(
        effect,
        extracted,
        lowering_rejections_out=lowering_records,
    )

    assert len(ops) == 1
    op = ops[0]
    assert op.action is StructuralAction.TEXT_PATCH
    assert op.target == LegalAddress(
        path=(("section", "103"), ("subsection", "4"), ("paragraph", "a"))
    )
    assert op.text_patch is not None
    assert op.text_patch.selector.match_text == "TEXT_AFTER_CHILD_subparagraph_i"
    assert op.text_patch.replacement == "or"
    assert lowering_records == []


def test_uk_grouped_after_insert_child_row_lowers_from_source_parent_payload() -> None:
    lowering_records: list[dict[str, object]] = []
    effect = UKEffectRecord(
        effect_id="key-ab53f11b55f85b914b9cfbee30e92de3",
        effect_type="words inserted",
        applied=True,
        requires_applied=True,
        modified="2025-08-01",
        affected_uri="/id/ukpga/1992/8/section/138/1",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="1992",
        affected_number="8",
        affected_provisions="s. 138(1)",
        affecting_uri="/id/ukpga/2005/6",
        affecting_class="UnitedKingdomPublicGeneralAct",
        affecting_year="2005",
        affecting_number="6",
        affecting_provisions="Sch. 1 para. 51(a)",
        affecting_title="Child Benefit Act 2005",
    )
    source_root = ET.fromstring(
        """
        <Legislation>
          <P1 id="schedule-1-paragraph-51">
            <Pnumber>51</Pnumber>
            <P1para>
              <Text>In section 138(1), after\u2014</Text>
              <P3 id="schedule-1-paragraph-51-a">
                <Pnumber>a</Pnumber>
                <P3para><Text>\u201ca child\u201d, and</Text></P3para>
              </P3>
              <P3 id="schedule-1-paragraph-51-b">
                <Pnumber>b</Pnumber>
                <P3para><Text>\u201cof the child\u201d, in both places,</Text></P3para>
              </P3>
              <Text>insert \u201cor qualifying young person\u201d.</Text>
            </P1para>
          </P1>
        </Legislation>
        """
    )
    extracted = next(
        el for el in source_root.iter() if el.get("id") == "schedule-1-paragraph-51-a"
    )

    ops = compile_effect_to_ir_ops(
        effect,
        extracted,
        lowering_rejections_out=lowering_records,
        source_root=source_root,
    )

    assert len(ops) == 1
    op = ops[0]
    assert op.action is StructuralAction.TEXT_PATCH
    assert op.target == LegalAddress(path=(("section", "138"), ("subsection", "1")))
    assert op.text_patch is not None
    assert op.text_patch.selector.match_text == "a child"
    assert op.text_patch.replacement == "a child or qualifying young person"
    assert [record["rule_id"] for record in lowering_records] == [
        "uk_effect_source_parent_grouped_after_anchor_insert_text_patch"
    ]
    assert lowering_records[0]["source_parent_id"] == "schedule-1-paragraph-51"


def test_uk_grouped_after_insert_all_occurrences_child_row_lowers_from_source_parent_payload() -> None:
    lowering_records: list[dict[str, object]] = []
    effect = UKEffectRecord(
        effect_id="key-f026c0b6abe1ba905b5fad1098dc70a1",
        effect_type="words inserted",
        applied=True,
        requires_applied=True,
        modified="2025-08-01",
        affected_uri="/id/ukpga/1992/8/section/138/1",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="1992",
        affected_number="8",
        affected_provisions="s. 138(1)",
        affecting_uri="/id/ukpga/2005/6",
        affecting_class="UnitedKingdomPublicGeneralAct",
        affecting_year="2005",
        affecting_number="6",
        affecting_provisions="Sch. 1 para. 51(b)",
        affecting_title="Child Benefit Act 2005",
    )
    source_root = ET.fromstring(
        """
        <Legislation>
          <P1 id="schedule-1-paragraph-51">
            <Pnumber>51</Pnumber>
            <P1para>
              <Text>In section 138(1), after\u2014</Text>
              <P3 id="schedule-1-paragraph-51-a">
                <Pnumber>a</Pnumber>
                <P3para><Text>\u201ca child\u201d, and</Text></P3para>
              </P3>
              <P3 id="schedule-1-paragraph-51-b">
                <Pnumber>b</Pnumber>
                <P3para><Text>\u201cof the child\u201d, in both places,</Text></P3para>
              </P3>
              <Text>insert \u201cor qualifying young person\u201d.</Text>
            </P1para>
          </P1>
        </Legislation>
        """
    )
    extracted = next(
        el for el in source_root.iter() if el.get("id") == "schedule-1-paragraph-51-b"
    )

    ops = compile_effect_to_ir_ops(
        effect,
        extracted,
        lowering_rejections_out=lowering_records,
        source_root=source_root,
    )

    assert len(ops) == 1
    op = ops[0]
    assert op.action is StructuralAction.TEXT_PATCH
    assert op.target == LegalAddress(path=(("section", "138"), ("subsection", "1")))
    assert op.text_patch is not None
    assert op.text_patch.selector.match_text == "of the child"
    assert op.text_patch.selector.occurrence == 0
    assert op.text_patch.replacement == "of the child or qualifying young person"
    assert [record["rule_id"] for record in lowering_records] == [
        "uk_effect_source_parent_grouped_after_anchor_all_occurrences_insert_text_patch",
        "uk_effect_source_parent_grouped_after_anchor_all_occurrences_insert_text_patch",
    ]
    source_context_record = next(
        record for record in lowering_records if record["family"] == "source_context_elaboration"
    )
    assert source_context_record["all_occurrences"] is True
    assert source_context_record["source_parent_id"] == "schedule-1-paragraph-51"


def test_uk_final_bare_quoted_word_repeal_lowers_to_final_text_repeal() -> None:
    lowering_records: list[dict[str, object]] = []
    effect = UKEffectRecord(
        effect_id="key-d3e56242f5a1e2af629389e9f2e56818",
        effect_type="word repealed",
        applied=True,
        requires_applied=True,
        modified="2025-08-01",
        affected_uri="/id/ukpga/1992/8/section/103/4/aa",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="1992",
        affected_number="8",
        affected_provisions="s. 103(4)(aa)",
        affecting_uri="/id/nisr/2012/413",
        affecting_class="NorthernIrelandStatutoryRule",
        affecting_year="2012",
        affecting_number="413",
        affecting_provisions="Sch. 4 para. 3(a)",
        affecting_title="Pensions Act 2008 (Abolition of Contracting-out for Defined Contribution Pension Schemes) (Consequential Amendments) Order (Northern Ireland) 2012",
    )
    extracted = ET.fromstring("<P3>a the \u201cand\u201d at the end of paragraph (aa) is repealed;</P3>")

    ops = compile_effect_to_ir_ops(
        effect,
        extracted,
        lowering_rejections_out=lowering_records,
    )

    assert len(ops) == 1
    op = ops[0]
    assert op.action is StructuralAction.TEXT_PATCH
    assert op.target == LegalAddress(path=(("section", "103"), ("subsection", "4"), ("paragraph", "aa")))
    assert op.text_patch is not None
    assert op.text_patch.selector.match_text == "and"
    assert op.text_patch.selector.occurrence == -1
    assert op.text_patch.replacement is None
    assert lowering_records == []


def test_uk_mixed_repeal_table_lowers_separately_named_structural_target() -> None:
    lowering_records: list[dict[str, object]] = []
    effect = UKEffectRecord(
        effect_id="key-292dcbda92d5cb86343fe00b5daed96c",
        effect_type="repealed",
        applied=True,
        requires_applied=True,
        modified="2025-08-01",
        affected_uri="/id/ukpga/1992/8/section/142/2",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="1992",
        affected_number="8",
        affected_provisions="s. 142(2)",
        affecting_uri="/id/ukpga/2002/19",
        affecting_class="UnitedKingdomPublicGeneralAct",
        affecting_year="2002",
        affecting_number="19",
        affecting_provisions="Sch. 2",
        affecting_title="Tax Credits Act 2002",
        affected_title="Social Security Administration (Northern Ireland) Act 1992",
    )
    source_root = ET.fromstring(
        """
        <Schedule>
          <Table>
            <TR>
              <TH>Short title and chapter</TH>
              <TH>Extent of repeal</TH>
            </TR>
            <TR>
              <TD>Social Security Administration (Northern Ireland) Act 1992 (c. 8)</TD>
              <TD>In section 142, in subsection (1), the words
              \u201cfrom contributions of any class,\u201d and the words
              \u201cin the case of contributions of that class\u201d and subsection (2).</TD>
            </TR>
          </Table>
        </Schedule>
        """
    )

    ops = compile_effect_to_ir_ops(
        effect,
        source_root,
        lowering_rejections_out=lowering_records,
        source_root=source_root,
    )

    assert len(ops) == 1
    op = ops[0]
    assert op.action is StructuralAction.REPEAL
    assert op.target == LegalAddress(path=(("section", "142"), ("subsection", "2")))
    assert [record["rule_id"] for record in lowering_records] == [
        "uk_effect_repeal_table_structural_repeal"
    ]
    assert (
        lowering_records[0]["reason_code"]
        == "mixed_structural_and_word_repeal_split_structural_target"
    )
    assert lowering_records[0]["split_from_mixed_extent_row"] is True


def test_uk_mixed_repeal_table_rejects_word_scoped_subsection_as_structural() -> None:
    lowering_records: list[dict[str, object]] = []
    effect = UKEffectRecord(
        effect_id="key-292dcbda92d5cb86343fe00b5daed96c-negative",
        effect_type="repealed",
        applied=True,
        requires_applied=True,
        modified="2025-08-01",
        affected_uri="/id/ukpga/1992/8/section/142/1",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="1992",
        affected_number="8",
        affected_provisions="s. 142(1)",
        affecting_uri="/id/ukpga/2002/19",
        affecting_class="UnitedKingdomPublicGeneralAct",
        affecting_year="2002",
        affecting_number="19",
        affecting_provisions="Sch. 2",
        affecting_title="Tax Credits Act 2002",
        affected_title="Social Security Administration (Northern Ireland) Act 1992",
    )
    source_root = ET.fromstring(
        """
        <Schedule>
          <Table>
            <TR>
              <TH>Short title and chapter</TH>
              <TH>Extent of repeal</TH>
            </TR>
            <TR>
              <TD>Social Security Administration (Northern Ireland) Act 1992 (c. 8)</TD>
              <TD>In section 142, in subsection (1), the words
              \u201cfrom contributions of any class,\u201d and the words
              \u201cin the case of contributions of that class\u201d and subsection (2).</TD>
            </TR>
          </Table>
        </Schedule>
        """
    )

    ops = compile_effect_to_ir_ops(
        effect,
        source_root,
        lowering_rejections_out=lowering_records,
        source_root=source_root,
    )

    assert ops == []
    assert [record["rule_id"] for record in lowering_records] == [
        "uk_effect_repeal_table_structural_repeal_unresolved"
    ]
    assert lowering_records[0]["reason_code"] == "mixed_structural_and_word_repeal_requires_split"
    assert lowering_records[0]["blocking"] is True


def test_executor_applies_table_entry_inline_text_insertion_to_rowspanned_cell_only() -> None:
    extracted = ET.fromstring(
        "<P4>ii in the second column, in the second entry relating to the Welsh "
        "Ministers, after \u201c(performance of principal councils)\u201d insert "
        "\u201c, Chapter 1A of Part 6 (performance of corporate joint committees).\u201d</P4>"
    )
    ops = compile_effect_to_ir_ops(_uk_table_effect(), extracted)
    adjudications: list[CompileAdjudication] = []

    replayed = replay_uk_ops(_table_cell_statute(), ops, adjudications_out=adjudications)

    subsection = replayed.body.children[0].children[0]
    table = subsection.children[0]
    first_entry = table.children[0].children[1]
    second_entry = table.children[1].children[0]
    assert "corporate joint committees" not in first_entry.text
    assert "corporate joint committees" in second_entry.text
    assert adjudications == []


def test_executor_blocks_table_entry_inline_text_insertion_when_table_not_unique() -> None:
    op = compile_effect_to_ir_ops(
        _uk_table_effect(),
        ET.fromstring(
            "<P4>ii in the second column, in the second entry relating to the Welsh "
            "Ministers, after \u201c(performance of principal councils)\u201d insert "
            "\u201c, Chapter 1A of Part 6 (performance of corporate joint committees).\u201d</P4>"
        ),
    )[0]
    adjudications: list[CompileAdjudication] = []

    replay_uk_ops(_table_cell_statute(duplicate_table=True), [op], adjudications_out=adjudications)

    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_table_entry_inline_text_insertion_unresolved"
    assert adjudications[0].detail["reason_code"] == "table_not_unique"
    assert adjudications[0].detail["blocking"] is True
    assert adjudications[0].detail["strict_disposition"] == "block"


def test_executor_rejects_boolean_inline_table_column_geometry_witness() -> None:
    """A JSON boolean must not become column 1 through ``int(True)``."""

    selector = {
        "rule_id": "uk_effect_table_entry_relating_column_text_patch",
        "selector_mode": "unique_relating_cell",
        "relating_text": "The Welsh Ministers",
        "column_index": True,
        "allow_unique_descendant_table": True,
    }
    op = LegalOperation(
        op_id="uk-test-boolean-inline-table-column-witness",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(("section", "159"), ("subsection", "5"))),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(
                match_text="Functions under Chapter 1 of Part 6.",
                occurrence=0,
            ),
            replacement="updated",
        ),
        source=_source(),
        provenance_tags=(f"table_cell_selector:{json.dumps(selector)}",),
    )
    adjudications: list[CompileAdjudication] = []

    replayed = replay_uk_ops(
        _table_cell_statute(),
        [op],
        adjudications_out=adjudications,
    )

    assert replayed == _table_cell_statute()
    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_malformed_provenance_selector"
    assert adjudications[0].detail["reason"] == (
        "invalid_typed_shape:column_index_not_integer"
    )
    assert adjudications[0].detail["selector_field"] == "column_index"
    assert adjudications[0].detail["selector_field_raw"] == "True"
    assert adjudications[0].detail["strict_disposition"] == "block"


def test_executor_rejects_empty_selected_column_anchor_carrier() -> None:
    """An explicit empty anchor list must not fall back to one shared anchor."""

    selector = {
        "selector_mode": "selected_columns_entry",
        "source_payload_mode": "selected_columns_entry_list_rows",
        "relating_text": "unused shared anchor",
        "direction": "after",
        "column_indices": [1, 2],
        "selected_column_anchor_match_texts": [
            [1, "The Welsh Ministers"],
            [2, "Functions under Chapter 1 of Part 6"],
        ],
        # This field is a present source carrier, not an omitted legacy field.
        # Before the guard, its empty list was falsey and the valid match-text
        # list above authorized the insertion anyway.
        "selected_column_anchor_texts": [],
        "source_names_table": True,
        "allow_unique_descendant_table": True,
    }
    op = LegalOperation(
        op_id="uk-test-empty-selected-column-anchor-carrier",
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "159"), ("subsection", "5"))),
        payload=IRNode(
            kind=IRNodeKind.TABLE,
            children=(
                IRNode(
                    kind=IRNodeKind.ROW,
                    children=(
                        IRNode(kind=IRNodeKind.CELL, text="Inserted first"),
                        IRNode(kind=IRNodeKind.CELL, text="Inserted second"),
                    ),
                ),
            ),
        ),
        source=_source(),
        sequence=1,
        provenance_tags=(f"table_row_insert_selector:{json.dumps(selector)}",),
    )
    adjudications: list[CompileAdjudication] = []

    replayed = replay_uk_ops(
        _table_cell_statute(), [op], adjudications_out=adjudications
    )

    assert replayed == _table_cell_statute()
    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_table_entry_row_insert_unresolved"
    assert adjudications[0].detail["reason_code"] == "invalid_selector"
    assert adjudications[0].detail["strict_disposition"] == "block"


def test_executor_blocks_malformed_is_eur_statute_metadata() -> None:
    """A string EUR marker must not silently choose the non-EUR target grammar."""

    base = _base_statute()
    statute = IRStatute(
        statute_id=base.statute_id,
        title=base.title,
        body=base.body,
        supplements=base.supplements,
        metadata={"is_eur": "false"},
    )
    op = LegalOperation(
        op_id="uk-test-malformed-is-eur-metadata",
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(("section", "1"),)),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="Section one.", occurrence=0),
            replacement="Must not be applied.",
        ),
        source=_source(),
        sequence=1,
    )
    adjudications: list[CompileAdjudication] = []

    replayed = replay_uk_ops(statute, [op], adjudications_out=adjudications)

    assert replayed == statute
    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_malformed_statute_metadata"
    detail = adjudications[0].detail
    assert detail["reason"] == "invalid_typed_shape:is_eur_not_boolean"
    assert detail["metadata_field"] == "is_eur"
    assert detail["metadata_field_raw"] == "false"
    assert detail["strict_disposition"] == "block"


@pytest.mark.parametrize(
    ("target", "expected_field", "expected_reason", "expected_raw"),
    (
        (
            cast(LegalAddress, {"path": [["section", "1"]]}),
            "target",
            "target_not_legal_address",
            "dict",
        ),
        (
            LegalAddress(
                path=cast(
                    tuple[tuple[str, str], ...],
                    (["section", "1"],),
                )
            ),
            "path[0]",
            "path_entry_not_pair",
            "['section', '1']",
        ),
        (
            LegalAddress(
                path=cast(tuple[tuple[str, str], ...], ((3, "1"),))
            ),
            "path[0].kind",
            "path_kind_not_string",
            "3",
        ),
        (
            LegalAddress(
                path=cast(tuple[tuple[str, str], ...], (("section", False),))
            ),
            "path[0].label",
            "path_label_not_string",
            "False",
        ),
        (
            LegalAddress(
                path=(("section", "1"),),
                special=cast(FacetKind, "whole_act"),
            ),
            "special",
            "special_not_facet",
            "whole_act",
        ),
        (
            LegalAddress(path=(("section", "1"),), root=cast(str, True)),
            "root",
            "root_not_string",
            "True",
        ),
        (
            LegalAddress(
                path=(("section", "1"),),
                ordinals=cast(tuple[tuple[int, int], ...], ((0, True),)),
            ),
            "ordinals[0].ordinal",
            "ordinal_not_integer",
            "True",
        ),
    ),
)
def test_executor_blocks_malformed_target_address_carriers(
    target: LegalAddress,
    expected_field: str,
    expected_reason: str,
    expected_raw: str,
) -> None:
    op = LegalOperation(
        op_id="uk-test-malformed-target-address",
        action=StructuralAction.TEXT_PATCH,
        target=target,
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="Section one.", occurrence=0),
            replacement="Must not be applied.",
        ),
        source=_source(),
        sequence=1,
    )
    adjudications: list[CompileAdjudication] = []

    replayed = replay_uk_ops(_base_statute(), [op], adjudications_out=adjudications)

    assert replayed == _base_statute()
    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_malformed_target_address"
    detail = adjudications[0].detail
    assert detail["reason_code"] == expected_reason
    assert detail["target_field"] == expected_field
    assert detail["target_field_raw"] == expected_raw
    assert detail["strict_disposition"] == "block"


def test_prepare_conserves_malformed_target_address_rejection() -> None:
    op = LegalOperation(
        op_id="uk-test-conserved-malformed-target-address",
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(
            path=cast(tuple[tuple[str, str], ...], (("section", False),))
        ),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="Section one.", occurrence=0),
            replacement="Must not be applied.",
        ),
        source=_source(),
        sequence=1,
    )

    prepared = _prepare_replay_uk_ops([op])

    assert prepared.accepted_ops == ()
    assert prepared.rejected_ops == (op,)
    assert prepared.filter_result.accepted_items == ()
    assert prepared.filter_result.rejected_payloads == (op,)
    assert len(prepared.filter_result.rejected_items) == 1
    rejected = prepared.filter_result.rejected_items[0]
    assert rejected.reason_code == "uk_replay_malformed_target_address"
    assert rejected.blocking is True
    assert len(prepared.rejected_adjudications) == 1
    assert prepared.rejected_adjudications[0].detail["reason_code"] == (
        "path_label_not_string"
    )


def test_direct_executor_apply_blocks_malformed_target_address() -> None:
    op = LegalOperation(
        op_id="uk-test-direct-malformed-target-address",
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(
            path=cast(tuple[tuple[str, str], ...], (("section", False),))
        ),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="Section one.", occurrence=0),
            replacement="Must not be applied.",
        ),
        source=_source(),
        sequence=1,
    )
    adjudications: list[CompileAdjudication] = []
    executor = UKReplayExecutor(_base_statute(), adjudications_out=adjudications)

    executor.apply_op(op)

    assert executor.statute == _base_statute()
    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_malformed_target_address"
    assert adjudications[0].detail["reason_code"] == "path_label_not_string"


def test_direct_executor_checks_target_before_malformed_selector_note() -> None:
    op = LegalOperation(
        op_id="uk-test-direct-malformed-target-and-selector",
        action=StructuralAction.INSERT,
        target=LegalAddress(
            path=cast(tuple[tuple[str, str], ...], (("section", False),))
        ),
        payload=IRNode(kind=IRNodeKind.ROW, text="Must not be inserted."),
        source=_source(),
        sequence=1,
        provenance_tags=("table_row_insert_selector:{not-json",),
    )
    adjudications: list[CompileAdjudication] = []
    executor = UKReplayExecutor(_base_statute(), adjudications_out=adjudications)

    executor.apply_op(op)

    assert executor.statute == _base_statute()
    assert [row.kind for row in adjudications] == [
        "uk_replay_malformed_target_address"
    ]
    assert adjudications[0].detail["reason_code"] == "path_label_not_string"


def test_executor_accepts_well_typed_target_address_carrier() -> None:
    op = LegalOperation(
        op_id="uk-test-valid-target-address",
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(("section", "1"),)),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="Section one.", occurrence=0),
            replacement="Section one, amended.",
        ),
        source=_source(),
        sequence=1,
    )
    adjudications: list[CompileAdjudication] = []

    replayed = replay_uk_ops(_base_statute(), [op], adjudications_out=adjudications)

    assert replayed.body.children[0].text == "Section one, amended."
    assert all(
        row.kind != "uk_replay_malformed_target_address"
        for row in adjudications
    )


def test_executor_records_text_match_missing() -> None:
    adjudications: list[CompileAdjudication] = []
    executor = UKReplayExecutor(_base_statute(), adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_text_replace_no_match",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "1"),)),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="does-not-exist", occurrence=0),
                replacement="updated",
            ),
            source=_source(),
        )
    )

    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_text_match_missing"
    assert adjudications[0].detail["action"] == "text_replace"
    assert adjudications[0].detail["text_match"] == "does-not-exist"


def test_executor_records_missing_structured_text_patch_payload() -> None:
    adjudications: list[CompileAdjudication] = []
    executor = UKReplayExecutor(_base_statute(), adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_text_replace_missing_structured_payload",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "1"),)),
            source=_source(),
        )
    )

    assert executor.statute.body.children[0].text == "Section one."
    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_text_patch_missing_structured_payload"
    assert adjudications[0].detail["action"] == "text_replace"
    assert adjudications[0].detail["target"] == "section:1"
    assert adjudications[0].detail["family"] == "unsupported_or_unresolved_action"
    assert adjudications[0].detail["reason_code"] == "missing_structured_text_patch"
    assert adjudications[0].detail["blocking"] is True
    assert adjudications[0].detail["strict_disposition"] == "block"
    assert adjudications[0].detail["quirks_disposition"] == "record"


def test_executor_recovers_implicit_first_subparagraph_parent_text_patch() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="ukpga/2020/17",
        title="Test Act",
        body=IRNode(kind=IRNodeKind.BODY, label=None, text="", children=()),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="6",
                text="",
                children=(
                    IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label="43A",
                        text=(
                            "Where a youth rehabilitation order imposes an "
                            "electronic monitoring requirement, the offender must comply."
                        ),
                        children=(
                            IRNode(kind=IRNodeKind.ITEM, label="i", text="a separate item"),
                            IRNode(kind=IRNodeKind.ITEM, label="a", text="first item"),
                            IRNode(kind=IRNodeKind.ITEM, label="b", text="second item"),
                        ),
                    ),
                ),
            ),
        ),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_implicit_first_subparagraph_parent_text",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(
                path=(
                    ("schedule", "6"),
                    ("paragraph", "43A"),
                    ("subparagraph", "1"),
                ),
            ),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="electronic monitoring requirement", occurrence=0),
                replacement="electronic compliance monitoring requirement",
            ),
            source=_source(),
        )
    )

    paragraph = executor.statute.supplements[0].children[0]
    assert "electronic compliance monitoring requirement" in paragraph.text
    assert [child.label for child in paragraph.children] == ["i", "a", "b"]
    assert paragraph.children[0].text == "a separate item"
    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_implicit_first_subparagraph_parent_text_recovered"
    assert adjudications[0].detail["target"] == "@supplements schedule:6/paragraph:43A/subparagraph:1"
    assert adjudications[0].detail["recovery_target"] == "@supplements schedule:6/paragraph:43A"
    assert adjudications[0].detail["family"] == "target_resolution_recovery"
    assert adjudications[0].detail["blocking"] is False
    assert adjudications[0].detail["strict_disposition"] == "block"
    assert adjudications[0].detail["quirks_disposition"] == "apply"
    assert adjudications[0].detail["target_resolution"]["target_resolution_status"] == "recovered"
    assert adjudications[0].detail["target_resolution"]["source_target"] == (
        "@supplements schedule:6/paragraph:43A/subparagraph:1"
    )
    assert adjudications[0].detail["target_resolution"]["selected_target"] == "@supplements schedule:6/paragraph:43A"
    assert adjudications[0].detail["target_resolution"]["scope_confidence"] == "fallback"


def test_executor_recovery_detail_preserves_schedule_ordinal_identity() -> None:
    """Parent-text recovery evidence remains bound to a duplicate schedule."""

    def schedule(text_prefix: str) -> IRNode:
        return IRNode(
            kind=IRNodeKind.SCHEDULE,
            label="6",
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.PARAGRAPH,
                    label="43A",
                    text=(
                        f"{text_prefix} youth rehabilitation order imposes an "
                        "electronic monitoring requirement, the offender must comply."
                    ),
                    children=(IRNode(kind=IRNodeKind.ITEM, label="i", text="item"),),
                ),
            ),
        )

    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="ukpga/2020/17",
        title="Test Act",
        body=IRNode(kind=IRNodeKind.BODY, label=None, text="", children=()),
        supplements=(schedule("first"), schedule("second")),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)
    target = LegalAddress(
        path=(
            ("schedule", "6"),
            ("paragraph", "43A"),
            ("subparagraph", "1"),
        ),
        ordinals=((0, 2),),
    )

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_duplicate_schedule_parent_text_recovery",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=target,
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(
                    match_text="electronic monitoring requirement", occurrence=0
                ),
                replacement="electronic compliance monitoring requirement",
            ),
            source=_source(),
        )
    )

    assert "electronic compliance monitoring requirement" not in (
        executor.statute.supplements[0].children[0].text
    )
    assert "electronic compliance monitoring requirement" in (
        executor.statute.supplements[1].children[0].text
    )
    assert len(adjudications) == 1
    detail = adjudications[0].detail
    assert detail["target"] == (
        "@supplements schedule:6/paragraph:43A/subparagraph:1[ordinals:0=2]"
    )
    assert detail["recovery_target"] == (
        "@supplements schedule:6/paragraph:43A[ordinals:0=2]"
    )
    assert detail["target_resolution"]["source_target"] == detail["target"]
    assert detail["target_resolution"]["selected_target"] == detail["recovery_target"]


def test_executor_recovers_direct_section_paragraph_text_patch_from_unique_child() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2001/2",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="48",
                    text="",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="1",
                            text="local transport authority means a transport authority",
                        ),
                        IRNode(kind=IRNodeKind.SUBSECTION, label="2", text="authority"),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_direct_section_paragraph_child_text",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "48"), ("paragraph", "a"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="authority", occurrence=2),
                replacement="authority (i) ",
            ),
            source=_source(),
        )
    )

    section = executor.statute.body.children[0]
    assert "transport authority (i) " in section.children[0].text
    assert section.children[1].text == "authority"
    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_direct_section_paragraph_child_text_recovered"
    assert adjudications[0].detail["target"] == "section:48/paragraph:a"
    assert adjudications[0].detail["recovery_target"] == "section:48/subsection:1"
    assert adjudications[0].detail["blocking"] is False
    assert adjudications[0].detail["strict_disposition"] == "block"
    assert adjudications[0].detail["quirks_disposition"] == "apply"


def test_executor_blocks_direct_section_paragraph_text_patch_when_child_text_ambiguous() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2001/2",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="48",
                    text="",
                    children=(
                        IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="authority authority"),
                        IRNode(kind=IRNodeKind.SUBSECTION, label="2", text="authority authority"),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_direct_section_paragraph_ambiguous_child_text",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "48"), ("paragraph", "a"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="authority", occurrence=2),
                replacement="authority (i) ",
            ),
            source=_source(),
        )
    )

    section = executor.statute.body.children[0]
    assert section.children[0].text == "authority authority"
    assert section.children[1].text == "authority authority"
    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_direct_section_paragraph_carrier_gap"


def test_executor_records_punctuation_spacing_text_match_recovery() -> None:
    adjudications: list[CompileAdjudication] = []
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
                    label="1",
                    text="Reference to the Fatal Accidents and Sudden Deaths Inquiry (Scotland) Act 1976 (c. 14).",
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_text_replace_citation_spacing",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "1"),)),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(
                    match_text="Fatal Accidents and Sudden Deaths Inquiry (Scotland) Act 1976 (c.14)",
                    occurrence=0,
                ),
                replacement="Inquiries into Fatal Accidents and Sudden Deaths etc. (Scotland) Act 2016",
            ),
            source=_source(),
        )
    )

    assert executor.statute.body.children[0].text == (
        "Reference to the Inquiries into Fatal Accidents and Sudden Deaths etc. (Scotland) Act 2016."
    )
    assert [adjudication.kind for adjudication in adjudications] == [
        "uk_replay_text_match_punctuation_space_normalized"
    ]
    assert adjudications[0].detail["blocking"] is False
    assert adjudications[0].detail["strict_disposition"] == "record"
    assert adjudications[0].detail["quirks_disposition"] == "record"
    assert adjudications[0].detail["family"] == "text_match_recovery"


def test_executor_records_punctuation_spacing_text_match_recovery_when_feed_has_citation_space() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2000/1",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="26B",
                    text="which contravenes the Data Protection Act 1998 (c.29),",
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_text_replace_citation_feed_spacing",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "26B"),)),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(
                    match_text="the Data Protection Act 1998 (c. 29)",
                    occurrence=0,
                ),
                replacement="the data protection legislation",
            ),
            source=_source(),
        )
    )

    assert executor.statute.body.children[0].text == (
        "which contravenes the data protection legislation,"
    )
    assert [adjudication.kind for adjudication in adjudications] == [
        "uk_replay_text_match_punctuation_space_normalized"
    ]


def test_executor_records_punctuation_spacing_text_match_recovery_with_trailing_feed_space() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2000/7",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="22",
                    text=(
                        "final for the purposes of section 28 (appeals) "
                        "of the Sheriff Courts (Scotland) Act 1907 (c. 51)."
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_text_replace_trailing_feed_space",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "22"),)),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(
                    match_text=(
                        "section 28 (appeals) of the Sheriff Courts "
                        "(Scotland) Act 1907 (c.51) "
                    ),
                    occurrence=0,
                ),
                replacement="section 114(1) of the Courts Reform (Scotland) Act 2014",
            ),
            source=_source(),
        )
    )

    assert executor.statute.body.children[0].text == (
        "final for the purposes of section 114(1) of the Courts Reform (Scotland) Act 2014."
    )
    assert [adjudication.kind for adjudication in adjudications] == [
        "uk_replay_text_match_punctuation_space_normalized"
    ]


def test_executor_records_punctuation_spacing_text_from_to_recovery() -> None:
    adjudications: list[CompileAdjudication] = []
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
                    label="1",
                    text="old words from a reference to the Fire Services Act 1947 (c. 41) and more",
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_text_from_to_citation_spacing",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "1"),)),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="TEXT_FROM_a_TO_(c.41)", occurrence=0),
                replacement="an employee of a relevant authority",
            ),
            source=_source(),
        )
    )

    assert executor.statute.body.children[0].text == (
        "old words from an employee of a relevant authority and more"
    )
    assert [adjudication.kind for adjudication in adjudications] == [
        "uk_replay_text_match_punctuation_space_normalized"
    ]


def test_executor_text_from_to_occurrence_counts_single_word_tokens() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2000/11",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="16",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="1",
                            children=(
                                IRNode(
                                    kind=IRNodeKind.PARAGRAPH,
                                    label="a",
                                    text=(
                                        "any refusal of an ordinary Surveillance Commissioner "
                                        "to approve an authorisation for the carrying out of "
                                        "intrusive surveillance;"
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_range_occurrence_word_token",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "16"), ("subsection", "1"), ("paragraph", "a"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(
                    match_text="TEXT_FROM_an_TO_surveillance",
                    occurrence=2,
                ),
                replacement="the authorisation",
            ),
            source=_source(),
        )
    )

    assert executor.statute.body.children[0].children[0].children[0].text == (
        "any refusal of an ordinary Surveillance Commissioner to approve the authorisation;"
    )
    assert [row.kind for row in adjudications] == [
        "uk_replay_text_range_anchor_word_boundary_normalized",
        "uk_replay_node_local_range_text_rewrite_applied",
    ]
    assert adjudications[0].detail["family"] == "text_match_recovery"
    assert adjudications[0].detail["strict_disposition"] == "record"
    assert adjudications[1].detail["family"] == "text_rewrite_recovery"
    assert adjudications[1].detail["blocking"] is False
    assert adjudications[1].detail["strict_disposition"] == "record"
    assert adjudications[1].detail["source_shape"] == "node_local_range_selector"


def test_executor_records_word_punctuation_elision_text_match_recovery() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2003/11",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="21",
                    text="The tenants soninlaw may apply.",
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_text_replace_word_punctuation_elision",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "21"),)),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="tenant's son-in-law", occurrence=0),
                replacement="eligible family member",
            ),
            source=_source(),
        )
    )

    assert executor.statute.body.children[0].text == "The eligible family member may apply."
    assert [adjudication.kind for adjudication in adjudications] == [
        "uk_replay_text_match_word_punctuation_elided"
    ]
    assert adjudications[0].detail["blocking"] is False
    assert adjudications[0].detail["strict_disposition"] == "record"
    assert adjudications[0].detail["quirks_disposition"] == "record"
    assert adjudications[0].detail["family"] == "text_match_recovery"


def test_executor_does_not_word_punctuation_recover_across_whitespace() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2003/11",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="21",
                    text="The tenant s son in law may apply.",
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_text_replace_word_punctuation_elision_negative",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "21"),)),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="tenant's son-in-law", occurrence=0),
                replacement="eligible family member",
            ),
            source=_source(),
        )
    )

    assert executor.statute.body.children[0].text == "The tenant s son in law may apply."
    assert [adjudication.kind for adjudication in adjudications] == [
        "uk_replay_text_match_normalized_preimage_present_gap"
    ]


def test_executor_records_rotated_trailing_comma_omission_recovery() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="ukpga/2020/17",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="1",
                    text=(
                        "Schedule 15 (life sentence for second offence: "
                        "listed offences), Part 4 is amended as follows."
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_rotated_trailing_comma_omission",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "1"),)),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.DELETE,
                selector=TextSelector(match_text="Part 4,", occurrence=0),
            ),
            source=_source(),
        )
    )

    assert executor.statute.body.children[0].text == (
        "Schedule 15 (life sentence for second offence: listed offences), "
        "is amended as follows."
    )
    assert [adjudication.kind for adjudication in adjudications] == [
        "uk_replay_text_match_rotated_trailing_comma_omission"
    ]
    assert str(adjudications[0].detail["applied_match"]).strip() == "Part 4"
    assert adjudications[0].detail["source_shape"] == "trailing_comma_rotated_before_phrase"
    assert adjudications[0].detail["strict_disposition"] == "record"
    assert adjudications[0].detail["family"] == "text_match_recovery"


def test_executor_does_not_rotate_trailing_comma_omission_when_phrase_is_not_unique() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="ukpga/2020/17",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="1",
                    text="Before Part 4 and, Part 4 is amended as follows.",
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_rotated_trailing_comma_omission_not_unique",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "1"),)),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.DELETE,
                selector=TextSelector(match_text="Part 4,", occurrence=0),
            ),
            source=_source(),
        )
    )

    assert executor.statute.body.children[0].text == "Before Part 4 and, Part 4 is amended as follows."
    assert [adjudication.kind for adjudication in adjudications] == [
        "uk_replay_text_match_normalized_preimage_present_gap"
    ]
    assert adjudications[0].detail["blocking"] is True


def test_executor_classifies_text_match_already_rewritten() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="ukpga/2000/1",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="Alpha new Beta"),),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_text_replace_already_rewritten",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "1"),)),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="old", occurrence=0),
                replacement="new",
            ),
            source=_source(),
        )
    )

    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_text_match_already_rewritten"
    assert adjudications[0].detail["text_match"] == "old"
    assert adjudications[0].detail["replacement_text"] == "new"
    assert executor.statute.body.children[0].text == "Alpha new Beta"


def test_executor_uses_typed_text_patch_without_legacy_text_fields() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="ukpga/2000/1",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="Alpha old Beta"),),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_text_replace_typed_patch",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "1"),)),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="old", occurrence=0),
                replacement="new",
            ),
            source=_source(),
        )
    )

    assert adjudications == []
    assert executor.statute.body.children[0].text == "Alpha new Beta"


def test_executor_treats_regex_fallback_replacement_as_literal_source_text() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="ukpga/2000/1",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(kind=IRNodeKind.SECTION, label="1", text="Alpha old   text Beta"),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_text_replace_literal_backslash_digit",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "1"),)),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="old text", occurrence=0),
                replacement=r"7\5 kilograms",
            ),
            source=_source(),
        )
    )

    assert adjudications == []
    assert executor.statute.body.children[0].text == r"Alpha 7\5 kilograms Beta"


def test_executor_classifies_same_target_text_patch_preimage_drift() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="ukpga/2000/1",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="Alpha old Beta"),),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_text_replace_first",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "1"),)),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="old", occurrence=0),
                replacement="new",
            ),
            source=_source(),
        )
    )
    executor.apply_op(
        LegalOperation(
            op_id="uk_test_text_replace_preimage_drift",
            sequence=2,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "1"),)),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="old", occurrence=0),
                replacement="other",
            ),
            source=_source(),
        )
    )

    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_text_patch_preimage_drift"
    assert adjudications[0].detail["blocking"] is True
    assert adjudications[0].detail["strict_disposition"] == "block"
    assert adjudications[0].detail["quirks_disposition"] == "record"
    assert adjudications[0].detail["prior_same_target_text_patch_op_ids"] == ("uk_test_text_replace_first",)
    assert adjudications[0].detail["prior_same_target_text_patch_count"] == 1
    assert adjudications[0].detail["target_container"] == "section"
    assert adjudications[0].detail["target_granularity"] == "section"
    assert executor.statute.body.children[0].text == "Alpha new Beta"


def test_executor_does_not_merge_text_patch_history_for_duplicate_ordinals() -> None:
    """Per-target text evidence keeps duplicate occurrences separate."""

    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="ukpga/2000/duplicate-text-targets",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(kind=IRNodeKind.SECTION, label="1", text="Alpha old first."),
                IRNode(kind=IRNodeKind.SECTION, label="1", text="Alpha old second."),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)
    first_target = LegalAddress(
        path=(("section", "1"),),
        ordinals=((0, 1),),
    )
    second_target = LegalAddress(
        path=(("section", "1"),),
        ordinals=((0, 2),),
    )

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_duplicate_text_first",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=first_target,
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="old", occurrence=0),
                replacement="new",
            ),
            source=_source(),
        )
    )
    executor.apply_op(
        LegalOperation(
            op_id="uk_test_duplicate_text_second_missing_preimage",
            sequence=2,
            action=StructuralAction.TEXT_PATCH,
            target=second_target,
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="not present", occurrence=0),
                replacement="other",
            ),
            source=_source(),
        )
    )

    assert len(adjudications) == 1
    assert adjudications[0].detail["prior_same_target_text_patch_op_ids"] == ()
    assert adjudications[0].detail["prior_same_target_text_patch_count"] == 0
    assert adjudications[0].kind != "uk_replay_text_patch_preimage_drift"
    assert executor.statute.body.children[0].text == "Alpha new first."
    assert executor.statute.body.children[1].text == "Alpha old second."


def test_executor_records_normalized_replacement_already_present_before_preimage_drift() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="ukpga/2000/1",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="Alpha old Beta"),),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_text_replace_first",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "1"),)),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="old", occurrence=0),
                replacement="30 December 2020",
            ),
            source=_source(),
        )
    )
    executor.apply_op(
        LegalOperation(
            op_id="uk_test_text_replace_replacement_normalized_present",
            sequence=2,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "1"),)),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="\u201830 September 2020\u2019", occurrence=0),
                replacement="\u201830 December 2020",
            ),
            source=_source(),
        )
    )

    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_text_match_replacement_normalized_present"
    assert adjudications[0].detail["blocking"] is False
    assert adjudications[0].detail["strict_disposition"] == "record"
    assert adjudications[0].detail["quirks_disposition"] == "record"
    assert adjudications[0].detail["source_shape"] == "replacement_normalized_present"
    assert adjudications[0].detail["prior_same_target_text_patch_op_ids"] == ("uk_test_text_replace_first",)
    assert executor.statute.body.children[0].text == "Alpha 30 December 2020 Beta"


def test_executor_classifies_multi_prior_same_target_text_patch_preimage_drift() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="ukpga/2000/1",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="Alpha old one two"),),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    for sequence, op_id, match_text, replacement in (
        (1, "uk_test_text_replace_first", "old", "new"),
        (2, "uk_test_text_replace_second", "one", "uno"),
        (3, "uk_test_text_replace_multi_drift", "old", "other"),
    ):
        executor.apply_op(
            LegalOperation(
                op_id=op_id,
                sequence=sequence,
                action=StructuralAction.TEXT_PATCH,
                target=LegalAddress(path=(("section", "1"),)),
                text_patch=TextPatchSpec(
                    kind=TextPatchKindEnum.REPLACE,
                    selector=TextSelector(match_text=match_text, occurrence=0),
                    replacement=replacement,
                ),
                source=_source(),
            )
        )

    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_text_patch_preimage_drift_multi_prior_same_target"
    assert adjudications[0].detail["prior_same_target_text_patch_op_ids"] == (
        "uk_test_text_replace_first",
        "uk_test_text_replace_second",
    )
    assert adjudications[0].detail["prior_same_target_text_patch_count"] == 2
    assert executor.statute.body.children[0].text == "Alpha new uno two"


def test_executor_recovers_unique_numeric_list_trailing_comma_anchor() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2000/5",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="17",
                    text="Subject to sections 18, 19, 20, 23, 27, 28 and 60 of this Act.",
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    for sequence, op_id, match_text, replacement in (
        (1, "uk_test_numeric_list_first", "18", "18 to 18C "),
        (2, "uk_test_numeric_list_second", "27,", "27, 27A, "),
        (3, "uk_test_numeric_list_trailing_comma", "28,", "28, 28A, "),
    ):
        executor.apply_op(
            LegalOperation(
                op_id=op_id,
                sequence=sequence,
                action=StructuralAction.TEXT_PATCH,
                target=LegalAddress(path=(("section", "17"),)),
                text_patch=TextPatchSpec(
                    kind=TextPatchKindEnum.REPLACE,
                    selector=TextSelector(match_text=match_text, occurrence=0),
                    replacement=replacement,
                ),
                source=_source(),
            )
        )

    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_numeric_list_trailing_comma_anchor_normalized"
    assert adjudications[0].detail["blocking"] is False
    assert adjudications[0].detail["strict_disposition"] == "record"
    assert adjudications[0].detail["source_shape"] == "numeric_list_trailing_comma_before_conjunction"
    assert adjudications[0].detail["applied_match"] == "28"
    assert adjudications[0].detail["prior_same_target_text_patch_op_ids"] == (
        "uk_test_numeric_list_first",
        "uk_test_numeric_list_second",
    )
    assert "28, 28A, and 60" in executor.statute.body.children[0].text


def test_executor_rejects_ambiguous_numeric_list_trailing_comma_anchor() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2000/5",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="17",
                    text="Sections 28 and 60 apply; sections 28 and 61 also apply.",
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    for sequence, op_id, match_text, replacement in (
        (1, "uk_test_numeric_list_prior", "Sections", "Provisions"),
        (2, "uk_test_numeric_list_ambiguous", "28,", "28, 28A, "),
    ):
        executor.apply_op(
            LegalOperation(
                op_id=op_id,
                sequence=sequence,
                action=StructuralAction.TEXT_PATCH,
                target=LegalAddress(path=(("section", "17"),)),
                text_patch=TextPatchSpec(
                    kind=TextPatchKindEnum.REPLACE,
                    selector=TextSelector(match_text=match_text, occurrence=0),
                    replacement=replacement,
                ),
                source=_source(),
            )
        )

    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_text_patch_preimage_drift"
    assert adjudications[0].detail["blocking"] is True
    assert executor.statute.body.children[0].text == (
        "Provisions 28 and 60 apply; sections 28 and 61 also apply."
    )


def test_executor_classifies_synthetic_text_selector_gap() -> None:
    adjudications: list[CompileAdjudication] = []
    executor = UKReplayExecutor(_base_statute(), adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_synthetic_text_selector_gap",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "1"),)),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="TEXT_FROM_opening_TO_END", occurrence=0),
                replacement="replacement",
            ),
            source=_source(),
        )
    )

    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_text_match_synthetic_selector_gap"
    assert adjudications[0].detail["blocking"] is True
    assert executor.statute.body.children[0].text == "Section one."


def test_executor_classifies_absent_definition_preimage_without_replay_fallback() -> None:
    """A source-named definition term absent from the live subtree stays blocked."""

    adjudications: list[CompileAdjudication] = []
    executor = UKReplayExecutor(_base_statute(), adjudications_out=adjudications)
    selector = (
        "TEXT_IN_DEFINITION_The standard scale\x1fREPLACE\x1f"
        "section 289G of the Criminal Procedure (Scotland) Act 1975"
    )

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_absent_definition_preimage",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "1"),)),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text=selector),
                replacement="section 225(1) of the Criminal Procedure (Scotland) Act 1995",
            ),
            source=_source(),
        )
    )

    assert executor.statute is not None
    assert executor.statute.body.children[0].text == "Section one."
    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_text_match_synthetic_selector_gap"
    assert adjudications[0].detail["source_shape"] == "definition_entry_preimage_absent"


def test_executor_keeps_live_definition_term_as_unresolved_selector_shape() -> None:
    """A live term with an unsupported definition prose shape is not widened."""

    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="ukpga/2026/definition-shape",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="1",
                    text="The standard scale is a live term without a definition predicate.",
                ),
            ),
        ),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_live_definition_selector_shape",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "1"),)),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(
                    match_text="TEXT_IN_DEFINITION_The standard scale\x1fREPLACE\x1fold"
                ),
                replacement="new",
            ),
            source=_source(),
        )
    )

    assert executor.statute.body.children[0].text == (
        "The standard scale is a live term without a definition predicate."
    )
    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_text_match_synthetic_selector_gap"
    assert adjudications[0].detail["source_shape"] == "definition_entry_selector_unresolved"


def test_executor_classifies_range_synthetic_text_selector_gap() -> None:
    adjudications: list[CompileAdjudication] = []
    executor = UKReplayExecutor(_base_statute(), adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_range_synthetic_text_selector_gap",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "1"),)),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.DELETE,
                selector=TextSelector(match_text="FROM_informed_TO_practicable and", occurrence=0),
            ),
            source=_source(),
        )
    )

    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_text_match_synthetic_selector_gap"
    assert adjudications[0].detail["blocking"] is True
    assert executor.statute.body.children[0].text == "Section one."


def test_executor_applies_labeled_child_end_range_without_target_hijack() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2000/4",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="58",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="6",
                            text=(
                                "In making a guardianship order the sheriff shall, "
                                "except where— require an individual appointed as guardian "
                                "to find caution."
                            ),
                            children=(
                                IRNode(
                                    kind=IRNodeKind.PARAGRAPH,
                                    label="a",
                                    text="the individual is unable to find caution; but",
                                ),
                                IRNode(
                                    kind=IRNodeKind.PARAGRAPH,
                                    label="b",
                                    text=(
                                        "the sheriff is satisfied that nevertheless he is "
                                        "suitable to be appointed guardian,"
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_labeled_child_end_range",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "58"), ("subsection", "6"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(
                    match_text=f"TEXT_FROM_CHILD_END{US}paragraph{US}b{US}shall",
                    occurrence=0,
                ),
                replacement="may",
            ),
            source=_source(),
        )
    )

    subsection = executor.statute.body.children[0].children[0]
    assert subsection.text == (
        "In making a guardianship order the sheriff may require an individual "
        "appointed as guardian to find caution."
    )
    # executor.statute is a UKMutableStatute: IRNode.children is a list
    # (the mutable working representation), not the immutable IRNode tuple that
    # replay_uk_ops(...) returns. The sibling .children == () assertions in this
    # file all inspect replay_uk_ops results, not executor.statute directly.
    assert subsection.children == ()
    assert [row.kind for row in adjudications] == ["uk_replay_labeled_child_end_range_applied"]
    assert adjudications[0].detail["blocking"] is False
    assert adjudications[0].detail["strict_disposition"] == "record"


def test_executor_blocks_labeled_child_end_range_when_child_missing() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2000/4",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="58",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="6",
                            text="The sheriff shall, except where— require caution.",
                            children=(
                                IRNode(kind=IRNodeKind.PARAGRAPH, label="a", text="condition a"),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_labeled_child_end_range_missing_child",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "58"), ("subsection", "6"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(
                    match_text=f"TEXT_FROM_CHILD_END{US}paragraph{US}b{US}shall",
                    occurrence=0,
                ),
                replacement="may",
            ),
            source=_source(),
        )
    )

    subsection = executor.statute.body.children[0].children[0]
    assert subsection.text == "The sheriff shall, except where— require caution."
    assert len(subsection.children) == 1
    assert [row.kind for row in adjudications] == ["uk_replay_text_match_synthetic_selector_gap"]
    assert adjudications[0].detail["blocking"] is True


def test_executor_applies_after_anchor_to_end_text_patch_without_flattening_children() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="ukpga/2020/17",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="224",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="2",
                            text="imprisonment for a term of not more than 1 year",
                            children=(
                                IRNode(
                                    kind=IRNodeKind.PARAGRAPH,
                                    label="a",
                                    text="child text preserved",
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_after_anchor_to_end",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "224"), ("subsection", "2"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="TEXT_AFTER_more than_TO_END", occurrence=0),
                replacement="6 months or 12 months",
            ),
            source=_source(),
        )
    )

    subsection = executor.statute.body.children[0].children[0]
    assert subsection.text == "imprisonment for a term of not more than 6 months or 12 months"
    assert subsection.children[0].text == "child text preserved"
    assert [row.kind for row in adjudications] == ["uk_replay_after_anchor_to_end_text_rewrite_applied"]
    assert adjudications[0].detail["blocking"] is False
    assert adjudications[0].detail["strict_disposition"] == "record"
    assert adjudications[0].detail["source_shape"] == "after_anchor_to_end_selector"


def test_executor_applies_after_anchor_before_final_word_patch_without_flattening_children() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="ukpga/2000/6",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(),
        ),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="1",
                children=(
                    IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label="5",
                        children=(
                            IRNode(
                                kind=IRNodeKind.SUBPARAGRAPH,
                                label="5",
                                children=(
                                    IRNode(
                                        kind=IRNodeKind.ITEM,
                                        label="a",
                                        text="where section 5 applied) old tail and",
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_after_anchor_before_final_word",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(
                path=(
                    ("schedule", "1"),
                    ("paragraph", "5"),
                    ("subparagraph", "5"),
                    ("item", "a"),
                )
            ),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(
                    match_text=f"TEXT_AFTER_ANCHOR_BEFORE_FINAL_WORD{US}applied){US}and",
                    occurrence=0,
                ),
                replacement="new tail",
            ),
            source=_source(),
        )
    )

    item = executor.statute.supplements[0].children[0].children[0].children[0]
    assert item.text == "where section 5 applied) new tail and"
    assert [row.kind for row in adjudications] == [
        "uk_replay_after_anchor_before_final_word_text_rewrite_applied"
    ]
    assert adjudications[0].detail["blocking"] is False
    assert adjudications[0].detail["strict_disposition"] == "record"
    assert adjudications[0].detail["source_shape"] == "after_anchor_before_final_word_selector"


def test_executor_applies_before_child_text_patch_without_flattening_children() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="ukpga/2020/17",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="323",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="2",
                            text="The old opening words, taking into account",
                            children=(
                                IRNode(
                                    kind=IRNodeKind.PARAGRAPH,
                                    label="a",
                                    text="first factor",
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_before_child_text_replace",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "323"), ("subsection", "2"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(
                    match_text="TEXT_BEFORE_CHILD_paragraph_a",
                    occurrence=0,
                ),
                replacement="The minimum term must be adjusted, taking into account-",
            ),
            source=_source(),
        )
    )

    subsection = executor.statute.body.children[0].children[0]
    assert subsection.text == "The minimum term must be adjusted, taking into account-"
    assert subsection.children[0].text == "first factor"
    assert [finding.kind for finding in adjudications] == [
        "uk_replay_source_carried_before_child_text_rewrite_applied"
    ]
    assert adjudications[0].detail["text_match"] == "TEXT_BEFORE_CHILD_paragraph_a"
    assert adjudications[0].detail["family"] == "text_rewrite_recovery"
    assert adjudications[0].detail["blocking"] is False
    assert adjudications[0].detail["strict_disposition"] == "record"
    assert adjudications[0].detail["source_shape"] == "source_carried_before_child_selector"


def test_executor_blocks_after_child_text_patch_when_anchor_is_ambiguous() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="ukpga/2020/17",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="11",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="1",
                            children=(
                                IRNode(
                                    kind=IRNodeKind.PARAGRAPH,
                                    label="b",
                                    children=(
                                        IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="i", text="first"),
                                        IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="i", text="second"),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_after_child_ambiguous_anchor",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "11"), ("subsection", "1"), ("paragraph", "b"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="TEXT_AFTER_CHILD_subparagraph_i", occurrence=0),
                replacement="or",
            ),
            source=_source(),
        )
    )

    subparagraphs = executor.statute.body.children[0].children[0].children[0].children
    assert [child.text for child in subparagraphs] == ["first", "second"]
    assert [finding.kind for finding in adjudications] == ["uk_replay_text_match_synthetic_selector_gap"]
    assert adjudications[0].detail["text_match"] == "TEXT_AFTER_CHILD_subparagraph_i"
    assert adjudications[0].detail["blocking"] is True
    assert adjudications[0].detail["strict_disposition"] == "block"


def test_executor_classifies_normalized_preimage_present_text_match_gap() -> None:
    adjudications: list[CompileAdjudication] = []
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
                    label="1",
                    text="The Data Protection Act 1998 c29 applies.",
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_normalized_preimage_present",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "1"),)),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="Data Protection Act 1998 (c. 29)", occurrence=0),
                replacement="UK GDPR",
            ),
            source=_source(),
        )
    )

    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_text_match_normalized_preimage_present_gap"
    assert adjudications[0].detail["source_shape"] == "normalized_preimage_present"
    assert adjudications[0].detail["blocking"] is True
    assert executor.statute.body.children[0].text == "The Data Protection Act 1998 c29 applies."


def test_executor_classifies_non_substantive_text_selector_gap() -> None:
    adjudications: list[CompileAdjudication] = []
    executor = UKReplayExecutor(_base_statute(), adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_non_substantive_text_selector_gap",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "1"),)),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text=".....", occurrence=0),
                replacement="replacement",
            ),
            source=_source(),
        )
    )

    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_text_match_non_substantive_selector_gap"
    assert adjudications[0].detail["blocking"] is True
    assert executor.statute.body.children[0].text == "Section one."


def test_executor_classifies_multi_fragment_text_selector_gap() -> None:
    adjudications: list[CompileAdjudication] = []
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
                    label="1",
                    text="The first phrase remains, and the second phrase remains too.",
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_multi_fragment_text_selector_gap",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "1"),)),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.DELETE,
                selector=TextSelector(
                    match_text="first phrase”, “second phrase",
                    occurrence=0,
                ),
            ),
            source=_source(),
        )
    )

    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_text_match_multi_fragment_selector_gap"
    assert adjudications[0].detail["source_shape"] == "multi_fragment_text_selector"
    assert adjudications[0].detail["blocking"] is True
    assert executor.statute.body.children[0].text == (
        "The first phrase remains, and the second phrase remains too."
    )


def test_executor_classifies_citation_tail_surface_gap() -> None:
    adjudications: list[CompileAdjudication] = []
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
                    label="1",
                    text=(
                        "This is construed in accordance with section 2(28) of "
                        "the Regulation of Care (Scotland) Act, of a person who cares."
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_citation_tail_surface_gap",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "1"),)),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(
                    match_text="section 2(28) of the Regulation of Care (Scotland) Act 2001",
                    occurrence=0,
                ),
                replacement="paragraph 20 of schedule 12",
            ),
            source=_source(),
        )
    )

    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_text_match_citation_tail_surface_gap"
    assert adjudications[0].detail["source_shape"] == "citation_tail_surface_gap"
    assert adjudications[0].detail["blocking"] is True
    assert "Act," in executor.statute.body.children[0].text


def test_executor_classifies_valid_alphanumeric_section_gap_under_body_wrappers() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2002/3",
        title="Containerized Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.PART,
                    label="1",
                    text="",
                    children=(
                        IRNode(kind=IRNodeKind.SECTION, label="6B", text="Previous alpha section."),
                        IRNode(kind=IRNodeKind.SECTION, label="7", text="Next section."),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_repeal_absent_6c",
            sequence=1,
            action=StructuralAction.REPEAL,
            target=LegalAddress(path=(("section", "6C"),)),
            source=_source(),
        )
    )

    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_missing_sectionlike_range_gap"
    assert adjudications[0].detail["target"] == "section:6C"


def test_executor_classifies_absent_sibling_range_gap_separately_from_repeal() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2002/3",
        title="Sibling Range Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="10",
                    children=(
                        IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="First."),
                        IRNode(kind=IRNodeKind.SUBSECTION, label="3", text="Third."),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_absent_sibling_range_gap",
            sequence=1,
            action=StructuralAction.REPEAL,
            target=LegalAddress(path=(("section", "10"), ("subsection", "2"))),
            source=_source(),
        )
    )

    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_absent_sibling_range_gap"
    assert adjudications[0].detail["target"] == "section:10/subsection:2"
    assert [child.label for child in statute.body.children[0].children] == ["1", "3"]


def test_executor_preserves_direct_section_paragraph_descendant_target_shape() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="ukpga/2020/17",
        title="Direct Section Paragraph Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="399",
                    children=(
                        IRNode(
                            kind=IRNodeKind.PARAGRAPH,
                            label="c",
                            text="a sentence is required by one of the following provisions—",
                            children=(
                                IRNode(
                                    kind=IRNodeKind.SUBPARAGRAPH,
                                    label="ii",
                                    text="ii\n\nsection 312(2) minimum sentence.",
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_direct_section_paragraph_descendant_patch",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "399"), ("paragraph", "c"), ("subparagraph", "ii"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="312(2)", occurrence=0),
                replacement="312(2) or (2A)",
            ),
            source=_source(),
            witness_rule_id="uk_effect_direct_section_paragraph_target_normalized",
        )
    )

    subparagraph = executor.statute.body.children[0].children[0].children[0]
    assert subparagraph.text == "ii\n\nsection 312(2) or (2A) minimum sentence."
    assert adjudications == []


def test_executor_classifies_missing_schedule_range_gap_separately_from_repeal() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2002/3",
        title="Schedule Range Test Act",
        body=IRNode(kind=IRNodeKind.BODY, label=None, text="", children=()),
        supplements=(
            IRNode(kind=IRNodeKind.SCHEDULE, label="1", text="Schedule 1."),
            IRNode(kind=IRNodeKind.SCHEDULE, label="3", text="Schedule 3."),
        ),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_missing_schedule_range_gap",
            sequence=1,
            action=StructuralAction.REPEAL,
            target=LegalAddress(path=(("schedule", "2"),)),
            source=_source(),
        )
    )

    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_missing_schedule_range_gap"
    assert adjudications[0].detail["target"] == "@supplements schedule:2"
    assert [schedule.label for schedule in statute.supplements] == ["1", "3"]


def test_executor_classifies_missing_schedule_range_gap_for_text_patch() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2002/3",
        title="Schedule Range Test Act",
        body=IRNode(kind=IRNodeKind.BODY, label=None, text="", children=()),
        supplements=(
            IRNode(kind=IRNodeKind.SCHEDULE, label="1", text="Schedule 1."),
            IRNode(kind=IRNodeKind.SCHEDULE, label="3", text="Schedule 3."),
        ),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_missing_schedule_range_text_gap",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("schedule", "2"),)),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="old", occurrence=0),
                replacement="new",
            ),
            source=_source(),
        )
    )

    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_missing_schedule_range_gap"
    assert adjudications[0].detail["target"] == "@supplements schedule:2"


def test_executor_classifies_missing_schedule_branch_gap_separately_from_repeal() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2002/3",
        title="Schedule Branch Test Act",
        body=IRNode(kind=IRNodeKind.BODY, label=None, text="", children=()),
        supplements=(IRNode(kind=IRNodeKind.SCHEDULE, label="1", text="Schedule 1."),),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_missing_schedule_branch_gap",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("schedule", "2"), ("paragraph", "1"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="old", occurrence=0),
                replacement="new",
            ),
            source=_source(),
        )
    )

    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_missing_schedule_branch_gap"
    assert adjudications[0].detail["target"] == "@supplements schedule:2/paragraph:1"
    assert [schedule.label for schedule in statute.supplements] == ["1"]


def test_executor_classifies_missing_heading_carrier_for_text_patch() -> None:
    adjudications: list[CompileAdjudication] = []
    executor = UKReplayExecutor(_base_statute(), adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_missing_heading_carrier_text_gap",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "13"),), special=FacetKind.HEADING),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="Uniform", occurrence=0),
                replacement="Uniform and publication of images",
            ),
            source=_source(),
        )
    )

    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_heading_facet_target_gap"
    assert adjudications[0].detail["target"] == "section:13/heading"
    assert classify_uk_replay_adjudication_bucket(adjudications[0].kind) == "source_shape"


def test_executor_records_unsupported_action() -> None:
    adjudications: list[CompileAdjudication] = []
    executor = UKReplayExecutor(_base_statute(), adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_renumber_unsupported",
            sequence=1,
            action=StructuralAction.RENUMBER,
            target=LegalAddress(path=(("section", "1"),)),
            source=_source(),
        )
    )

    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_unsupported_action"
    assert adjudications[0].detail["action"] == "renumber"
    assert adjudications[0].detail["rule_id"] == "uk_replay_unsupported_action"
    assert adjudications[0].detail["phase"] == "replay"
    assert adjudications[0].detail["family"] == "unsupported_or_unresolved_action"
    assert adjudications[0].detail["blocking"] is True
    assert adjudications[0].detail["strict_disposition"] == "block"
    assert adjudications[0].detail["quirks_disposition"] == "record"
    assert adjudications[0].op_id == "uk_test_renumber_unsupported"


def test_executor_conserves_unlowered_move_as_typed_unsupported_action() -> None:
    before = _base_statute()
    adjudications: list[CompileAdjudication] = []
    executor = UKReplayExecutor(before, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_move_unlowered",
            sequence=1,
            action=StructuralAction.MOVE,
            target=LegalAddress(path=(("section", "1"),)),
            destination=LegalAddress(path=(("section", "2"),)),
            source=_source(),
        )
    )

    assert executor.statute == before
    assert len(adjudications) == 1
    adjudication = adjudications[0]
    assert adjudication.kind == "uk_replay_unsupported_action"
    assert adjudication.detail["action"] == "move"
    assert adjudication.detail["reason_code"] == "uk_move_relocation_unlowered"
    assert adjudication.detail["destination"] == "section:2"


def test_executor_classifies_missing_source_for_supported_descendant_renumber() -> None:
    adjudications: list[CompileAdjudication] = []
    executor = UKReplayExecutor(_base_statute(), adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_renumber_missing_source",
            sequence=1,
            action=StructuralAction.RENUMBER,
            target=LegalAddress(path=(("section", "676af"),)),
            destination=LegalAddress(path=(("section", "676af"), ("subsection", "1"))),
            source=_source(),
            witness_rule_id="uk_effect_metadata_renumber_lowered",
        )
    )

    assert len(adjudications) == 1
    adjudication = adjudications[0]
    assert adjudication.kind == "uk_replay_missing_source_target_gap"
    assert adjudication.detail["action"] == "renumber"
    assert adjudication.detail["target"] == "section:676af"
    assert adjudication.detail["destination"] == "section:676af/subsection:1"
    assert adjudication.detail["reason_code"] == "renumber_source_target_absent"
    assert adjudication.detail["family"] == "source_shape_gap"
    assert classify_uk_replay_adjudication_bucket(adjudication.kind) == "source_shape"


def test_executor_preserves_ordinal_destination_identity_in_renumber_gap() -> None:
    """A renumber gap keeps destination occurrence evidence losslessly."""

    destination = LegalAddress(
        path=(
            ("section", "676af"),
            ("subsection", "1"),
        ),
        ordinals=((0, 2),),
        root="body",
    )
    adjudications: list[CompileAdjudication] = []
    executor = UKReplayExecutor(_base_statute(), adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_renumber_ordinal_destination_gap",
            sequence=1,
            action=StructuralAction.RENUMBER,
            target=LegalAddress(path=(("section", "676af"),), root="body"),
            destination=destination,
            source=_source(),
            witness_rule_id="uk_effect_metadata_renumber_lowered",
        )
    )

    assert len(adjudications) == 1
    adjudication = adjudications[0]
    assert adjudication.kind == "uk_replay_missing_source_target_gap"
    assert adjudication.detail["destination"] == legal_address_identity_token(destination)


def test_executor_classifies_existing_destination_for_supported_sibling_renumber() -> None:
    statute = IRStatute(
        statute_id="ukpga/2010/15",
        title="Test Act",
        body=IRNode(kind=IRNodeKind.BODY),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="26",
                attrs={"eId": "schedule-26"},
                children=(
                    IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label="5",
                        text="5 Source paragraph.",
                        attrs={"eId": "schedule-26-paragraph-5"},
                    ),
                    IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label="15",
                        text="15 Destination already present.",
                        attrs={"eId": "schedule-26-paragraph-15"},
                    ),
                ),
            ),
        ),
    )
    adjudications: list[CompileAdjudication] = []
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_renumber_destination_exists",
            sequence=1,
            action=StructuralAction.RENUMBER,
            target=LegalAddress(path=(("schedule", "26"), ("paragraph", "5"))),
            destination=LegalAddress(path=(("schedule", "26"), ("paragraph", "15"))),
            source=_source(),
            witness_rule_id="uk_effect_metadata_sibling_renumber_lowered",
        )
    )

    assert len(adjudications) == 1
    adjudication = adjudications[0]
    assert adjudication.kind == "uk_replay_existing_target_conflict_gap"
    assert adjudication.detail["action"] == "renumber"
    assert adjudication.detail["target"] == "@supplements schedule:26/paragraph:5"
    assert adjudication.detail["destination"] == "@supplements schedule:26/paragraph:15"
    assert adjudication.detail["reason_code"] == "renumber_destination_target_present"
    assert adjudication.detail["family"] == "source_shape_gap"
    assert classify_uk_replay_adjudication_bucket(adjudication.kind) == "source_shape"
    assert [child.label for child in executor.statute.supplements[0].children] == ["5", "15"]


def test_executor_guards_sibling_renumber_collision_after_destination_lookup_miss() -> None:
    statute = IRStatute(
        statute_id="ukpga/2000/1",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(kind=IRNodeKind.SECTION, label="9", text="Section 9."),
                IRNode(kind=IRNodeKind.SECTION, label="8", text="Section 8."),
            ),
        ),
    )
    adjudications: list[CompileAdjudication] = []
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)
    real_find_node_by_target = executor._find_node_by_target

    def fake_find_node_by_target(
        target: LegalAddress,
        *,
        allow_compound_subsection_alias: bool = False,
        allow_recursive_match: bool = True,
        target_resolution_op: LegalOperation | None = None,
    ) -> NodeLookupResult:
        if target.path == (("section", "8"),):
            return NodeLookupResult(None, None, None)
        return real_find_node_by_target(
            target,
            allow_compound_subsection_alias=allow_compound_subsection_alias,
            allow_recursive_match=allow_recursive_match,
            target_resolution_op=target_resolution_op,
        )

    cast(Any, executor)._find_node_by_target = fake_find_node_by_target

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_renumber_destination_collision",
            sequence=1,
            action=StructuralAction.RENUMBER,
            target=LegalAddress(path=(("section", "9"),)),
            destination=LegalAddress(path=(("section", "8"),)),
            source=_source(),
            witness_rule_id="uk_effect_metadata_sibling_renumber_lowered",
        )
    )

    assert [child.label for child in executor.statute.body.children] == ["9", "8"]
    assert len(adjudications) == 1
    adjudication = adjudications[0]
    assert adjudication.kind == "uk_replay_existing_target_conflict_gap"
    assert adjudication.detail["reason_code"] == "renumber_destination_sibling_collision"
    assert adjudication.detail["family"] == "source_shape_gap"


def test_executor_applies_same_provision_descendant_renumber_then_text_patch() -> None:
    statute = IRStatute(
        statute_id="ukpga/2024/3",
        title="Test Act",
        body=IRNode(kind=IRNodeKind.BODY, children=()),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="9",
                text="",
                attrs={"eId": "schedule-9"},
                children=(
                    IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label="132",
                        text="132\n\nA rule relating to a member's entitlement to benefits.",
                        attrs={"eId": "schedule-9-paragraph-132"},
                    ),
                ),
            ),
        ),
    )
    adjudications: list[CompileAdjudication] = []
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_renumber_132",
            sequence=1,
            action=StructuralAction.RENUMBER,
            target=LegalAddress(path=(("schedule", "9"), ("paragraph", "132"))),
            destination=LegalAddress(
                path=(("schedule", "9"), ("paragraph", "132"), ("subparagraph", "1"))
            ),
            source=_source(),
            witness_rule_id="uk_effect_metadata_renumber_lowered",
        )
    )
    executor.apply_op(
        LegalOperation(
            op_id="uk_test_patch_132_1",
            sequence=2,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(
                path=(("schedule", "9"), ("paragraph", "132"), ("subparagraph", "1"))
            ),
            source=_source(),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="member's entitlement to", occurrence=0),
                replacement="member's entitlement to, or to the payment of,",
            ),
        )
    )

    paragraph = executor.statute.supplements[0].children[0]
    assert paragraph.kind is IRNodeKind.PARAGRAPH
    assert paragraph.label == "132"
    assert paragraph.text == ""
    assert len(paragraph.children) == 1
    subparagraph = paragraph.children[0]
    assert subparagraph.kind is IRNodeKind.SUBPARAGRAPH
    assert subparagraph.label == "1"
    assert subparagraph.attrs["eId"] == "schedule-9-paragraph-132-1"
    assert subparagraph.text == "1A rule relating to a member's entitlement to, or to the payment of, benefits."
    assert adjudications == []


def test_executor_applies_same_provision_descendant_renumber_with_existing_children() -> None:
    statute = IRStatute(
        statute_id="ukpga/2020/17",
        title="Test Act",
        body=IRNode(kind=IRNodeKind.BODY),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="26",
                attrs={"eId": "schedule-26"},
                children=(
                    IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label="12",
                        text="12 Existing paragraph opening words.",
                        attrs={"eId": "schedule-26-paragraph-12"},
                        children=(
                            IRNode(
                                kind=IRNodeKind.ITEM,
                                label="a",
                                text="a Existing item.",
                                attrs={"eId": "schedule-26-paragraph-12-a"},
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    adjudications: list[CompileAdjudication] = []
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_renumber_26_12",
            sequence=1,
            action=StructuralAction.RENUMBER,
            target=LegalAddress(path=(("schedule", "26"), ("paragraph", "12"))),
            destination=LegalAddress(
                path=(("schedule", "26"), ("paragraph", "12"), ("subparagraph", "1"))
            ),
            source=_source(),
            witness_rule_id="uk_effect_metadata_renumber_lowered",
        )
    )

    paragraph = executor.statute.supplements[0].children[0]
    assert paragraph.label == "12"
    assert paragraph.text == ""
    assert len(paragraph.children) == 1
    subparagraph = paragraph.children[0]
    assert subparagraph.kind is IRNodeKind.SUBPARAGRAPH
    assert subparagraph.label == "1"
    assert subparagraph.attrs["eId"] == "schedule-26-paragraph-12-1"
    assert subparagraph.children[0].label == "a"
    assert adjudications == []


def test_executor_descendant_renumber_ignores_recursive_item_label_collision() -> None:
    statute = IRStatute(
        statute_id="ukpga/2020/17",
        title="Test Act",
        body=IRNode(kind=IRNodeKind.BODY),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="26",
                attrs={"eId": "schedule-26"},
                children=(
                    IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label="12",
                        text="In section 218A (life sentence for second listed offence)—",
                        attrs={"eId": "schedule-26-paragraph-12"},
                        children=(
                            IRNode(
                                kind=IRNodeKind.ITEM,
                                label="c",
                                text="c Existing item.",
                                attrs={"eId": "schedule-26-paragraph-12-c"},
                                children=(
                                    IRNode(
                                        kind=IRNodeKind.ITEM,
                                        label="i",
                                        text="i Existing nested item.",
                                        attrs={"eId": "schedule-26-paragraph-12-c-i"},
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    adjudications: list[CompileAdjudication] = []
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_renumber_26_12_recursive_collision",
            sequence=1,
            action=StructuralAction.RENUMBER,
            target=LegalAddress(path=(("schedule", "26"), ("paragraph", "12"))),
            destination=LegalAddress(
                path=(("schedule", "26"), ("paragraph", "12"), ("subparagraph", "1"))
            ),
            source=_source(),
            witness_rule_id="uk_effect_metadata_renumber_lowered",
        )
    )

    paragraph = executor.statute.supplements[0].children[0]
    assert paragraph.label == "12"
    assert paragraph.text == ""
    assert len(paragraph.children) == 1
    subparagraph = paragraph.children[0]
    assert subparagraph.kind is IRNodeKind.SUBPARAGRAPH
    assert subparagraph.label == "1"
    assert subparagraph.attrs["eId"] == "schedule-26-paragraph-12-1"
    assert subparagraph.children[0].label == "c"
    assert subparagraph.children[0].children[0].label == "i"
    assert adjudications == []


def test_executor_applies_same_parent_sibling_renumber_after_repeal() -> None:
    statute = IRStatute(
        statute_id="asc/2024/6",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="16",
                    attrs={"eId": "section-16"},
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="8",
                            text="8 Old subsection.",
                            attrs={"eId": "section-16-8"},
                        ),
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="9",
                            text="9 Later subsection.",
                            attrs={"eId": "section-16-9"},
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    adjudications: list[CompileAdjudication] = []
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_repeal_16_8",
            sequence=1,
            action=StructuralAction.REPEAL,
            target=LegalAddress(path=(("section", "16"), ("subsection", "8"))),
            source=_source(),
        )
    )
    executor.apply_op(
        LegalOperation(
            op_id="uk_test_renumber_16_9_to_16_8",
            sequence=2,
            action=StructuralAction.RENUMBER,
            target=LegalAddress(path=(("section", "16"), ("subsection", "9"))),
            destination=LegalAddress(path=(("section", "16"), ("subsection", "8"))),
            source=_source(),
            witness_rule_id="uk_effect_metadata_sibling_renumber_lowered",
        )
    )

    section = executor.statute.body.children[0]
    assert [(child.label, child.text, child.attrs["eId"]) for child in section.children] == [
        ("8", "8Later subsection.", "section-16-8")
    ]
    assert adjudications == []


def test_executor_records_payload_mismatch() -> None:
    adjudications: list[CompileAdjudication] = []
    executor = UKReplayExecutor(_base_statute(), adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_insert_payload_mismatch",
            sequence=1,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("section", "9"), ("subsection", "1"))),
            payload=IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="Inserted subsection."),
            source=_source(),
        )
    )

    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_missing_root_parent_shape_gap"
    assert adjudications[0].detail["target"] == "section:9/subsection:1"


def test_executor_records_missing_parent_grandparent_present_gap() -> None:
    adjudications: list[CompileAdjudication] = []
    executor = UKReplayExecutor(_base_statute(), adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_missing_parent_grandparent_present",
            sequence=1,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("section", "1"), ("subsection", "9"), ("paragraph", "a"))),
            payload=IRNode(kind=IRNodeKind.PARAGRAPH, label="a", text="Inserted paragraph."),
            source=_source(),
        )
    )

    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_missing_parent_grandparent_present_gap"
    assert adjudications[0].detail["target"] == "section:1/subsection:9/paragraph:a"
    assert executor.statute.body.children[0].text == "Section one."


def test_repeal_ignores_coarse_eid_candidate_when_leaf_target_differs() -> None:
    statute = IRStatute(
        statute_id="ukpga/2020/17",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="265",
                    attrs={"eId": "section-265"},
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="1",
                            attrs={"eId": "section-265-1"},
                            children=(
                                IRNode(
                                    kind=IRNodeKind.PARAGRAPH,
                                    label="b",
                                    text="the offender-",
                                    attrs={"eId": "section-265-1-b"},
                                    children=(
                                        IRNode(
                                            kind=IRNodeKind.SUBPARAGRAPH,
                                            label="i",
                                            text="was aged 18 or over, and",
                                            attrs={"eId": "section-265-1-b-i"},
                                        ),
                                        IRNode(
                                            kind=IRNodeKind.SUBPARAGRAPH,
                                            label="ii",
                                            text="is aged under 21.",
                                            attrs={"eId": "section-265-1-b-ii"},
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=[])

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_repeal_subparagraph_i_not_paragraph_b",
            sequence=1,
            action=StructuralAction.REPEAL,
            target=LegalAddress(
                path=(
                    ("section", "265"),
                    ("subsection", "1"),
                    ("paragraph", "b"),
                    ("subparagraph", "i"),
                )
            ),
            source=_source(),
        )
    )

    paragraph_b = executor.statute.body.children[0].children[0].children[0]
    assert paragraph_b.kind == IRNodeKind.PARAGRAPH
    assert paragraph_b.label == "b"
    assert [(child.kind, child.label, child.text) for child in paragraph_b.children] == [
        (IRNodeKind.SUBPARAGRAPH, "ii", "is aged under 21.")
    ]


def test_executor_records_payload_missing() -> None:
    adjudications: list[CompileAdjudication] = []
    executor = UKReplayExecutor(_base_statute(), adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_insert_payload_missing",
            sequence=1,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("section", "1"), ("subsection", "2"))),
            source=_source(),
        )
    )

    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_payload_missing"
    assert adjudications[0].detail["action"] == "insert"
    assert adjudications[0].detail["target"] == "section:1/subsection:2"
    assert adjudications[0].detail["blocking"] is True
    assert adjudications[0].detail["strict_disposition"] == "block"
    assert adjudications[0].detail["quirks_disposition"] == "record"


def test_executor_records_replace_payload_missing() -> None:
    adjudications: list[CompileAdjudication] = []
    executor = UKReplayExecutor(_base_statute(), adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_replace_payload_missing",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "1"),)),
            source=_source(),
        )
    )

    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_payload_missing"
    assert adjudications[0].detail["action"] == "replace"
    assert adjudications[0].detail["target"] == "section:1"
    assert adjudications[0].detail["blocking"] is True
    assert adjudications[0].detail["strict_disposition"] == "block"
    assert adjudications[0].detail["quirks_disposition"] == "record"


def test_executor_records_existing_target_conflict_gap() -> None:
    adjudications: list[CompileAdjudication] = []
    executor = UKReplayExecutor(_base_statute(), adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_insert_duplicate_section",
            sequence=1,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("section", "1"),)),
            payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="Duplicate section."),
            source=_source(),
        )
    )

    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_existing_target_conflict_gap"
    assert adjudications[0].detail["target"] == "section:1"
    assert adjudications[0].detail["blocking"] is True
    assert adjudications[0].detail["strict_disposition"] == "block"
    assert adjudications[0].detail["quirks_disposition"] == "record"
    assert adjudications[0].detail["existing_text_preview"] == "section one"
    assert adjudications[0].detail["payload_text_preview"] == "duplicate section"


def test_executor_insert_target_lookup_does_not_hijack_nested_roman_item() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="ukpga/2020/17",
        title="Test Act",
        body=IRNode(kind=IRNodeKind.BODY, label=None, text="", children=()),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="26",
                children=(
                    IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label="12",
                        children=(
                            IRNode(
                                kind=IRNodeKind.SUBPARAGRAPH,
                                label="1",
                                children=(
                                    IRNode(
                                        kind=IRNodeKind.ITEM,
                                        label="c",
                                        children=(
                                            IRNode(kind=IRNodeKind.ITEM, label="i", text="first nested item"),
                                            IRNode(kind=IRNodeKind.ITEM, label="ii", text="second nested item"),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_insert_subparagraph_without_nested_roman_hijack",
            sequence=1,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("schedule", "26"), ("paragraph", "12"), ("subparagraph", "2"))),
            payload=IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="2", text="Inserted subparagraph."),
            source=_source(),
        )
    )

    paragraph = executor.statute.supplements[0].children[0]
    assert [(child.kind, child.label, child.text) for child in paragraph.children] == [
        (IRNodeKind.SUBPARAGRAPH, "1", ""),
        (IRNodeKind.SUBPARAGRAPH, "2", "Inserted subparagraph."),
    ]
    nested_item = paragraph.children[0].children[0].children[1]
    assert (nested_item.kind, nested_item.label, nested_item.text) == (
        IRNodeKind.ITEM,
        "ii",
        "second nested item",
    )
    assert [row.kind for row in adjudications] == []


def test_executor_records_existing_target_already_materialized() -> None:
    adjudications: list[CompileAdjudication] = []
    executor = UKReplayExecutor(_base_statute(), adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_insert_already_materialized_section",
            sequence=1,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("section", "1"),)),
            payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="Section one."),
            source=_source(),
        )
    )

    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_existing_target_already_materialized"
    assert adjudications[0].detail["target"] == "section:1"
    assert adjudications[0].detail["blocking"] is False
    assert adjudications[0].detail["strict_disposition"] == "record"
    assert adjudications[0].detail["quirks_disposition"] == "record"


def test_executor_records_crossheading_insert_target_gap() -> None:
    statute = IRStatute(
        statute_id="asp/2003/13",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            children=(IRNode(kind=IRNodeKind.CROSSHEADING, label=None, text="Existing crossheading"),),
        ),
        supplements=(),
    )
    adjudications: list[CompileAdjudication] = []
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_insert_unanchored_crossheading",
            sequence=1,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("crossheading", ""),)),
            payload=IRNode(kind=IRNodeKind.CROSSHEADING, label=None, text="New crossheading"),
            source=_source(),
        )
    )

    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_crossheading_target_gap"
    assert adjudications[0].detail["target"] == "crossheading:"
    assert adjudications[0].detail["blocking"] is True
    assert adjudications[0].detail["strict_disposition"] == "block"


def test_replay_uk_ops_collects_adjudications() -> None:
    adjudications: list[CompileAdjudication] = []
    op = LegalOperation(
        op_id="uk_test_replay_api_collects",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "9"),)),
        payload=IRNode(kind=IRNodeKind.SUBSECTION, label="a", text="Missing replacement"),
        source=_source(),
    )

    replay_uk_ops(_base_statute(), [op], adjudications_out=adjudications)

    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_replace_payload_target_leaf_mismatch_gap"
    assert adjudications[0].op_id == "uk_test_replay_api_collects"


def test_executor_records_alpha_subsection_under_numeric_subsections_as_malformed() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2001/2",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="48",
                    text="",
                    attrs={"eId": "section-48"},
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="1",
                            text="local transport authority means the authority",
                            attrs={"eId": "section-48-1"},
                        ),
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="2",
                            text="Other definitions",
                            attrs={"eId": "section-48-2"},
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_text_replace_alpha_subsection_malformed",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "48"), ("subsection", "a"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="authority", occurrence=0),
                replacement="authority (i)",
            ),
            source=_source(),
            provenance_tags=("original_ref: subsection (1)(a)",),
        )
    )

    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_subsection_descendant_target_collapse_gap"
    assert adjudications[0].detail["target"] == "section:48/subsection:a"
    assert statute.body.children[0].children[0].text == "local transport authority means the authority"


def test_executor_records_placeholder_label_malformed_target_gap() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="ukpga/2000/1",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="1",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="1",
                            children=(IRNode(kind=IRNodeKind.PARAGRAPH, label="a", text="Existing paragraph."),),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_placeholder_label_malformed",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "1"), ("subsection", "1"), ("paragraph", "[inserted]"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="Section", occurrence=0),
                replacement="Updated",
            ),
            source=_source(),
        )
    )

    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_malformed_target_placeholder_label_gap"
    assert adjudications[0].detail["target"] == "section:1/subsection:1/paragraph:[inserted]"
    assert statute.body.children[0].children[0].children[0].text == "Existing paragraph."


def test_executor_records_note_or_crossheading_malformed_target_gap() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="ukpga/2000/1",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="1",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="1",
                            children=(IRNode(kind=IRNodeKind.PARAGRAPH, label="a", text="Existing paragraph."),),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_note_label_malformed",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "1"), ("subsection", "1"), ("paragraph", "note"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="Section", occurrence=0),
                replacement="Updated",
            ),
            source=_source(),
        )
    )

    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_malformed_target_note_or_crossheading_gap"
    assert adjudications[0].detail["target"] == "section:1/subsection:1/paragraph:note"


def test_executor_records_granularity_collapse_malformed_target_gap() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2001/2",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="48",
                    children=(
                        IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="Numeric subsection."),
                        IRNode(kind=IRNodeKind.SUBSECTION, label="2", text="Second subsection."),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_granularity_collapse_malformed",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "48"), ("subsection", "a"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="Numeric", occurrence=0),
                replacement="Updated",
            ),
            source=_source(),
        )
    )

    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_malformed_target_granularity_collapse_gap"
    assert adjudications[0].detail["target"] == "section:48/subsection:a"
    assert statute.body.children[0].children[0].text == "Numeric subsection."


def test_executor_records_sectionlike_label_malformed_target_gap() -> None:
    adjudications: list[CompileAdjudication] = []
    executor = UKReplayExecutor(_base_statute(), adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_sectionlike_label_malformed",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "and"),)),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="Section", occurrence=0),
                replacement="Updated",
            ),
            source=_source(),
        )
    )

    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_malformed_target_sectionlike_label_gap"
    assert adjudications[0].detail["target"] == "section:and"


def test_executor_records_nested_sectionlike_label_malformed_before_missing_parent() -> None:
    adjudications: list[CompileAdjudication] = []
    executor = UKReplayExecutor(_base_statute(), adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_nested_sectionlike_label_malformed",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "appt"), ("subsection", "day"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="appointed day", occurrence=0),
                replacement="replacement",
            ),
            source=_source(),
        )
    )

    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_malformed_target_sectionlike_label_gap"
    assert adjudications[0].detail["target"] == "section:appt/subsection:day"


def test_executor_records_schedule_root_label_malformed_target_gap() -> None:
    adjudications: list[CompileAdjudication] = []
    executor = UKReplayExecutor(_base_statute(), adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_schedule_root_label_malformed",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("schedule", ""),)),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="Schedule", occurrence=0),
                replacement="Updated",
            ),
            source=_source(),
        )
    )

    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_malformed_target_schedule_root_label_gap"
    assert adjudications[0].detail["target"] == "@supplements schedule:"


def test_executor_records_schedule_partition_target_gap() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2002/11",
        title="Test Act",
        body=IRNode(kind=IRNodeKind.BODY, label=None, text="", children=()),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="2",
                attrs={"eId": "schedule-2"},
                children=(
                    IRNode(
                        kind=IRNodeKind.PART,
                        label="2",
                        attrs={"eId": "schedule-2-part-2"},
                        children=(
                            IRNode(
                                kind=IRNodeKind.PARAGRAPH,
                                label="79",
                                text="Partitioned paragraph.",
                                attrs={"eId": "schedule-2-part-2-paragraph-79"},
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_schedule_partition_target_gap",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("schedule", "2"), ("paragraph", "80"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="Partitioned", occurrence=0),
                replacement="Changed",
            ),
            source=_source(),
        )
    )

    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_schedule_partition_part_target_gap"
    assert adjudications[0].detail["target"] == "@supplements schedule:2/paragraph:80"
    assert statute.supplements[0].children[0].children[0].text == "Partitioned paragraph."


def test_executor_records_schedule_paragraph_carrier_gap() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2010/11",
        title="Test Act",
        body=IRNode(kind=IRNodeKind.BODY, label=None, text="", children=()),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="1",
                attrs={"eId": "schedule-1"},
                children=(
                    IRNode(
                        kind=IRNodeKind.P1GROUP,
                        label="1",
                        attrs={"eId": "schedule-1-paragraph-1"},
                        children=(),
                    ),
                ),
            ),
        ),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_schedule_paragraph_carrier_gap",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("schedule", "1"), ("paragraph", "1"), ("subparagraph", "3A"))),
            payload=IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="3A", text="New subparagraph."),
            source=_source(),
        )
    )

    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_schedule_p1group_wrapper_carrier_gap"
    assert adjudications[0].detail["target"] == "@supplements schedule:1/paragraph:1/subparagraph:3A"


def test_executor_resolves_unlabeled_schedule_p1group_single_paragraph_child() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2010/11",
        title="Test Act",
        body=IRNode(kind=IRNodeKind.BODY, label=None, text="", children=()),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="1",
                children=(
                    IRNode(kind=IRNodeKind.P1GROUP, label=None, children=()),
                    IRNode(kind=IRNodeKind.P1GROUP, label=None, children=()),
                    IRNode(kind=IRNodeKind.P1GROUP, label=None, children=()),
                    IRNode(
                        kind=IRNodeKind.P1GROUP,
                        label=None,
                        children=(
                            IRNode(
                                kind=IRNodeKind.PARAGRAPH,
                                label="4",
                                text="4 Existing paragraph.",
                                children=(
                                    IRNode(
                                        kind=IRNodeKind.SUBPARAGRAPH,
                                        label="2B",
                                        text="Old subparagraph.",
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_schedule_p1group_wrapper_resolved",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("schedule", "1"), ("paragraph", "4"), ("subparagraph", "2B"))),
            payload=IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="2B", text="New subparagraph."),
            source=_source(),
        )
    )

    paragraph = executor.statute.supplements[0].children[3].children[0]
    assert paragraph.children[0].text == "New subparagraph."
    assert [adjudication.kind for adjudication in adjudications] == [
        "uk_replay_schedule_p1group_paragraph_wrapper_resolved",
        "uk_replay_target_physical_path_bound",
    ]
    assert adjudications[0].detail["blocking"] is False
    assert adjudications[0].detail["strict_disposition"] == "record"
    assert adjudications[0].detail["quirks_disposition"] == "apply"
    assert adjudications[0].detail["family"] == "target_resolution_recovery"
    target_resolution = adjudications[0].detail["target_resolution"]
    assert target_resolution["target_resolution_status"] == "recovered"
    assert target_resolution["source_target"] == "@supplements schedule:1/paragraph:4/subparagraph:2B"
    assert target_resolution["selected_target"] == "@supplements schedule:1/paragraph:4/subparagraph:2B"
    assert target_resolution["scope_confidence"] == "explicit_source_with_context"
    assert target_resolution["target_candidates"][0]["wrapper_kind"] == "p1group"


def test_executor_binds_direct_schedule_p1group_text_target_carrier() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2010/11",
        title="Test Act",
        body=IRNode(kind=IRNodeKind.BODY, children=()),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="SCHEDULE 1",
                children=(
                    IRNode(
                        kind=IRNodeKind.P1GROUP,
                        label=None,
                        children=(
                            IRNode(
                                kind=IRNodeKind.PARAGRAPH,
                                label="4",
                                attrs={"eId": "schedule-1-paragraph-4"},
                                children=(
                                    IRNode(
                                        kind=IRNodeKind.ITEM,
                                        label="b",
                                        text="Old item text.",
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    op = LegalOperation(
        op_id="uk_test_schedule_p1group_text_carrier_bound",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(
            path=(("schedule", "1"), ("paragraph", "4"), ("item", "b")),
            root="supplements",
        ),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="Old item text."),
            replacement="New item text.",
        ),
        source=_source(),
    )

    replayed = replay_uk_ops(statute, [op], adjudications_out=adjudications)

    item = replayed.supplements[0].children[0].children[0].children[0]
    assert item.text == "New item text."
    bound = [
        adjudication
        for adjudication in adjudications
        if adjudication.kind == "uk_replay_target_physical_path_bound"
    ]
    assert len(bound) == 1
    assert bound[0].detail["source_shape"] == (
        "explicit_target_schedule_p1group_wrapper"
    )
    assert bound[0].detail["declared_boundary_path"].endswith(
        "schedule:SCHEDULE 1/p1group:/paragraph:4/item:b"
    )
    assert not any(
        adjudication.kind == "uk_replay_mutation_boundary_per_op_violation_observed"
        for adjudication in adjudications
    )


def test_executor_binds_direct_schedule_p1group_insert_parent_carrier() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2010/11",
        title="Test Act",
        body=IRNode(kind=IRNodeKind.BODY, children=()),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="SCHEDULE 1",
                children=(
                    IRNode(
                        kind=IRNodeKind.P1GROUP,
                        label=None,
                        children=(
                            IRNode(
                                kind=IRNodeKind.PARAGRAPH,
                                label="4",
                                attrs={"eId": "schedule-1-paragraph-4"},
                                children=(
                                    IRNode(
                                        kind=IRNodeKind.ITEM,
                                        label="b",
                                        text="Existing item.",
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    op = LegalOperation(
        op_id="uk_test_schedule_p1group_insert_parent_bound",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(
            path=(("schedule", "1"), ("paragraph", "4"), ("item", "c")),
            root="supplements",
        ),
        payload=IRNode(kind=IRNodeKind.ITEM, label="c", text="Inserted item."),
        source=_source(),
    )

    replayed = replay_uk_ops(statute, [op], adjudications_out=adjudications)

    items = replayed.supplements[0].children[0].children[0].children
    assert [item.label for item in items] == ["b", "c"]
    assert [item.text for item in items] == ["Existing item.", "Inserted item."]
    bound = [
        adjudication
        for adjudication in adjudications
        if adjudication.kind == "uk_replay_target_physical_path_bound"
    ]
    assert len(bound) == 1
    assert bound[0].detail["source_shape"] == (
        "explicit_insert_parent_schedule_p1group_wrapper"
    )
    assert bound[0].detail["declared_boundary_path"].endswith(
        "schedule:SCHEDULE 1/p1group:/paragraph:4"
    )
    assert not any(
        adjudication.kind == "uk_replay_mutation_boundary_per_op_violation_observed"
        for adjudication in adjudications
    )


def test_executor_binds_schedule_part_p1group_storage_parent_for_repeal() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2010/11",
        title="Test Act",
        body=IRNode(kind=IRNodeKind.BODY, children=()),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="SCHEDULE 1",
                children=(
                    IRNode(
                        kind=IRNodeKind.PART,
                        label="PART 1",
                        children=(
                            IRNode(
                                kind=IRNodeKind.P1GROUP,
                                label=None,
                                children=(
                                    IRNode(
                                        kind=IRNodeKind.PARAGRAPH,
                                        label="4",
                                        text="4 Existing paragraph.",
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    op = LegalOperation(
        op_id="uk_test_schedule_part_p1group_repeal_storage_parent",
        sequence=1,
        action=StructuralAction.REPEAL,
        target=LegalAddress(
            path=(("schedule", "1"), ("paragraph", "4")),
            root="supplements",
        ),
        source=_source(),
    )

    replayed = replay_uk_ops(statute, [op], adjudications_out=adjudications)

    p1group = replayed.supplements[0].children[0].children[0]
    assert p1group.children == ()
    bound = [
        adjudication
        for adjudication in adjudications
        if adjudication.kind == "uk_replay_target_physical_path_bound"
    ]
    assert len(bound) == 1
    assert bound[0].detail["source_shape"] == (
        "explicit_target_schedule_part_p1group_storage_parent"
    )
    assert bound[0].detail["declared_boundary_path"].endswith(
        "schedule:SCHEDULE 1/part:PART 1"
    )
    assert not any(
        adjudication.kind == "uk_replay_mutation_boundary_per_op_violation_observed"
        for adjudication in adjudications
    )


def test_executor_binds_schedule_part_p1group_storage_parent_for_insert() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2010/11",
        title="Test Act",
        body=IRNode(kind=IRNodeKind.BODY, children=()),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="SCHEDULE 1",
                children=(
                    IRNode(
                        kind=IRNodeKind.PART,
                        label="PART 1",
                        children=(
                            IRNode(
                                kind=IRNodeKind.P1GROUP,
                                label=None,
                                children=(
                                    IRNode(
                                        kind=IRNodeKind.PARAGRAPH,
                                        label="4",
                                        attrs={"eId": "schedule-1-paragraph-4"},
                                        text="4 Existing paragraph.",
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    target = LegalAddress(
        path=(("schedule", "1"), ("paragraph", "4A")),
        root="supplements",
    )
    op = LegalOperation(
        op_id="uk_test_schedule_part_p1group_insert_storage_parent",
        sequence=1,
        action=StructuralAction.INSERT,
        target=target,
        payload=IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="4A",
            text="4A Inserted paragraph.",
            attrs=_insertion_anchor_witness_attrs(
                preceding_eid="schedule-1-paragraph-4",
                target=target,
            ),
        ),
        source=_source(),
    )

    replayed = replay_uk_ops(statute, [op], adjudications_out=adjudications)

    paragraphs = replayed.supplements[0].children[0].children[0].children
    assert [paragraph.label for paragraph in paragraphs] == ["4", "4A"]
    bound = [
        adjudication
        for adjudication in adjudications
        if adjudication.kind == "uk_replay_target_physical_path_bound"
    ]
    assert len(bound) == 1
    assert bound[0].detail["source_shape"] == (
        "explicit_insert_parent_schedule_part_p1group_storage_parent"
    )
    assert bound[0].detail["declared_boundary_path"].endswith(
        "schedule:SCHEDULE 1/part:PART 1"
    )
    assert not any(
        adjudication.kind == "uk_replay_mutation_boundary_per_op_violation_observed"
        for adjudication in adjudications
    )


def test_schedule_part_p1group_storage_helper_rejects_wrong_shape() -> None:
    from lawvm.uk_legislation.replay_target_lookup import (
        uk_schedule_part_p1group_wrapper_path_matches_target,
    )

    target = LegalAddress(
        path=(("schedule", "1"), ("paragraph", "4")),
        root="supplements",
    )
    assert uk_schedule_part_p1group_wrapper_path_matches_target(
        (
            ("schedule", "SCHEDULE 1"),
            ("part", "PART 1"),
            ("p1group", ""),
            ("paragraph", "4"),
        ),
        target,
    )
    assert not uk_schedule_part_p1group_wrapper_path_matches_target(
        (
            ("schedule", "SCHEDULE 1"),
            ("part", "PART 1"),
            ("p1group", "named"),
            ("paragraph", "4"),
        ),
        target,
    )
    assert not uk_schedule_part_p1group_wrapper_path_matches_target(
        (
            ("schedule", "SCHEDULE 1"),
            ("part", "PART 1"),
            ("p1group", ""),
            ("paragraph", "5"),
        ),
        target,
    )


def _body_pgroup_storage_statute() -> IRStatute:
    return IRStatute(
        statute_id="ukpga/2020/17",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.PART,
                    label="PART 1",
                    children=(
                        IRNode(
                            kind=IRNodeKind.CHAPTER,
                            label="CHAPTER 1",
                            children=(
                                IRNode(
                                    kind=IRNodeKind.CROSSHEADING,
                                    label=None,
                                    children=(
                                        IRNode(
                                            kind=IRNodeKind.P1GROUP,
                                            label=None,
                                            children=(
                                                IRNode(
                                                    kind=IRNodeKind.SECTION,
                                                    label="61",
                                                    children=(
                                                        IRNode(
                                                            kind=IRNodeKind.PGROUP,
                                                            label=None,
                                                            children=(
                                                                IRNode(
                                                                    kind=IRNodeKind.SUBSECTION,
                                                                    label="7",
                                                                    attrs={"eId": "section-61-7"},
                                                                    text="(7) Existing subsection.",
                                                                ),
                                                                IRNode(
                                                                    kind=IRNodeKind.SUBSECTION,
                                                                    label="8",
                                                                    text="(8) Retained subsection.",
                                                                ),
                                                            ),
                                                        ),
                                                    ),
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )


def test_executor_binds_body_pgroup_section_storage_parent_for_repeal() -> None:
    adjudications: list[CompileAdjudication] = []
    op = LegalOperation(
        op_id="uk_test_body_pgroup_section_repeal_storage_parent",
        sequence=1,
        action=StructuralAction.REPEAL,
        target=LegalAddress(
            path=(("section", "61"), ("subsection", "7")),
        ),
        source=_source(),
    )

    replayed = replay_uk_ops(
        _body_pgroup_storage_statute(),
        [op],
        adjudications_out=adjudications,
    )

    pgroup = replayed.body.children[0].children[0].children[0].children[0].children[0].children[0]
    assert [child.label for child in pgroup.children] == ["8"]
    bound = [
        adjudication
        for adjudication in adjudications
        if adjudication.kind == "uk_replay_target_physical_path_bound"
    ]
    assert len(bound) == 1
    assert bound[0].detail["source_shape"] == (
        "explicit_target_body_pgroup_storage_parent"
    )
    assert bound[0].detail["declared_boundary_path"].endswith(
        "part:PART 1/chapter:CHAPTER 1/crossheading:/p1group:/section:61"
    )
    assert not any(
        adjudication.kind == "uk_replay_mutation_boundary_per_op_violation_observed"
        for adjudication in adjudications
    )


def test_executor_binds_body_pgroup_section_storage_parent_for_insert() -> None:
    adjudications: list[CompileAdjudication] = []
    target = LegalAddress(
        path=(("section", "61"), ("subsection", "7A")),
    )
    op = LegalOperation(
        op_id="uk_test_body_pgroup_section_insert_storage_parent",
        sequence=1,
        action=StructuralAction.INSERT,
        target=target,
        payload=IRNode(
            kind=IRNodeKind.SUBSECTION,
            label="7A",
            text="(7A) Inserted subsection.",
            attrs=_insertion_anchor_witness_attrs(
                preceding_eid="section-61-7",
                target=target,
            ),
        ),
        source=_source(),
    )

    replayed = replay_uk_ops(
        _body_pgroup_storage_statute(),
        [op],
        adjudications_out=adjudications,
    )

    pgroup = replayed.body.children[0].children[0].children[0].children[0].children[0].children[0]
    assert [child.label for child in pgroup.children] == ["7", "7A", "8"]
    bound = [
        adjudication
        for adjudication in adjudications
        if adjudication.kind == "uk_replay_target_physical_path_bound"
    ]
    assert len(bound) == 1
    assert bound[0].detail["source_shape"] == (
        "explicit_insert_parent_body_pgroup_storage_parent"
    )
    assert bound[0].detail["declared_boundary_path"].endswith(
        "part:PART 1/chapter:CHAPTER 1/crossheading:/p1group:/section:61"
    )
    assert not any(
        adjudication.kind == "uk_replay_mutation_boundary_per_op_violation_observed"
        for adjudication in adjudications
    )


def test_body_pgroup_storage_helper_rejects_wrong_shape() -> None:
    from lawvm.uk_legislation.replay_target_lookup import (
        uk_body_pgroup_wrapper_path_matches_target,
    )

    target = LegalAddress(
        path=(("section", "61"), ("subsection", "7")),
    )
    assert uk_body_pgroup_wrapper_path_matches_target(
        (
            ("part", "PART 1"),
            ("chapter", "CHAPTER 1"),
            ("crossheading", ""),
            ("p1group", ""),
            ("section", "61"),
            ("pgroup", ""),
            ("subsection", "7"),
        ),
        target,
    )
    assert not uk_body_pgroup_wrapper_path_matches_target(
        (
            ("part", "PART 1"),
            ("chapter", "CHAPTER 1"),
            ("crossheading", ""),
            ("p1group", "named"),
            ("section", "61"),
            ("pgroup", ""),
            ("subsection", "7"),
        ),
        target,
    )
    assert not uk_body_pgroup_wrapper_path_matches_target(
        (
            ("part", "PART 1"),
            ("chapter", "CHAPTER 1"),
            ("crossheading", ""),
            ("p1group", ""),
            ("section", "61"),
            ("pgroup", ""),
            ("subsection", "8"),
        ),
        target,
    )
    assert not uk_body_pgroup_wrapper_path_matches_target(
        (
            ("part", "PART 1"),
            ("chapter", "CHAPTER 1"),
            ("crossheading", ""),
            ("p1group", ""),
            ("section", "61"),
            ("pgroup", ""),
            ("subsection", "7"),
        ),
        LegalAddress(
            path=(("section", "61"), ("subsection", "7")),
            root="supplements",
        ),
    )


def _body_chapter_p1group_storage_statute() -> IRStatute:
    return IRStatute(
        statute_id="ukpga/2020/17",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.PART,
                    label="PART 1",
                    children=(
                        IRNode(
                            kind=IRNodeKind.CHAPTER,
                            label="CHAPTER 1",
                            children=(
                                IRNode(
                                    kind=IRNodeKind.CROSSHEADING,
                                    label=None,
                                    children=(
                                        IRNode(
                                            kind=IRNodeKind.P1GROUP,
                                            label=None,
                                            children=(
                                                IRNode(
                                                    kind=IRNodeKind.SECTION,
                                                    label="61",
                                                    children=(
                                                        IRNode(
                                                            kind=IRNodeKind.SUBSECTION,
                                                            label="7",
                                                            attrs={
                                                                "eId": "section-61-7",
                                                            },
                                                            text="(7) Existing subsection.",
                                                        ),
                                                        IRNode(
                                                            kind=IRNodeKind.SUBSECTION,
                                                            label="8",
                                                            text="(8) Retained subsection.",
                                                        ),
                                                    ),
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )


def test_executor_binds_body_chapter_p1group_storage_parent_for_repeal() -> None:
    adjudications: list[CompileAdjudication] = []
    op = LegalOperation(
        op_id="uk_test_body_chapter_p1group_repeal_storage_parent",
        sequence=1,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=(("section", "61"), ("subsection", "7"))),
        source=_source(),
    )

    replayed = replay_uk_ops(
        _body_chapter_p1group_storage_statute(),
        [op],
        adjudications_out=adjudications,
    )

    section = replayed.body.children[0].children[0].children[0].children[0].children[0]
    assert [child.label for child in section.children] == ["8"]
    bound = [
        adjudication
        for adjudication in adjudications
        if adjudication.kind == "uk_replay_target_physical_path_bound"
    ]
    assert len(bound) == 1
    assert bound[0].detail["source_shape"] == (
        "explicit_target_body_chapter_p1group_storage_parent"
    )
    assert bound[0].detail["declared_boundary_path"].endswith(
        "part:PART 1/chapter:CHAPTER 1"
    )
    assert not any(
        adjudication.kind == "uk_replay_mutation_boundary_per_op_violation_observed"
        for adjudication in adjudications
    )


def test_executor_binds_body_chapter_p1group_storage_parent_for_insert() -> None:
    adjudications: list[CompileAdjudication] = []
    target = LegalAddress(
        path=(("section", "61"), ("subsection", "7A")),
    )
    op = LegalOperation(
        op_id="uk_test_body_chapter_p1group_insert_storage_parent",
        sequence=1,
        action=StructuralAction.INSERT,
        target=target,
        payload=IRNode(
            kind=IRNodeKind.SUBSECTION,
            label="7A",
            text="(7A) Inserted subsection.",
            attrs=_insertion_anchor_witness_attrs(
                preceding_eid="section-61-7",
                target=target,
            ),
        ),
        source=_source(),
    )

    replayed = replay_uk_ops(
        _body_chapter_p1group_storage_statute(),
        [op],
        adjudications_out=adjudications,
    )

    section = replayed.body.children[0].children[0].children[0].children[0].children[0]
    assert [child.label for child in section.children] == ["7", "7A", "8"]
    bound = [
        adjudication
        for adjudication in adjudications
        if adjudication.kind == "uk_replay_target_physical_path_bound"
    ]
    assert len(bound) == 1
    assert bound[0].detail["source_shape"] == (
        "explicit_insert_parent_body_chapter_p1group_storage_parent"
    )
    assert bound[0].detail["declared_boundary_path"].endswith(
        "part:PART 1/chapter:CHAPTER 1"
    )
    assert not any(
        adjudication.kind == "uk_replay_mutation_boundary_per_op_violation_observed"
        for adjudication in adjudications
    )


def test_body_chapter_p1group_storage_helper_rejects_wrong_shape() -> None:
    from lawvm.uk_legislation.replay_target_lookup import (
        uk_body_chapter_p1group_path_matches_target,
    )

    target = LegalAddress(
        path=(("section", "61"), ("subsection", "7")),
    )
    assert uk_body_chapter_p1group_path_matches_target(
        (
            ("part", "PART 1"),
            ("chapter", "CHAPTER 1"),
            ("crossheading", ""),
            ("p1group", ""),
            ("section", "61"),
            ("subsection", "7"),
        ),
        target,
    )
    assert not uk_body_chapter_p1group_path_matches_target(
        (
            ("part", "PART 1"),
            ("chapter", "CHAPTER 1"),
            ("crossheading", ""),
            ("p1group", "named"),
            ("section", "61"),
            ("subsection", "7"),
        ),
        target,
    )
    assert not uk_body_chapter_p1group_path_matches_target(
        (
            ("part", "PART 1"),
            ("chapter", "CHAPTER 1"),
            ("crossheading", ""),
            ("p1group", ""),
            ("section", "61"),
            ("pgroup", ""),
            ("subsection", "7"),
        ),
        target,
    )
    assert not uk_body_chapter_p1group_path_matches_target(
        (
            ("part", "PART 1"),
            ("chapter", "CHAPTER 1"),
            ("crossheading", ""),
            ("p1group", ""),
            ("section", "61"),
            ("subsection", "7"),
        ),
        LegalAddress(
            path=(("section", "61"), ("subsection", "7")),
            root="supplements",
        ),
    )


def test_executor_keeps_ambiguous_unlabeled_schedule_p1group_blocked() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2010/11",
        title="Test Act",
        body=IRNode(kind=IRNodeKind.BODY, label=None, text="", children=()),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="1",
                children=(
                    IRNode(
                        kind=IRNodeKind.P1GROUP,
                        label=None,
                        children=(
                            IRNode(kind=IRNodeKind.PARAGRAPH, label="1", text="1 Existing paragraph."),
                            IRNode(kind=IRNodeKind.PARAGRAPH, label="1A", text="1A Ambiguous carried paragraph."),
                        ),
                    ),
                ),
            ),
        ),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_schedule_p1group_wrapper_ambiguous",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("schedule", "1"), ("paragraph", "1"), ("subparagraph", "3A"))),
            payload=IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="3A", text="New subparagraph."),
            source=_source(),
        )
    )

    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_schedule_p1group_wrapper_carrier_gap"
    assert adjudications[0].detail["target"] == "@supplements schedule:1/paragraph:1/subparagraph:3A"


def test_executor_records_schedule_paragraph_absent_carrier_gap() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2010/11",
        title="Test Act",
        body=IRNode(kind=IRNodeKind.BODY, label=None, text="", children=()),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="1",
                attrs={"eId": "schedule-1"},
                children=(
                    IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label="2",
                        attrs={"eId": "schedule-1-paragraph-2"},
                        text="Existing paragraph.",
                    ),
                ),
            ),
        ),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_schedule_paragraph_absent_carrier_gap",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("schedule", "1"), ("paragraph", "1"), ("subparagraph", "3A"))),
            payload=IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="3A", text="New subparagraph."),
            source=_source(),
        )
    )

    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_schedule_paragraph_carrier_gap"
    assert adjudications[0].detail["target"] == "@supplements schedule:1/paragraph:1/subparagraph:3A"


def test_executor_recovers_empty_descendant_text_patch_on_parent_text() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2000/4",
        title="Test Act",
        body=IRNode(kind=IRNodeKind.BODY, label=None, text="", children=()),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="1",
                attrs={"eId": "schedule-1"},
                children=(
                    IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label="1",
                        attrs={"eId": "schedule-1-paragraph-1"},
                        children=(
                            IRNode(
                                kind=IRNodeKind.ITEM,
                                label="d",
                                attrs={"eId": "schedule-1-paragraph-1-d"},
                                text="Flat parent text mentions section 7(2)(b).",
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_empty_descendant_parent_text_recovery",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("schedule", "1"), ("paragraph", "1"), ("item", "d"), ("item", "i"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="section 7(2)(b)", occurrence=0),
                replacement="section 59(2)(b)",
            ),
            source=_source(),
        )
    )

    item = executor.statute.supplements[0].children[0].children[0]
    assert item.text == "Flat parent text mentions section 59(2)(b)."
    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_empty_descendant_parent_text_recovered"
    assert adjudications[0].detail["target"] == "@supplements schedule:1/paragraph:1/item:d/item:i"
    assert adjudications[0].detail["recovery_target"] == "@supplements schedule:1/paragraph:1/item:d"
    assert adjudications[0].detail["blocking"] is False
    assert adjudications[0].detail["strict_disposition"] == "block"
    assert adjudications[0].detail["quirks_disposition"] == "apply"


def test_executor_materializes_source_carried_labeled_child_text_substitution() -> None:
    adjudications: list[CompileAdjudication] = []
    mutation_events: list[MutationEvent] = []
    statute = IRStatute(
        statute_id="asp/2000/11",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="11",
                    attrs={"eId": "section-11"},
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="4",
                            attrs={"eId": "section-11-4"},
                            children=(
                                IRNode(
                                    kind=IRNodeKind.PARAGRAPH,
                                    label="b",
                                    attrs={"eId": "section-11-4-b"},
                                    text="An authorisation insofar as relating to a police force,",
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(
        statute,
        adjudications_out=adjudications,
        mutation_events_out=mutation_events,
    )

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_source_carried_labeled_child_text_substitution",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "11"), ("subsection", "4"), ("paragraph", "b"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="a police force,", occurrence=0),
                replacement=(
                    "i where that individual is a member of a police force, a police force; or "
                    "ii where that individual is a police member of the Agency, that Agency,"
                ),
            ),
            source=_source(),
            provenance_tags=(
                "text_rewrite_rule:uk_effect_source_carried_quoted_text_substitution_text_patch",
            ),
        )
    )

    paragraph = executor.statute.body.children[0].children[0].children[0]
    assert paragraph.text == "An authorisation insofar as relating to"
    assert [(child.kind, child.label, child.text, child.attrs.get("eId")) for child in paragraph.children] == [
        (
            IRNodeKind.SUBPARAGRAPH,
            "i",
            "where that individual is a member of a police force, a police force; or",
            "section-11-4-b-i",
        ),
        (
            IRNodeKind.SUBPARAGRAPH,
            "ii",
            "where that individual is a police member of the Agency, that Agency,",
            "section-11-4-b-ii",
        ),
    ]
    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_source_carried_labeled_child_text_substitution_recovered"
    assert adjudications[0].detail["child_labels"] == ("i", "ii")
    assert adjudications[0].detail["blocking"] is False
    assert adjudications[0].detail["strict_disposition"] == "block"
    assert adjudications[0].detail["quirks_disposition"] == "apply"
    assert len(mutation_events) == 1
    event = mutation_events[0]
    assert event.op_id == "uk_test_source_carried_labeled_child_text_substitution"
    assert event.helper == "_replace_node_in_statute"
    assert event.outcome == "replaced_node"
    assert event.resolved_target_path == (
        ("lawvm_root", "body"),
        ("section", "11"),
        ("subsection", "4"),
        ("paragraph", "b"),
    )
    assert event.replaced_paths == (
        (
            ("lawvm_root", "body"),
            ("section", "11"),
            ("subsection", "4"),
            ("paragraph", "b"),
        ),
    )


def test_executor_materializes_source_carried_labeled_child_text_substitution_prefix() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2002/3",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="5",
                    attrs={"eId": "section-5"},
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="2",
                            attrs={"eId": "section-5-2"},
                            children=(
                                IRNode(
                                    kind=IRNodeKind.PARAGRAPH,
                                    label="a",
                                    attrs={"eId": "section-5-2-a"},
                                    text=(
                                        "Scottish Water must have regard to such "
                                        "representations, reports and recommendations "
                                        "as are mentioned in section 2(5)"
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_source_carried_labeled_child_text_substitution_prefix",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(
                path=(("section", "5"), ("subsection", "2"), ("paragraph", "a"))
            ),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(
                    match_text=(
                        "to such representations, reports and recommendations "
                        "as are mentioned in section 2(5)"
                    ),
                    occurrence=0,
                ),
                replacement=(
                    "to— i any representations made to it by a Customer Panel, and "
                    "ii any recommendations made to it under section 2(4)"
                ),
            ),
            source=_source(),
            provenance_tags=(
                "text_rewrite_rule:uk_effect_source_carried_quoted_text_substitution_text_patch",
            ),
        )
    )

    paragraph = executor.statute.body.children[0].children[0].children[0]
    assert paragraph.text == "Scottish Water must have regard to"
    assert [(child.kind, child.label, child.text, child.attrs.get("eId")) for child in paragraph.children] == [
        (
            IRNodeKind.SUBPARAGRAPH,
            "i",
            "any representations made to it by a Customer Panel, and",
            "section-5-2-a-i",
        ),
        (
            IRNodeKind.SUBPARAGRAPH,
            "ii",
            "any recommendations made to it under section 2(4)",
            "section-5-2-a-ii",
        ),
    ]
    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_source_carried_labeled_child_text_substitution_recovered"
    assert adjudications[0].detail["source_parent_prefix"] == "to"
    assert adjudications[0].detail["blocking"] is False


def test_executor_materializes_source_carried_alpha_child_text_substitution() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="ukpga/2006/52",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="130",
                    attrs={"eId": "section-130"},
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="3",
                            attrs={"eId": "section-130-3"},
                            text=(
                                "This subsection applies if the charge is amended "
                                "after referral."
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_source_carried_alpha_child_text_substitution",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "130"), ("subsection", "3"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(
                    match_text="if the charge is amended after referral.",
                    occurrence=0,
                ),
                replacement=(
                    "a where the charge is amended after referral; "
                    "b to any charge substituted for or added to the charge after referral; or "
                    "c where extended powers are obtained after referral"
                ),
            ),
            source=_source(),
            provenance_tags=(
                "text_rewrite_rule:uk_effect_source_carried_quoted_text_substitution_text_patch",
            ),
        )
    )

    subsection = executor.statute.body.children[0].children[0]
    assert subsection.text == "This subsection applies"
    assert [(child.kind, child.label, child.text, child.attrs.get("eId")) for child in subsection.children] == [
        (
            IRNodeKind.PARAGRAPH,
            "a",
            "where the charge is amended after referral;",
            "section-130-3-a",
        ),
        (
            IRNodeKind.PARAGRAPH,
            "b",
            "to any charge substituted for or added to the charge after referral; or",
            "section-130-3-b",
        ),
        (
            IRNodeKind.PARAGRAPH,
            "c",
            "where extended powers are obtained after referral",
            "section-130-3-c",
        ),
    ]
    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_source_carried_labeled_child_text_substitution_recovered"
    assert adjudications[0].detail["child_kind"] == "paragraph"
    assert adjudications[0].detail["child_labels"] == ("a", "b", "c")
    assert adjudications[0].detail["blocking"] is False
    assert adjudications[0].detail["strict_disposition"] == "block"


def test_uk_mutable_ir_maps_source_point_alias_to_item_kind() -> None:
    """The UK-local ``"point"`` source/address kind alias coerces to ``ITEM``.

    Renamed intent after Sub-PR F (mutable_ir Wave N3d): ``mutable_ir.py`` was
    deleted and ``uk_ir_node_kind`` moved to ``apply_rebuild.py``. The
    ``IRNode`` constructor itself does NOT coerce strings — callers that pass
    raw source kinds must call ``uk_ir_node_kind`` explicitly; the helper is
    the single UK kind-alias coercion point.
    """
    assert uk_ir_node_kind("point") == IRNodeKind.ITEM
    node = IRNode(kind=uk_ir_node_kind("point"), label="i")
    assert node.kind is IRNodeKind.ITEM


def test_prepare_replay_uk_ops_canonicalizes_point_address_alias_for_core_ir_boundary() -> None:
    op = LegalOperation(
        op_id="uk_test_point_address_alias",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(("section", "1"), ("subsection", "1"), ("paragraph", "a"), ("point", "i"))
        ),
        payload=IRNode(kind=IRNodeKind.ITEM, label="i", text="replacement"),
        source=_source(),
    )

    prepared = _prepare_replay_uk_ops([op])

    assert prepared.accepted_ops[0].target.path == (
        ("section", "1"),
        ("subsection", "1"),
        ("paragraph", "a"),
        ("item", "i"),
    )
    assert "uk_address_alias:point_to_item" in prepared.accepted_ops[0].provenance_tags
    assert op.target.path[-1] == ("point", "i")


def test_prepare_point_alias_preserves_address_root_and_ordinals() -> None:
    target = LegalAddress(
        path=(
            ("schedule", "1"),
            ("paragraph", "1"),
            ("point", "i"),
        ),
        ordinals=((2, 2),),
        root="supplements",
    )
    op = LegalOperation(
        op_id="uk_test_point_address_alias_identity",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=target,
        payload=IRNode(kind=IRNodeKind.ITEM, label="i", text="replacement"),
        source=_source(),
    )

    prepared = _prepare_replay_uk_ops([op])

    prepared_target = prepared.accepted_ops[0].target
    assert prepared_target.path == (
        ("schedule", "1"),
        ("paragraph", "1"),
        ("item", "i"),
    )
    assert prepared_target.ordinals == ((2, 2),)
    assert prepared_target.root == "supplements"
    assert "uk_address_alias:point_to_item" in prepared.accepted_ops[0].provenance_tags


def test_prepare_point_alias_preserves_move_destination_carrier() -> None:
    move_destination = LegalAddress(
        path=(("schedule", "1"), ("point", "ii")),
        ordinals=((1, 4),),
        root="supplements",
    )
    op = LegalOperation(
        op_id="uk_test_point_move_destination_alias",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "1"),)),
        move_destination=move_destination,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="replacement"),
        source=_source(),
    )

    prepared = _prepare_replay_uk_ops([op])

    prepared_move_destination = prepared.accepted_ops[0].move_destination
    assert prepared_move_destination is not None
    assert prepared_move_destination.path == (("schedule", "1"), ("item", "ii"))
    assert prepared_move_destination.ordinals == ((1, 4),)
    assert prepared_move_destination.root == "supplements"
    assert "uk_address_alias:point_to_item" in prepared.accepted_ops[0].provenance_tags


def test_prepare_replay_uk_ops_canonicalizes_point_alias_before_overlap_classification() -> None:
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
                    label="1",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="1",
                            children=(
                                IRNode(
                                    kind=IRNodeKind.PARAGRAPH,
                                    label="a",
                                    children=(
                                        IRNode(
                                            kind=IRNodeKind.ITEM,
                                            label="i",
                                            text="alpha quality partnership scheme beta scheme",
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    source = OperationSource(statute_id="ukpga/2020/1", effective="2020-01-01")
    broad = LegalOperation(
        op_id="uk_test_point_alias_broad",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(
            path=(("section", "1"), ("subsection", "1"), ("paragraph", "a"), ("item", "i"))
        ),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="quality partnership scheme", occurrence=0),
            replacement="partnership scheme",
        ),
        source=source,
    )
    ordinal = LegalOperation(
        op_id="uk_test_point_alias_ordinal",
        sequence=2,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(
            path=(("section", "1"), ("subsection", "1"), ("paragraph", "a"), ("point", "i"))
        ),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="scheme", occurrence=1),
            replacement="scheme or framework",
        ),
        source=source,
    )

    prepared = _prepare_replay_uk_ops([broad, ordinal], base_ir=statute)

    assert [op.op_id for op in prepared.accepted_ops] == ["uk_test_point_alias_broad"]
    assert [op.op_id for op in prepared.rejected_ops] == ["uk_test_point_alias_ordinal"]
    assert [row.kind for row in prepared.rejected_adjudications] == [
        "uk_replay_same_source_text_patch_overlap_blocked"
    ]
    assert prepared.rejected_adjudications[0].op_id == "uk_test_point_alias_ordinal"
    assert prepared.filter_result.accepted_items == prepared.accepted_ops
    assert prepared.filter_result.rejected_payloads == prepared.rejected_ops
    assert prepared.filter_result.rejected_reason_counts() == {
        "same_source_same_target_overlapping_text_patch": 1
    }


def test_executor_canonicalizes_source_point_alias_in_labeled_child_recovery() -> None:
    adjudications: list[CompileAdjudication] = []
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
                    label="1",
                    attrs={"eId": "section-1"},
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="1",
                            attrs={"eId": "section-1-1"},
                            children=(
                                IRNode(
                                    kind=IRNodeKind.PARAGRAPH,
                                    label="a",
                                    attrs={"eId": "section-1-1-a"},
                                    children=(
                                        IRNode(
                                            kind=IRNodeKind.ITEM,
                                            label="i",
                                            attrs={"eId": "section-1-1-a-i"},
                                            text="Parent has old words.",
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_source_point_alias_child_text_substitution",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(
                path=(("section", "1"), ("subsection", "1"), ("paragraph", "a"), ("item", "i"))
            ),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="old words", occurrence=0),
                replacement="i first child; or ii second child",
            ),
            source=_source(),
            provenance_tags=(
                "text_rewrite_rule:uk_effect_source_carried_quoted_text_substitution_text_patch",
            ),
        )
    )

    item = executor.statute.body.children[0].children[0].children[0].children[0]
    assert item.text == "Parent has"
    assert [(child.kind, child.label, child.text) for child in item.children] == [
        (IRNodeKind.ITEM, "i", "first child; or"),
        (IRNodeKind.ITEM, "ii", "second child"),
    ]
    assert len(adjudications) == 1
    assert adjudications[0].detail["child_kind"] == "item"
    assert adjudications[0].detail["source_child_kind"] == "point"


def test_prepare_uk_operation_payload_node_canonicalizes_point_leaf_kind() -> None:
    effect = UKEffectRecord(
        effect_id="test-effect",
        effect_type="inserted",
        applied=True,
        requires_applied=False,
        modified="2026-01-01",
        affected_uri="",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="2000",
        affected_number="1",
        affected_provisions="s. 1",
        affecting_uri="",
        affecting_class="UnitedKingdomPublicGeneralAct",
        affecting_year="2026",
        affecting_number="1",
        affecting_provisions="s. 1",
        affecting_title="Amending Act",
    )
    target = LegalAddress(
        path=(("section", "1"), ("subsection", "1"), ("paragraph", "a"), ("point", "i"))
    )

    lowering_rejections: list[dict[str, object]] = []
    prepared = prepare_uk_operation_payload_node(
        effect=effect,
        curr_action="insert",
        content_ir={"kind": "subparagraph", "label": "i", "text": "payload", "children": []},
        target_ref="s. 1(1)(a)(i)",
        target=target,
        payload_match_target=target,
        target_replacement_leaf_override=None,
        target_replacement_leaf_kind=None,
        actual_el=None,
        extracted_el=None,
        extracted_text=None,
        allow_payload_identity_synthesis=False,
        lowering_rejections_out=lowering_rejections,
    )

    assert prepared.skip_effect is False
    assert prepared.payload_node is not None
    assert prepared.payload_node.kind == IRNodeKind.ITEM
    # The kind realignment is now owned: a kind-realignment observation fires because
    # subparagraph != item (canonical for point) but the label matches.
    # The realignment itself still happens (quirks mode allows it); strict callers
    # can gate on strict_disposition=block.
    rule_ids = [r.get("rule_id") for r in lowering_rejections]
    assert "uk_effect_payload_kind_realigned_to_target_leaf" in rule_ids, (
        f"Expected kind-realignment observation for subparagraph→item realignment, got {rule_ids!r}"
    )


def test_executor_does_not_materialize_labeled_child_text_without_source_rule() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2000/11",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="11",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="4",
                            children=(
                                IRNode(
                                    kind=IRNodeKind.PARAGRAPH,
                                    label="b",
                                    text="An authorisation insofar as relating to a police force,",
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_plain_labeled_text_substitution",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "11"), ("subsection", "4"), ("paragraph", "b"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="a police force,", occurrence=0),
                replacement="i first visible limb; or ii second visible limb",
            ),
            source=_source(),
        )
    )

    paragraph = executor.statute.body.children[0].children[0].children[0]
    assert paragraph.children == ()
    assert "i first visible limb" in paragraph.text
    assert not any(
        row.kind == "uk_replay_source_carried_labeled_child_text_substitution_recovered"
        for row in adjudications
    )


def test_executor_recovers_source_carried_structured_tail_substitution() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="ukpga/2020/17",
        title="Test Act",
        body=IRNode(kind=IRNodeKind.BODY, label=None, text="", children=()),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="20",
                attrs={"eId": "schedule-20"},
                children=(
                    IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label="5",
                        attrs={"eId": "schedule-20-paragraph-5"},
                        text="An offence where old tail words.",
                    ),
                ),
            ),
        ),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)
    source = OperationSource(
        statute_id="ukpga/2020/17",
        title="Amending Act",
        raw_text=(
            "5 In paragraph 5, for the words following \u201cwhere\u201d substitute \u2014 "
            "a the first condition, or b the second condition."
        ),
    )

    for label, text in (("a", "the first condition, or"), ("b", "the second condition.")):
        executor.apply_op(
            LegalOperation(
                op_id=f"uk_test_source_carried_structured_tail_substitution_{label}",
                sequence=1,
                action=StructuralAction.REPLACE,
                target=LegalAddress(path=(("schedule", "20"), ("paragraph", "5"), ("item", label))),
                payload=IRNode(
                    kind=IRNodeKind.ITEM,
                    label=label,
                    text=text,
                    attrs=_structured_tail_witness_attrs(
                        target=LegalAddress(
                            path=(
                                ("schedule", "20"),
                                ("paragraph", "5"),
                                ("item", label),
                            )
                        ),
                        trim_selector="TEXT_AFTER_where_TO_END",
                        source_anchor="where",
                        trim_mode="after_quoted_text_to_end",
                    ),
                ),
                source=source,
                witness_rule_id="uk_effect_source_carried_structured_tail_substitution_lowered",
            )
        )

    paragraph = executor.statute.supplements[0].children[0]
    assert paragraph.text == "An offence where"
    assert [(child.kind, child.label, child.text) for child in paragraph.children] == [
        (IRNodeKind.ITEM, "a", "the first condition, or"),
        (IRNodeKind.ITEM, "b", "the second condition."),
    ]
    assert [row.kind for row in adjudications] == [
        "uk_replay_source_carried_structured_tail_substitution_recovered",
        "uk_replay_source_carried_structured_tail_substitution_recovered",
    ]
    assert adjudications[0].detail["source_anchor"] == "where"
    assert adjudications[0].detail["parent_tail_trimmed"] is True
    assert adjudications[1].detail["parent_tail_trimmed"] is False
    assert adjudications[0].detail["blocking"] is False
    assert adjudications[0].detail["strict_disposition"] == "block"
    assert adjudications[0].detail["quirks_disposition"] == "apply"


def test_executor_recovers_source_carried_structured_tail_substitution_from_anchor() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="ukpga/2020/17",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="5",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="2",
                            text="The order may last for more than the old limit.",
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)
    source = OperationSource(
        statute_id="ukpga/2026/2",
        title="Amending Act",
        raw_text=(
            "2 In subsection (2), for the words from “more than” to the end "
            "of the subsection substitute — a more than 6 months, or b more than 12 months."
        ),
    )

    for label, text in (("a", "more than 6 months"), ("b", "more than 12 months")):
        executor.apply_op(
            LegalOperation(
                op_id=f"uk_test_source_carried_structured_tail_from_{label}",
                sequence=1,
                action=StructuralAction.REPLACE,
                target=LegalAddress(path=(("section", "5"), ("subsection", "2"), ("paragraph", label))),
                payload=IRNode(
                    kind=IRNodeKind.PARAGRAPH,
                    label=label,
                    text=text,
                    attrs=_structured_tail_witness_attrs(
                        target=LegalAddress(
                            path=(
                                ("section", "5"),
                                ("subsection", "2"),
                                ("paragraph", label),
                            )
                        ),
                        trim_selector="TEXT_FROM_more than_TO_END",
                        source_anchor="more than",
                        trim_mode="from_quoted_text_to_end",
                    ),
                ),
                source=source,
                witness_rule_id="uk_effect_source_carried_structured_tail_substitution_lowered",
            )
        )

    subsection = executor.statute.body.children[0].children[0]
    assert subsection.text == "The order may last for"
    assert [(child.kind, child.label, child.text) for child in subsection.children] == [
        (IRNodeKind.PARAGRAPH, "a", "more than 6 months"),
        (IRNodeKind.PARAGRAPH, "b", "more than 12 months"),
    ]
    assert [row.kind for row in adjudications] == [
        "uk_replay_source_carried_structured_tail_substitution_recovered",
        "uk_replay_source_carried_structured_tail_substitution_recovered",
    ]
    assert adjudications[0].detail["source_anchor"] == "more than"
    assert adjudications[0].detail["trim_selector"] == "TEXT_FROM_more than_TO_END"
    assert adjudications[0].detail["trim_mode"] == "from_quoted_text_to_end"
    assert adjudications[0].detail["parent_tail_trimmed"] is True
    assert adjudications[1].detail["parent_tail_trimmed"] is False


def test_executor_does_not_reparse_raw_text_for_structured_tail_recovery() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="ukpga/2020/17",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="5",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="2",
                            text="The order may last for more than the old limit.",
                        ),
                    ),
                ),
            ),
        ),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)
    executor.apply_op(
        LegalOperation(
            op_id="uk-test-raw-only-structured-tail",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(
                path=(
                    ("section", "5"),
                    ("subsection", "2"),
                    ("paragraph", "a"),
                )
            ),
            payload=IRNode(
                kind=IRNodeKind.PARAGRAPH,
                label="a",
                text="more than 6 months",
            ),
            source=OperationSource(
                statute_id="ukpga/2026/2",
                title="Amending Act",
                raw_text=(
                    "2 In subsection (2), for the words from “more than” to the end "
                    "of the subsection substitute — a more than 6 months."
                ),
            ),
        )
    )

    subsection = executor.statute.body.children[0].children[0]
    assert subsection.text == "The order may last for more than the old limit."
    assert [(child.kind, child.label, child.text) for child in subsection.children] == [
        (IRNodeKind.PARAGRAPH, "a", "more than 6 months"),
    ]
    assert not any(
        row.kind == "uk_replay_source_carried_structured_tail_substitution_recovered"
        for row in adjudications
    )


def test_executor_classifies_repeated_form_label_payload_shape_gap() -> None:
    adjudications: list[CompileAdjudication] = []
    payload = IRNode(
        kind=IRNodeKind.SCHEDULE,
        label="5A",
        attrs={"eId": "schedule-5a"},
        children=(
            IRNode(
                kind=IRNodeKind.PARAGRAPH,
                label="4",
                attrs={"eId": "schedule-5a-paragraph-4"},
                children=(
                    IRNode(kind=IRNodeKind.ITEM, label="a", text="First field."),
                    IRNode(kind=IRNodeKind.ITEM, label="b", text="Second field."),
                    IRNode(kind=IRNodeKind.ITEM, label="a", text="Repeated first field."),
                ),
            ),
        ),
    )
    op = LegalOperation(
        op_id="uk_test_repeated_form_label_payload",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("schedule", "5A"),)),
        payload=payload,
        source=_source(),
    )

    replay_uk_ops(_base_statute(), [op], adjudications_out=adjudications)

    assert {adjudication.kind for adjudication in adjudications} == {
        "uk_replay_top_level_schedule_insert_recovered",
        "uk_replay_repeated_form_label_payload_shape_gap",
    }
    assert len(adjudications) == 3
    shape_adjudications = [
        adjudication
        for adjudication in adjudications
        if adjudication.kind == "uk_replay_repeated_form_label_payload_shape_gap"
    ]
    assert len(shape_adjudications) == 2
    assert shape_adjudications[0].detail["target"] == "@supplements schedule:5A"
    assert shape_adjudications[0].detail["blocking"] is False
    assert shape_adjudications[0].detail["strict_disposition"] == "record"
    assert shape_adjudications[0].detail["quirks_disposition"] == "record"
    assert "duplicate item:a" in shape_adjudications[0].detail["payload_violations"]


def test_executor_records_schedule_unlabeled_paragraph_target_gap() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2002/11",
        title="Test Act",
        body=IRNode(kind=IRNodeKind.BODY, label=None, text="", children=()),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="1",
                attrs={"eId": "schedule-1"},
                children=(
                    IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label="",
                        attrs={"eId": "schedule-1-paragraph"},
                        children=(
                            IRNode(
                                kind=IRNodeKind.SUBPARAGRAPH,
                                label="1",
                                text="Unlabeled paragraph descendant.",
                                attrs={"eId": "schedule-1-paragraph-1"},
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_schedule_unlabeled_paragraph_target_gap",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("schedule", "1"), ("paragraph", "1"), ("subparagraph", "2"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="Unlabeled", occurrence=0),
                replacement="Changed",
            ),
            source=_source(),
        )
    )

    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_schedule_unlabeled_paragraph_target_gap"
    assert adjudications[0].detail["target"] == "@supplements schedule:1/paragraph:1/subparagraph:2"
    assert statute.supplements[0].children[0].children[0].text == "Unlabeled paragraph descendant."


def test_executor_records_annex_schedule_reference_gap() -> None:
    adjudications: list[CompileAdjudication] = []
    executor = UKReplayExecutor(_base_statute(), adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_annex_schedule_reference_gap",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("schedule", "1"),)),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="old", occurrence=0),
                replacement="new",
            ),
            source=_source(),
            provenance_tags=("original_ref: Annex 1",),
        )
    )

    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_annex_schedule_reference_gap"
    assert adjudications[0].detail["target"] == "@supplements schedule:1"


def test_executor_records_schedule_container_text_target_gap() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2002/11",
        title="Test Act",
        body=IRNode(kind=IRNodeKind.BODY, label=None, text="", children=()),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="1",
                attrs={"eId": "schedule-1"},
                children=(
                    IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label="2",
                        text="Existing paragraph.",
                        attrs={"eId": "schedule-1-paragraph-2"},
                    ),
                ),
            ),
        ),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_schedule_container_text_target_gap",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("schedule", "1"), ("part", "2"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="Existing", occurrence=0),
                replacement="Changed",
            ),
            source=_source(),
            provenance_tags=("original_ref: paragraph 2 of schedule 1",),
        )
    )

    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_schedule_container_text_target_gap"
    assert adjudications[0].detail["target"] == "@supplements schedule:1/part:2"
    assert statute.supplements[0].children[0].text == "Existing paragraph."


def test_executor_records_heading_text_preimage_gap_without_mutating_heading_carrier() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2000/7",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.P1GROUP,
                    label=None,
                    text="Appointment of Chief Investigating Officer and staff",
                    attrs={"eId": "section-9-p1group"},
                    children=(
                        IRNode(
                            kind=IRNodeKind.SECTION,
                            label="9",
                            text="The Commission may appoint staff.",
                            attrs={"eId": "section-9"},
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_heading_text_preimage_gap",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "9"),), special=FacetKind.HEADING),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="Public Standards Commissioner for Scotland", occurrence=0),
                replacement="Commissioner for Ethical Standards in Public Life in Scotland",
            ),
            source=_source(),
        )
    )

    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_heading_text_preimage_gap"
    assert adjudications[0].detail["target"] == "section:9/heading"
    assert adjudications[0].detail["blocking"] is True
    assert adjudications[0].detail["strict_disposition"] == "block"
    assert adjudications[0].detail["quirks_disposition"] == "record"
    assert adjudications[0].detail["source_shape"] == "heading_preimage_absent"
    assert statute.body.children[0].text == "Appointment of Chief Investigating Officer and staff"


def test_executor_records_text_insert_anchor_preimage_gap_without_inserting_by_guess() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2000/11",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="14",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="5",
                            children=(
                                IRNode(
                                    kind=IRNodeKind.PARAGRAPH,
                                    label="b",
                                    text=(
                                        "in relation to an authorisation granted on the application "
                                        "of a member of the Scottish Crime Squad"
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_text_insert_anchor_preimage_gap",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "14"), ("subsection", "5"), ("paragraph", "b"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="General", occurrence=0),
                replacement="General or the Deputy Director General ",
            ),
            source=_source(),
        )
    )

    paragraph = statute.body.children[0].children[0].children[0]
    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_text_insert_anchor_preimage_gap"
    assert adjudications[0].detail["target"] == "section:14/subsection:5/paragraph:b"
    assert adjudications[0].detail["blocking"] is True
    assert adjudications[0].detail["strict_disposition"] == "block"
    assert adjudications[0].detail["source_shape"] == "insert_anchor_preimage_absent"
    assert paragraph.text == (
        "in relation to an authorisation granted on the application "
        "of a member of the Scottish Crime Squad"
    )


def test_executor_records_monetary_amount_preimage_gap_without_substituting_amount() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2000/2",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="4",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="1",
                            text="The maximum amount is not yet represented in this replay surface.",
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_monetary_amount_preimage_gap",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "4"), ("subsection", "1"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="\u00a3626,571,000", occurrence=0),
                replacement="\u00a3626,568,000",
            ),
            source=_source(),
        )
    )

    subsection = statute.body.children[0].children[0]
    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_text_monetary_amount_preimage_gap"
    assert adjudications[0].detail["target"] == "section:4/subsection:1"
    assert adjudications[0].detail["blocking"] is True
    assert adjudications[0].detail["strict_disposition"] == "block"
    assert adjudications[0].detail["source_shape"] == "monetary_amount_preimage_absent"
    assert subsection.text == "The maximum amount is not yet represented in this replay surface."


def test_executor_records_parenthetical_omission_preimage_gap_without_deleting_parent() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2000/1",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="9",
                    text="",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="1",
                            text="Keeper receipts are paid into the Scottish Consolidated Fund.",
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_parenthetical_omission_preimage_gap",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "9"), ("subsection", "1"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.DELETE,
                selector=TextSelector(match_text="(other than payments of stamp duty land tax)", occurrence=0),
                replacement=None,
            ),
            source=_source(),
        )
    )

    subsection = statute.body.children[0].children[0]
    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_text_parenthetical_omission_preimage_gap"
    assert adjudications[0].detail["target"] == "section:9/subsection:1"
    assert adjudications[0].detail["blocking"] is True
    assert adjudications[0].detail["strict_disposition"] == "block"
    assert adjudications[0].detail["source_shape"] == "parenthetical_omission_preimage_absent"
    assert subsection.text == "Keeper receipts are paid into the Scottish Consolidated Fund."


def test_executor_records_citation_connector_surface_gap_without_fuzzy_replace() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2001/2",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="39",
                    text="",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="1",
                            text="",
                            children=(
                                IRNode(
                                    kind=IRNodeKind.PARAGRAPH,
                                    label="b",
                                    text=(
                                        "operated a local service in contravention of that "
                                        "section section 8(4) 22(1)(b) (2) of this Act;"
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_citation_connector_surface_gap",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "39"), ("subsection", "1"), ("paragraph", "b"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="8(4) or 22(1)(b) or (2)", occurrence=0),
                replacement="3F(1) or 13B(1)(b) or (3)",
            ),
            source=_source(),
        )
    )

    paragraph = statute.body.children[0].children[0].children[0]
    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_text_match_citation_connector_surface_gap"
    assert adjudications[0].detail["target"] == "section:39/subsection:1/paragraph:b"
    assert adjudications[0].detail["blocking"] is True
    assert adjudications[0].detail["strict_disposition"] == "block"
    assert adjudications[0].detail["source_shape"] == "citation_connector_surface_gap"
    assert "3F(1)" not in paragraph.text


def test_executor_records_article_phrase_surface_gap_without_fuzzy_replace() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2000/4",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="57",
                    text="",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="3",
                            text="",
                            children=(
                                IRNode(
                                    kind=IRNodeKind.PARAGRAPH,
                                    label="a",
                                    text=(
                                        "a medical practitioner approved for the purposes "
                                        "of section 20 of the 1984 Act"
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_article_phrase_surface_gap",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "57"), ("subsection", "3"), ("paragraph", "a"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="an approved", occurrence=0),
                replacement="a relevant",
            ),
            source=_source(),
        )
    )

    paragraph = statute.body.children[0].children[0].children[0]
    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_text_match_article_phrase_surface_gap"
    assert adjudications[0].detail["target"] == "section:57/subsection:3/paragraph:a"
    assert adjudications[0].detail["blocking"] is True
    assert adjudications[0].detail["strict_disposition"] == "block"
    assert adjudications[0].detail["source_shape"] == "article_phrase_content_word_surface_gap"
    assert "a relevant" not in paragraph.text


def test_executor_applies_definition_entry_repeal_without_phrase_deletion() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2001/2",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="48",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="1",
                            text=(
                                "\u201cquality contract\u201d means a contract scheme; "
                                "\u201cquality partnership scheme\u201d means a quality partnership scheme "
                                "or a quality contract scheme;"
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_definition_entry_repeal",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "48"), ("subsection", "1"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.DELETE,
                selector=TextSelector(match_text="TEXT_DEFINITION_ENTRY_quality contract", occurrence=0),
            ),
            source=_source(),
        )
    )

    assert executor.statute.body.children[0].children[0].text == (
        "\u201cquality partnership scheme\u201d means a quality partnership scheme "
        "or a quality contract scheme;"
    )
    assert [finding.kind for finding in adjudications] == [
        "uk_replay_definition_entry_text_rewrite_applied"
    ]
    assert adjudications[0].detail["family"] == "text_rewrite_recovery"
    assert adjudications[0].detail["blocking"] is False
    assert adjudications[0].detail["strict_disposition"] == "record"
    assert adjudications[0].detail["source_shape"] == "definition_entry_selector"


def test_executor_applies_definition_entry_repeal_with_qualifier_before_predicate() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2000/11",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="31",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="1",
                            text=(
                                "\u201cpolice force\u201d means a force; "
                                "\u201cpolice member\u201d, in relation to the Agency, "
                                "means a person appointed as such a member; "
                                "\u201cprivate vehicle\u201d means a vehicle;"
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_definition_entry_qualifier_repeal",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "31"), ("subsection", "1"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.DELETE,
                selector=TextSelector(match_text="TEXT_DEFINITION_ENTRY_police member", occurrence=0),
            ),
            source=_source(),
        )
    )

    assert executor.statute.body.children[0].children[0].text == (
        "\u201cpolice force\u201d means a force; \u201cprivate vehicle\u201d means a vehicle;"
    )
    assert [row.kind for row in adjudications] == [
        "uk_replay_definition_entry_qualifier_phrase_normalized",
        "uk_replay_definition_entry_text_rewrite_applied",
    ]
    assert adjudications[0].detail["family"] == "definition_entry_predicate_recovery"
    assert adjudications[0].detail["strict_disposition"] == "record"
    assert adjudications[1].detail["family"] == "text_rewrite_recovery"
    assert adjudications[1].detail["strict_disposition"] == "record"


def test_executor_applies_definition_entry_repeal_with_orphan_separator() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2000/11",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="31",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="1",
                            text=(
                                "\u201cPolice Service\u201d means the Police Service of Scotland; , "
                                "\u201c police member \u201d, in relation to the Agency, "
                                "means a person appointed as such a member; "
                                "\u201cprivate vehicle\u201d means a vehicle;"
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_definition_entry_orphan_separator_repeal",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "31"), ("subsection", "1"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.DELETE,
                selector=TextSelector(match_text="TEXT_DEFINITION_ENTRY_police member", occurrence=0),
            ),
            source=_source(),
        )
    )

    assert executor.statute.body.children[0].children[0].text == (
        "\u201cPolice Service\u201d means the Police Service of Scotland; "
        "\u201cprivate vehicle\u201d means a vehicle;"
    )
    assert [row.kind for row in adjudications] == [
        "uk_replay_definition_entry_qualifier_phrase_normalized",
        "uk_replay_definition_entry_orphan_separator_normalized",
        "uk_replay_definition_entry_text_rewrite_applied",
    ]
    assert adjudications[1].detail["family"] == "definition_entry_separator_recovery"
    assert adjudications[1].detail["strict_disposition"] == "record"
    assert adjudications[2].detail["family"] == "text_rewrite_recovery"
    assert adjudications[2].detail["strict_disposition"] == "record"


def test_executor_does_not_treat_plain_comma_as_definition_entry_separator() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2000/11",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="31",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="1",
                            text=(
                                "This subsection mentions, \u201cpolice member\u201d, "
                                "in relation to the Agency, means something in a note."
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_definition_entry_plain_comma_repeal",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "31"), ("subsection", "1"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.DELETE,
                selector=TextSelector(match_text="TEXT_DEFINITION_ENTRY_police member", occurrence=0),
            ),
            source=_source(),
        )
    )

    assert executor.statute.body.children[0].children[0].text == (
        "This subsection mentions, \u201cpolice member\u201d, "
        "in relation to the Agency, means something in a note."
    )
    assert [row.kind for row in adjudications] == ["uk_replay_definition_entry_shape_gap"]


def test_executor_records_absent_definition_entry_repeal_without_shape_gap() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2001/13",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="28",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="1",
                            text=(
                                "\u201cthe 2001 Act\u201d means the International Criminal Court Act 2001; "
                                "\u201cUnited Kingdom national\u201d means a person of a described kind;"
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_definition_entry_already_absent",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "28"), ("subsection", "1"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.DELETE,
                selector=TextSelector(match_text="TEXT_DEFINITION_ENTRY_United Kingdom resident", occurrence=0),
            ),
            source=_source(),
        )
    )

    assert executor.statute.body.children[0].children[0].text == (
        "\u201cthe 2001 Act\u201d means the International Criminal Court Act 2001; "
        "\u201cUnited Kingdom national\u201d means a person of a described kind;"
    )
    assert [adjudication.kind for adjudication in adjudications] == [
        "uk_replay_definition_entry_already_absent_observed"
    ]
    assert classify_uk_replay_adjudication_bucket(adjudications[0].kind) == "nonblocking_observation"
    assert adjudications[0].detail["blocking"] is False
    assert adjudications[0].detail["strict_disposition"] == "record"


def test_executor_applies_bilingual_definition_entry_repeal_without_phrase_deletion() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asc/2023/1",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="45",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="1",
                            text=(
                                "\n  In this Part\u2014\n  \u201cthe Public Contracts Regulations\u201d "
                                "(\u201cy Rheoliadau Contractau Cyhoeddus\u201d) "
                                "means the Public Contracts Regulations 2015 (S.I. 2015/102); "
                                "\u201cworks\u201d means paragraph 2 of regulation 2(1) "
                                "of the Public Contracts Regulations;"
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_bilingual_definition_entry_repeal",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "45"), ("subsection", "1"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.DELETE,
                selector=TextSelector(
                    match_text="TEXT_DEFINITION_ENTRY_the Public Contracts Regulations",
                    occurrence=0,
                ),
            ),
            source=_source(),
        )
    )

    assert executor.statute.body.children[0].children[0].text == (
        "In this Part\u2014 \u201cworks\u201d means paragraph 2 of regulation 2(1) "
        "of the Public Contracts Regulations;"
    )
    assert [finding.kind for finding in adjudications] == [
        "uk_replay_definition_entry_text_rewrite_applied"
    ]
    assert adjudications[0].detail["family"] == "text_rewrite_recovery"
    assert adjudications[0].detail["blocking"] is False
    assert adjudications[0].detail["strict_disposition"] == "record"
    assert adjudications[0].detail["source_shape"] == "definition_entry_selector"


def test_executor_applies_definition_entry_substitution_without_phrase_deletion() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="ukpga/2021/3",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="42",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="2",
                            text=(
                                "\u201cmedical devices provision\u201d means an old meaning; "
                                "\u201crelevant provision\u201d means another meaning;"
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_definition_entry_substitution",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "42"), ("subsection", "2"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="TEXT_DEFINITION_ENTRY_medical devices provision", occurrence=0),
                replacement=(
                    "\u201cmedical devices provision\u201d, in Chapter 1, "
                    "has the meaning given by section 17(2);"
                ),
            ),
            source=_source(),
        )
    )

    assert executor.statute.body.children[0].children[0].text == (
        "\u201cmedical devices provision\u201d, in Chapter 1, "
        "has the meaning given by section 17(2); "
        "\u201crelevant provision\u201d means another meaning;"
    )
    assert [finding.kind for finding in adjudications] == [
        "uk_replay_definition_entry_text_rewrite_applied"
    ]
    assert adjudications[0].detail["family"] == "text_rewrite_recovery"
    assert adjudications[0].detail["blocking"] is False
    assert adjudications[0].detail["strict_disposition"] == "record"
    assert adjudications[0].detail["source_shape"] == "definition_entry_selector"


def test_executor_applies_named_definition_anchor_substitution() -> None:
    """The source-owned REPLACE selector reaches the real replay seam."""
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="ukpga/2021/3",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="42",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="2",
                            text='"London borough" means old wording;',
                        ),
                    ),
                ),
            ),
        ),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_definition_anchor_substitution",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "42"), ("subsection", "2"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(
                    match_text=(
                        "TEXT_IN_DEFINITION_London borough\x1fREPLACE\x1fold wording"
                    )
                ),
                replacement="new wording",
            ),
            source=_source(),
        )
    )

    assert executor.statute.body.children[0].children[0].text == (
        '"London borough" means new wording;'
    )
    assert [finding.kind for finding in adjudications] == [
        "uk_replay_in_definition_anchor_text_rewrite_applied"
    ]
    assert adjudications[0].detail["blocking"] is False
    assert adjudications[0].detail["source_shape"] == (
        "definition_anchor_replace_selector"
    )


def test_executor_applies_definition_entry_repeal_with_shall_be_construed_predicate() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2001/2",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="48",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="1",
                            text=(
                                "\u201coperational date\u201d shall be construed in accordance "
                                "with section 14(1) of this Act; "
                                "\u201ctraffic commissioner\u201d means the commissioner for Scotland;"
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_definition_entry_repeal_shall_construed",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "48"), ("subsection", "1"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.DELETE,
                selector=TextSelector(match_text="TEXT_DEFINITION_ENTRY_operational date", occurrence=0),
            ),
            source=_source(),
        )
    )

    assert executor.statute.body.children[0].children[0].text == (
        "\u201ctraffic commissioner\u201d means the commissioner for Scotland;"
    )
    assert [adjudication.kind for adjudication in adjudications] == [
        "uk_replay_definition_predicate_shall_construed_normalized",
        "uk_replay_definition_entry_text_rewrite_applied",
    ]
    assert adjudications[0].detail["family"] == "definition_entry_predicate_recovery"
    assert adjudications[0].detail["blocking"] is False
    assert adjudications[0].detail["strict_disposition"] == "record"
    assert adjudications[1].detail["family"] == "text_rewrite_recovery"
    assert adjudications[1].detail["strict_disposition"] == "record"


def test_executor_applies_in_definition_after_anchor_insert_without_global_rewrite() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="ukpga/2024/21",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="17",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="6",
                            text=(
                                "\u201centitled to practise\u201d means entitled under a 2007 scheme; "
                                "\u201cqualified lawyer\u201d means a person authorised by the 2007 Act;"
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_in_definition_after_anchor_insert",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "17"), ("subsection", "6"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(
                    match_text="TEXT_IN_DEFINITION_qualified lawyer\x1fAFTER\x1f2007",
                    occurrence=0,
                ),
                replacement="2007 or a person who is a registered foreign lawyer",
            ),
            source=_source(),
        )
    )

    assert executor.statute.body.children[0].children[0].text == (
        "\u201centitled to practise\u201d means entitled under a 2007 scheme; "
        "\u201cqualified lawyer\u201d means a person authorised by the 2007 "
        "or a person who is a registered foreign lawyer Act;"
    )
    assert [finding.kind for finding in adjudications] == [
        "uk_replay_in_definition_after_anchor_text_rewrite_applied"
    ]
    assert adjudications[0].detail["family"] == "text_rewrite_recovery"
    assert adjudications[0].detail["blocking"] is False
    assert adjudications[0].detail["strict_disposition"] == "record"
    assert adjudications[0].detail["source_shape"] == "definition_after_anchor_selector"


def test_executor_applies_direct_after_insert_payload_and_punctuation_spacing() -> None:
    """Direct P3 inserts must carry only their payload into replay.

    The archived UK 2018/16 rows include both a nested-quoted payload and an
    XML surface with a space before a semicolon.  The parser owns the payload;
    replay may use the existing, explicitly named punctuation-spacing recovery
    for the latter surface difference.
    """
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="ukpga/1978/30",
        title="Interpretation Act 1978",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="24",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="4",
                            text=(
                                "The Income Tax Acts ; The Tax Acts,"
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    operations = (
        LegalOperation(
            op_id="uk_test_direct_nested_after_insert",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "24"), ("subsection", "4"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="Income Tax Acts;", occurrence=0),
                replacement='Income Tax Acts; Member (in the expression “member State”);',
            ),
            source=_source(),
        ),
        LegalOperation(
            op_id="uk_test_direct_punctuated_after_insert",
            sequence=2,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "24"), ("subsection", "4"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="The Tax Acts", occurrence=0),
                replacement="The Tax Acts; The Treaties or the EU Treaties",
            ),
            source=_source(),
        ),
    )

    replayed = replay_uk_ops(statute, operations, adjudications_out=adjudications)
    subsection = replayed.body.children[0].children[0]
    assert subsection.text == (
        "The Income Tax Acts; Member (in the expression “member State”); "
        "The Tax Acts; The Treaties or the EU Treaties,"
    )
    assert [finding.kind for finding in adjudications].count(
        "uk_replay_text_match_punctuation_space_normalized"
    ) == 1
    assert not any(finding.detail.get("blocking") for finding in adjudications)


def test_executor_applies_in_definition_range_to_end_without_global_rewrite() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2000/4",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="87",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="1",
                            text=(
                                "\u201cadult\u201d means a person who has attained the age of 16 years; "
                                "\u201cmental disorder\u201d means mental illness, personality disorder "
                                "or learning disability; "
                                "\u201cnearest relative\u201d means the nearest relative within the meaning "
                                "of section 1;"
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_definition_range_to_end_substitution",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "87"), ("subsection", "1"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(
                    match_text="TEXT_IN_DEFINITION_mental disorder\x1fFROM\x1fmeans\x1fTO_END",
                    occurrence=0,
                ),
                replacement="has the meaning given by section 328 of the 2003 Act",
            ),
            source=_source(),
        )
    )

    assert executor.statute.body.children[0].children[0].text == (
        "\u201cadult\u201d means a person who has attained the age of 16 years; "
        "\u201cmental disorder\u201d has the meaning given by section 328 of the 2003 Act; "
        "\u201cnearest relative\u201d means the nearest relative within the meaning of section 1;"
    )
    assert [finding.kind for finding in adjudications] == [
        "uk_replay_in_definition_range_to_end_text_rewrite_applied"
    ]
    assert (
        adjudications[0].detail["text_match"]
        == "TEXT_IN_DEFINITION_mental disorder\x1fFROM\x1fmeans\x1fTO_END"
    )
    assert adjudications[0].detail["family"] == "text_rewrite_recovery"
    assert adjudications[0].detail["blocking"] is False
    assert adjudications[0].detail["strict_disposition"] == "record"
    assert adjudications[0].detail["source_shape"] == "definition_range_to_end_selector"


def test_executor_applies_in_definition_bounded_range_with_observation() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2001/2",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="82",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="1",
                            text=(
                                "\u201clocal transport strategy\u201d means a strategy in the Transport Act "
                                "for passenger services; "
                                "\u201ctraffic authority\u201d means the authority for the road;"
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_definition_bounded_range_substitution",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "82"), ("subsection", "1"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(
                    match_text="TEXT_IN_DEFINITION_local transport strategy\x1fFROM\x1fin\x1fTO\x1fAct",
                    occurrence=1,
                ),
                replacement="under current law",
            ),
            source=_source(),
        )
    )

    assert executor.statute.body.children[0].children[0].text == (
        "\u201clocal transport strategy\u201d means a strategy under current law for passenger "
        "services; \u201ctraffic authority\u201d means the authority for the road;"
    )
    assert [finding.kind for finding in adjudications] == [
        "uk_replay_in_definition_range_text_rewrite_applied"
    ]
    assert (
        adjudications[0].detail["text_match"]
        == "TEXT_IN_DEFINITION_local transport strategy\x1fFROM\x1fin\x1fTO\x1fAct"
    )
    assert adjudications[0].detail["family"] == "text_rewrite_recovery"
    assert adjudications[0].detail["blocking"] is False
    assert adjudications[0].detail["strict_disposition"] == "record"
    assert adjudications[0].detail["source_shape"] == "definition_range_selector"


def test_executor_applies_after_definition_insert_to_unique_definition_text_child() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2000/4",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="87",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="1",
                            text="In this Act, unless the context otherwise requires-",
                            children=(
                                IRNode(
                                    kind=IRNodeKind.ITEM,
                                    label=None,
                                    text="\u201cadult\u201d means a person who has attained the age of 16 years",
                                ),
                                IRNode(
                                    kind=IRNodeKind.ITEM,
                                    label=None,
                                    text=(
                                        "\u201cmental disorder\u201d has the meaning given by "
                                        "section 328 of the 2003 Act; but an adult is not "
                                        "treated as suffering from mental disorder by reason only "
                                        "of conduct"
                                    ),
                                ),
                                IRNode(
                                    kind=IRNodeKind.ITEM,
                                    label=None,
                                    text="\u201cnearest relative\u201d means a relative",
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_after_definition_child_insert",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "87"), ("subsection", "1"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="TEXT_AFTER_DEFINITION_mental disorder", occurrence=0),
                replacement=(
                    "\u201cmental health officer\u201d has the meaning given by "
                    "section 329 of the 2003 Act;"
                ),
            ),
            source=_source(),
        )
    )

    subsection = executor.statute.body.children[0].children[0]
    assert subsection.text == "In this Act, unless the context otherwise requires-"
    assert len(subsection.children) == 3
    assert subsection.children[1].text == (
        "\u201cmental disorder\u201d has the meaning given by section 328 of the 2003 Act; "
        "but an adult is not treated as suffering from mental disorder by reason only of conduct "
        "\u201cmental health officer\u201d has the meaning given by section 329 of the 2003 Act;"
    )
    assert subsection.children[2].text == "\u201cnearest relative\u201d means a relative"
    assert [finding.kind for finding in adjudications] == [
        "uk_replay_after_definition_text_insert_applied"
    ]
    assert adjudications[0].detail["family"] == "text_rewrite_recovery"
    assert adjudications[0].detail["blocking"] is False
    assert adjudications[0].detail["strict_disposition"] == "record"
    assert adjudications[0].detail["source_shape"] == "after_definition_text_insert_selector"


def test_executor_applies_before_definition_insert_to_flat_definition_entry() -> None:
    """A source ``before the entry for`` insertion stays on its entry surface."""

    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="ukpga/1978/30",
        title="Interpretation Act 1978",
        body=IRNode(kind=IRNodeKind.BODY, children=()),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="1",
                children=(
                    IRNode(
                        kind=IRNodeKind.SCHEDULE_ENTRY,
                        text=(
                            "Definitions relating to the EU and the United Kingdom's withdrawal "
                            '“ The Communities ” means Euratom, the Economic Community and '
                            "the Coal and Steel Community."
                        ),
                    ),
                    IRNode(kind=IRNodeKind.SCHEDULE_ENTRY, text='“Other” means another thing.'),
                ),
            ),
        ),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_before_definition_entry_insert",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(
                path=(("schedule", "1"), ("schedule_entry", "The Communities")),
                root="supplements",
            ),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(
                    match_text="TEXT_BEFORE_DEFINITION_The Communities",
                    occurrence=0,
                ),
                replacement='“Assimilated law” means preserved law.',
            ),
            source=_source(),
        )
    )

    entry = executor.statute.supplements[0].children[0]
    assert entry.text is not None
    assert entry.text.startswith(
        "Definitions relating to the EU and the United Kingdom's withdrawal "
        '“Assimilated law” means preserved law. “ The Communities ” means'
    )
    assert executor.statute.supplements[0].children[1].text == '“Other” means another thing.'
    assert [finding.kind for finding in adjudications] == [
        "uk_replay_definition_entry_flat_target_recovered",
        "uk_replay_before_definition_text_rewrite_applied",
    ]
    assert adjudications[1].detail["source_shape"] == "flat_definition_text_selector"


def test_executor_applies_before_definition_insert_with_parenthetical_anchor() -> None:
    """A related-expression parenthetical remains part of the named entry."""

    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="ukpga/2020/1",
        title="European Union (Withdrawal Agreement) Act 2020",
        body=IRNode(kind=IRNodeKind.BODY, children=()),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="1",
                children=(
                    IRNode(
                        kind=IRNodeKind.SCHEDULE_ENTRY,
                        text=(
                            '“Exit day” (and related expressions) have the same meaning '
                            'as in the European Union (Withdrawal) Act 2018; '
                            '“Other” means another thing.'
                        ),
                    ),
                ),
            ),
        ),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_before_definition_parenthetical_insert",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(
                path=(
                    ("schedule", "1"),
                    ("schedule_entry", "Exit day"),
                ),
                root="supplements",
            ),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(
                    match_text="TEXT_BEFORE_DEFINITION_Exit day",
                    occurrence=0,
                ),
                replacement='“EU withdrawal agreement” means the agreement.',
            ),
            source=_source(),
        )
    )

    entry_text = executor.statute.supplements[0].children[0].text or ""
    assert entry_text.startswith(
        '“EU withdrawal agreement” means the agreement. “Exit day” '
        '(and related expressions) have the same meaning'
    )
    assert [finding.kind for finding in adjudications] == [
        "uk_replay_definition_entry_flat_target_recovered",
        "uk_replay_before_definition_text_rewrite_applied",
    ]
    assert adjudications[1].detail["blocking"] is False


def test_executor_withholds_ambiguous_article_variant_definition_entry() -> None:
    """A non-unique drafting-article candidate remains a blocking shape gap."""

    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="ukpga/1970/9",
        title="Taxes Management Act 1970",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="93",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="10",
                            text="In this section—",
                            attrs={
                                "source_definition_list_class": "Definition",
                            },
                            children=(
                                IRNode(
                                    kind=IRNodeKind.PARAGRAPH,
                                    text='“the filing date” means the first day;',
                                ),
                                IRNode(
                                    kind=IRNodeKind.PARAGRAPH,
                                    text='“the filing date” means the second day;',
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)
    original = executor.statute.body.children[0].children[0]

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_definition_entry_ambiguous_article_variant",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(
                path=(("section", "93"), ("subsection", "10")),
            ),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(
                    match_text="TEXT_DEFINITION_ENTRY_filing date",
                    occurrence=0,
                ),
                replacement="NEW",
            ),
            source=_source(),
        )
    )

    live = executor.statute.body.children[0].children[0]
    assert live == original
    shape_gaps = [
        item
        for item in adjudications
        if item.kind == "uk_replay_definition_entry_shape_gap"
    ]
    assert len(shape_gaps) == 1
    assert shape_gaps[0].blocking is True


def test_executor_records_definition_anchor_education_lexical_variant_recovery() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2000/6",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="58",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="1",
                            text=(
                                "\u201cannual statement of education improvement objectives\u201d "
                                "has the meaning given by section 5(2); "
                                "\u201cland\u201d includes buildings."
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_definition_anchor_education_variant",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "58"), ("subsection", "1"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(
                    match_text=(
                        "TEXT_AFTER_DEFINITION_annual statement of educational "
                        "improvement objectives"
                    ),
                    occurrence=0,
                ),
                replacement=(
                    "\u201cenforcement direction\u201d means a direction under "
                    "section 10C(1);"
                ),
            ),
            source=OperationSource(statute_id="asp/2004/12"),
        )
    )

    assert executor.statute.body.children[0].children[0].text == (
        "\u201cannual statement of education improvement objectives\u201d "
        "has the meaning given by section 5(2); "
        "\u201cenforcement direction\u201d means a direction under section 10C(1); "
        "\u201cland\u201d includes buildings."
    )
    assert [adjudication.kind for adjudication in adjudications] == [
        "uk_replay_definition_anchor_lexical_variant_recovered",
        "uk_replay_after_definition_text_insert_applied",
    ]
    assert adjudications[0].detail["family"] == "target_resolution_recovery"
    assert adjudications[0].detail["strict_disposition"] == "block"
    assert adjudications[1].detail["family"] == "text_rewrite_recovery"
    assert adjudications[1].detail["strict_disposition"] == "record"


def test_executor_applies_after_definition_insert_for_conjoined_qualified_anchor() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2000/11",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="31",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="1",
                            text=(
                                "\u201cdirected\u201d and \u201cintrusive\u201d, in relation to surveillance, "
                                "shall be construed in accordance with section 1; "
                                "\u201cordinary Surveillance Commissioner\u201d means a Commissioner;"
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_after_definition_conjoined_qualified_anchor",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "31"), ("subsection", "1"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="TEXT_AFTER_DEFINITION_intrusive", occurrence=0),
                replacement=(
                    "\u201cjoint surveillance operation\u201d means a case involving two forces;"
                ),
            ),
            source=_source(),
        )
    )

    assert executor.statute.body.children[0].children[0].text == (
        "\u201cdirected\u201d and \u201cintrusive\u201d, in relation to surveillance, "
        "shall be construed in accordance with section 1; "
        "\u201cjoint surveillance operation\u201d means a case involving two forces; "
        "\u201cordinary Surveillance Commissioner\u201d means a Commissioner;"
    )
    assert [row.kind for row in adjudications] == [
        "uk_replay_definition_anchor_qualifier_phrase_normalized",
        "uk_replay_definition_anchor_conjoined_term_normalized",
        "uk_replay_after_definition_text_insert_applied",
    ]
    assert adjudications[0].detail["family"] == "target_resolution_recovery"
    assert adjudications[0].detail["strict_disposition"] == "record"
    assert adjudications[1].detail["family"] == "target_resolution_recovery"
    assert adjudications[1].detail["strict_disposition"] == "record"
    assert adjudications[2].detail["family"] == "text_rewrite_recovery"
    assert adjudications[2].detail["strict_disposition"] == "record"


def test_executor_does_not_apply_after_definition_insert_for_unbounded_conjoined_anchor() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2000/11",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="31",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="1",
                            text=(
                                "The words directed and intrusive appear in prose; "
                                "\u201cordinary Surveillance Commissioner\u201d means a Commissioner;"
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_after_definition_unbounded_conjoined_anchor",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "31"), ("subsection", "1"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="TEXT_AFTER_DEFINITION_intrusive", occurrence=0),
                replacement="\u201cjoint surveillance operation\u201d means a case;",
            ),
            source=_source(),
        )
    )

    assert executor.statute.body.children[0].children[0].text == (
        "The words directed and intrusive appear in prose; "
        "\u201cordinary Surveillance Commissioner\u201d means a Commissioner;"
    )
    assert [row.kind for row in adjudications] == ["uk_replay_text_match_synthetic_selector_gap"]


def test_executor_normalizes_space_before_nested_quote_in_text_match() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2000/4",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="50",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="4",
                            text=(
                                "The Commission shall nominate a medical practitioner "
                                "(the\u201cnominated medical practitioner\u201d) from the list."
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_nested_quote_spacing_text_match",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "50"), ("subsection", "4"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(
                    match_text=(
                        "a medical practitioner (the \u201cnominated medical practitioner\u201d)"
                    ),
                    occurrence=0,
                ),
                replacement="a practitioner (the \u201cnominated practitioner\u201d)",
            ),
            source=_source(),
        )
    )

    assert executor.statute.body.children[0].children[0].text == (
        "The Commission shall nominate a practitioner (the \u201cnominated practitioner\u201d) "
        "from the list."
    )
    assert [adjudication.kind for adjudication in adjudications] == [
        "uk_replay_text_match_punctuation_space_normalized"
    ]
    assert adjudications[0].detail["strict_disposition"] == "record"


def test_replay_prepare_blocks_same_source_ordinal_patch_overlapping_broader_selector() -> None:
    statute = IRStatute(
        statute_id="asp/2000/4",
        title="Adults with Incapacity (Scotland) Act 2000",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="50",
                    text="",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="4",
                            text=(
                                "Where the medical practitioner primarily responsible for the "
                                "medical treatment of the adult has nominated a medical "
                                "practitioner (the \u201cnominated medical practitioner\u201d) from the list."
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    target = LegalAddress(path=(("section", "50"), ("subsection", "4")))
    source = OperationSource(statute_id="asp/2005/13", effective="2005-12-19")
    ops = [
        LegalOperation(
            op_id="uk_test_overlap_broad_first",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=target,
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(
                    match_text=(
                        "medical practitioner primarily responsible for the medical treatment "
                        "of the adult"
                    ),
                    occurrence=0,
                ),
                replacement="person who issued the certificate",
            ),
            source=source,
        ),
        LegalOperation(
            op_id="uk_test_overlap_short_ordinal",
            sequence=2,
            action=StructuralAction.TEXT_PATCH,
            target=target,
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="medical practitioner", occurrence=2),
                replacement="person who issued the certificate",
            ),
            source=source,
        ),
        LegalOperation(
            op_id="uk_test_overlap_broader_nested",
            sequence=3,
            action=StructuralAction.TEXT_PATCH,
            target=target,
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(
                    match_text="a medical practitioner (the \u201cnominated medical practitioner\u201d)",
                    occurrence=0,
                ),
                replacement="a practitioner (the \u201cnominated practitioner\u201d)",
            ),
            source=source,
        ),
    ]
    adjudications: list[CompileAdjudication] = []

    replayed = replay_uk_ops(statute, ops, adjudications_out=adjudications)

    text = replayed.body.children[0].children[0].text
    assert "person who issued the certificate" in text
    assert "a practitioner (the \u201cnominated practitioner\u201d)" in text
    assert "nominated medical practitioner" not in text
    assert [adjudication.kind for adjudication in adjudications] == [
        "uk_replay_same_source_text_patch_overlap_blocked"
    ]
    assert adjudications[0].detail["strict_disposition"] == "block"


def test_replay_prepare_allows_same_source_disjoint_ordinal_patch() -> None:
    statute = IRStatute(
        statute_id="asp/2001/2",
        title="Transport (Scotland) Act 2001",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="47",
                    text="",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="1",
                            text=(
                                "Alpha quality partnership scheme, beta quality contract scheme "
                                "gamma ticketing scheme delta scheme epsilon scheme."
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    target = LegalAddress(path=(("section", "47"), ("subsection", "1")))
    source = OperationSource(statute_id="asp/2019/17", effective="2023-12-04")
    ops = [
        LegalOperation(
            op_id="uk_test_disjoint_broad_first",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=target,
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="quality partnership scheme,", occurrence=0),
                replacement="partnership scheme",
            ),
            source=source,
        ),
        LegalOperation(
            op_id="uk_test_disjoint_broad_second",
            sequence=2,
            action=StructuralAction.TEXT_PATCH,
            target=target,
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="quality contract scheme", occurrence=0),
                replacement="franchising framework",
            ),
            source=source,
        ),
        LegalOperation(
            op_id="uk_test_disjoint_ordinal",
            sequence=3,
            action=StructuralAction.TEXT_PATCH,
            target=target,
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="scheme", occurrence=4),
                replacement="scheme or framework",
            ),
            source=source,
        ),
    ]
    adjudications: list[CompileAdjudication] = []

    replayed = replay_uk_ops(statute, ops, adjudications_out=adjudications)

    text = replayed.body.children[0].children[0].text
    assert "partnership scheme" in text
    assert "franchising framework" in text
    assert "delta scheme or framework" in text
    assert "epsilon scheme." in text
    assert [adjudication.kind for adjudication in adjudications] == [
        "uk_replay_same_source_text_patch_overlap_disjoint"
    ]
    assert adjudications[0].detail["blocking"] is False
    assert adjudications[0].detail["strict_disposition"] == "record"
    assert adjudications[0].detail["ordered_before_op_ids"] == (
        "uk_test_disjoint_broad_first",
        "uk_test_disjoint_broad_second",
    )


def test_replay_prepare_preserves_duplicate_effect_id_structural_ops_with_text_before_edges() -> None:
    statute = IRStatute(
        statute_id="asp/2000/4",
        title="Adults with Incapacity (Scotland) Act 2000",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="47",
                    text="",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="1",
                            text="alpha ticketing scheme beta quality partnership scheme gamma scheme",
                        ),
                    ),
                ),
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="87",
                    text="",
                    children=(
                        IRNode(kind=IRNodeKind.SUBSECTION, label="2", text="two"),
                        IRNode(kind=IRNodeKind.SUBSECTION, label="3", text="three"),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    source = OperationSource(statute_id="asp/2003/13", effective="2005-10-05")
    target_text = LegalAddress(path=(("section", "47"), ("subsection", "1")))
    ops = [
        LegalOperation(
            op_id="uk_test_disjoint_ordinal",
            sequence=0,
            action=StructuralAction.TEXT_PATCH,
            target=target_text,
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="scheme", occurrence=1),
                replacement="scheme or framework",
            ),
            source=source,
        ),
        LegalOperation(
            op_id="uk_test_broad_scheme",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=target_text,
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="quality partnership scheme", occurrence=0),
                replacement="partnership scheme",
            ),
            source=source,
        ),
        LegalOperation(
            op_id="uk_test_same_effect",
            sequence=2,
            action=StructuralAction.REPEAL,
            target=LegalAddress(path=(("section", "87"), ("subsection", "2"))),
            source=source,
        ),
        LegalOperation(
            op_id="uk_test_same_effect",
            sequence=3,
            action=StructuralAction.REPEAL,
            target=LegalAddress(path=(("section", "87"), ("subsection", "3"))),
            source=source,
        ),
    ]

    prepared = _prepare_replay_uk_ops(ops, base_ir=statute)

    assert [str(op.target) for op in prepared.accepted_ops] == [
        "section:47/subsection:1",
        "section:47/subsection:1",
        "section:87/subsection:2",
        "section:87/subsection:3",
    ]

    adjudications: list[CompileAdjudication] = []
    replayed = replay_uk_ops(statute, ops, adjudications_out=adjudications)

    section_87 = replayed.body.children[1]
    assert section_87.kind is IRNodeKind.SECTION
    assert section_87.children == ()
    assert "uk_replay_same_source_text_patch_overlap_disjoint" in {
        adjudication.kind for adjudication in adjudications
    }
    assert "uk_replay_repealed_target_gap" not in {adjudication.kind for adjudication in adjudications}


def test_executor_observes_descendant_repeal_after_prior_parent_repeal() -> None:
    statute = IRStatute(
        statute_id="asp/2000/4",
        title="Adults with Incapacity (Scotland) Act 2000",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="38",
                    text="",
                    children=(
                        IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="one"),
                        IRNode(kind=IRNodeKind.SUBSECTION, label="4", text="four"),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    ops = [
        LegalOperation(
            op_id="uk_test_repeal_section_38",
            sequence=0,
            action=StructuralAction.REPEAL,
            target=LegalAddress(path=(("section", "38"),)),
            source=OperationSource(statute_id="asp/2001/8"),
        ),
        LegalOperation(
            op_id="uk_test_repeal_section_38_4",
            sequence=1,
            action=StructuralAction.REPEAL,
            target=LegalAddress(path=(("section", "38"), ("subsection", "4"))),
            source=OperationSource(statute_id="asp/2003/13"),
        ),
    ]
    adjudications: list[CompileAdjudication] = []

    replayed = replay_uk_ops(statute, ops, adjudications_out=adjudications)

    assert replayed.body.children == ()
    assert [adjudication.kind for adjudication in adjudications] == [
        "uk_replay_repeal_target_already_absent_observed"
    ]
    assert adjudications[0].detail["blocking"] is False
    assert adjudications[0].detail["strict_disposition"] == "record"
    assert adjudications[0].detail["quirks_disposition"] == "record"
    assert adjudications[0].detail["reason_code"] == "target_previously_repealed"


def test_executor_applies_before_definition_insert_at_explicit_definition_anchor() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="ukpga/2024/21",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="17",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="6",
                            text=(
                                "\u201centitled to practise\u201d means authorised; "
                                "\u201cqualified lawyer\u201d means a lawyer;"
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_before_definition_insert",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "17"), ("subsection", "6"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(
                    match_text="TEXT_BEFORE_DEFINITION_entitled to practise",
                    occurrence=0,
                ),
                replacement=(
                    "\u201cCriminal Injuries Compensation Scheme\u201d means a scheme;"
                ),
            ),
            source=_source(),
        )
    )

    assert executor.statute.body.children[0].children[0].text == (
        "\u201cCriminal Injuries Compensation Scheme\u201d means a scheme; "
        "\u201centitled to practise\u201d means authorised; "
        "\u201cqualified lawyer\u201d means a lawyer;"
    )
    assert [finding.kind for finding in adjudications] == [
        "uk_replay_before_definition_text_rewrite_applied"
    ]
    assert adjudications[0].detail["text_match"] == "TEXT_BEFORE_DEFINITION_entitled to practise"
    assert adjudications[0].detail["family"] == "text_rewrite_recovery"
    assert adjudications[0].detail["blocking"] is False
    assert adjudications[0].detail["strict_disposition"] == "record"
    assert adjudications[0].detail["source_shape"] == "flat_definition_text_selector"


def test_executor_applies_definition_final_punctuation_rewrite_at_named_anchor() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="ukpga/2000/27",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="105",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="10",
                            text=(
                                "\u201cREMIT requirement\u201d has the same meaning as "
                                "in the REMIT Regulations. "
                                "\u201cexisting\u201d means existing text;"
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    op = LegalOperation(
        op_id="uk_test_definition_final_punctuation",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(("section", "105"), ("subsection", "10"))),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(
                match_text=f"TEXT_IN_DEFINITION_REMIT requirement{US}FINAL_PUNCT{US}.",
                occurrence=0,
            ),
            replacement=";",
        ),
    )

    replayed = replay_uk_ops(statute, [op], adjudications_out=adjudications)

    subsection = replayed.body.children[0].children[0]
    assert subsection.text == (
        "\u201cREMIT requirement\u201d has the same meaning as in the REMIT Regulations; "
        "\u201cexisting\u201d means existing text;"
    )
    assert [adjudication.kind for adjudication in adjudications] == [
        "uk_replay_in_definition_final_punctuation_text_rewrite_applied"
    ]
    assert adjudications[0].detail["source_shape"] == (
        "in_definition_final_punctuation_selector"
    )


def test_executor_applies_before_definition_insert_when_term_has_comma_qualifier() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="ukpga/2024/21",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="17",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="6",
                            text=(
                                "In this section— "
                                "\u201centitled to practise\u201d, in relation to a regulated profession, "
                                "is to be read in accordance with section 19(2); "
                                "\u201cqualified lawyer\u201d means a lawyer;"
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_before_definition_insert_comma_qualifier",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "17"), ("subsection", "6"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(
                    match_text="TEXT_BEFORE_DEFINITION_entitled to practise",
                    occurrence=0,
                ),
                replacement=(
                    "\u201cCriminal Injuries Compensation Scheme\u201d means a scheme;"
                ),
            ),
            source=_source(),
        )
    )

    assert executor.statute.body.children[0].children[0].text == (
        "In this section— "
        "\u201cCriminal Injuries Compensation Scheme\u201d means a scheme; "
        "\u201centitled to practise\u201d, in relation to a regulated profession, "
        "is to be read in accordance with section 19(2); "
        "\u201cqualified lawyer\u201d means a lawyer;"
    )
    assert [finding.kind for finding in adjudications] == [
        "uk_replay_before_definition_text_rewrite_applied"
    ]


def test_executor_blocks_before_definition_insert_when_target_has_children() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="ukpga/2024/21",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="17",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="6",
                            text="Definitions.",
                            children=(
                                IRNode(
                                    kind=IRNodeKind.PARAGRAPH,
                                    label="a",
                                    text="\u201centitled to practise\u201d means authorised;",
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_before_definition_insert_with_children",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "17"), ("subsection", "6"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(
                    match_text="TEXT_BEFORE_DEFINITION_entitled to practise",
                    occurrence=0,
                ),
                replacement="\u201cCriminal Injuries Compensation Scheme\u201d means a scheme;",
            ),
            source=_source(),
        )
    )

    subsection = executor.statute.body.children[0].children[0]
    assert subsection.text == "Definitions."
    assert [child.label for child in subsection.children] == ["a"]
    assert [finding.kind for finding in adjudications] == ["uk_replay_text_match_synthetic_selector_gap"]
    assert adjudications[0].detail["text_match"] == "TEXT_BEFORE_DEFINITION_entitled to practise"
    assert adjudications[0].detail["blocking"] is True
    assert adjudications[0].detail["strict_disposition"] == "block"


def test_executor_applies_after_definition_insert_to_comma_separated_definition_list() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2002/11",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="23",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="1",
                            text=(
                                "In this Act, unless the context otherwise requires— "
                                "“action” includes failure to act, "
                                "“the Ombudsman” means the Scottish Public Services Ombudsman, "
                                "“request” means a request for a review,"
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_after_definition_insert_comma_list",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "23"), ("subsection", "1"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(
                    match_text="TEXT_AFTER_DEFINITION_the Ombudsman",
                    occurrence=0,
                ),
                replacement=(
                    "\u201c the Ombudsman's functions \u201d includes the Ombudsman's functions "
                    "under the 2015 Act,"
                ),
            ),
            source=_source(),
        )
    )

    assert executor.statute.body.children[0].children[0].text == (
        "In this Act, unless the context otherwise requires— "
        "“action” includes failure to act, "
        "“the Ombudsman” means the Scottish Public Services Ombudsman, "
        "“ the Ombudsman's functions ” includes the Ombudsman's functions under the 2015 Act, "
        "“request” means a request for a review,"
    )
    assert [finding.kind for finding in adjudications] == [
        "uk_replay_after_definition_text_insert_applied"
    ]
    assert adjudications[0].detail["family"] == "text_rewrite_recovery"
    assert adjudications[0].detail["blocking"] is False
    assert adjudications[0].detail["strict_disposition"] == "record"
    assert adjudications[0].detail["source_shape"] == "after_definition_text_insert_selector"


def test_executor_applies_at_end_definition_insert_to_named_definition_only() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2002/11",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="23",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="1",
                            text=(
                                "In this Act— "
                                "“person aggrieved” means a person who has made a complaint, "
                                "“request” means a request for a review,"
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_in_definition_at_end_insert",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "23"), ("subsection", "1"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(
                    match_text="TEXT_IN_DEFINITION_person aggrieved\x1fAT_END",
                    occurrence=0,
                ),
                replacement="or (as the case may be) section 6A(5)",
            ),
            source=_source(),
        )
    )

    assert executor.statute.body.children[0].children[0].text == (
        "In this Act— "
        "“person aggrieved” means a person who has made a complaint "
        "or (as the case may be) section 6A(5), "
        "“request” means a request for a review,"
    )
    assert [finding.kind for finding in adjudications] == [
        "uk_replay_in_definition_at_end_text_rewrite_applied"
    ]
    assert adjudications[0].detail["text_match"] == "TEXT_IN_DEFINITION_person aggrieved\x1fAT_END"
    assert adjudications[0].detail["family"] == "text_rewrite_recovery"
    assert adjudications[0].detail["blocking"] is False
    assert adjudications[0].detail["strict_disposition"] == "record"
    assert adjudications[0].detail["source_shape"] == "definition_at_end_selector"


def test_executor_applies_definition_child_repeal_without_bare_term_deletion() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="ukpga/2020/12",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="42",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="2",
                            text=(
                                "\u201crelevant provision\u201d means section 39(1); "
                                "section 40(1); section 41(1); section 42(1); "
                                "\u201cother provision\u201d means paragraph (d);"
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_definition_child_repeal",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "42"), ("subsection", "2"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.DELETE,
                selector=TextSelector(
                    match_text="TEXT_DEFINITION_CHILD_PARAGRAPH_relevant provision\x1fd",
                    occurrence=0,
                ),
            ),
            source=_source(),
        )
    )

    assert executor.statute.body.children[0].children[0].text == (
        "\u201crelevant provision\u201d means section 39(1); "
        "section 40(1); section 41(1); "
        "\u201cother provision\u201d means paragraph (d);"
    )
    assert [finding.kind for finding in adjudications] == [
        "uk_replay_definition_child_flat_ordinal_text_rewrite_applied"
    ]
    assert adjudications[0].detail["family"] == "text_rewrite_recovery"
    assert adjudications[0].detail["blocking"] is False
    assert adjudications[0].detail["strict_disposition"] == "record"
    assert adjudications[0].detail["source_shape"] == "flat_definition_child_ordinal_selector"


def test_executor_applies_flat_definition_child_with_sibling_schedule_entries() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="ukpga/1978/30",
        title="Interpretation Act 1978",
        body=IRNode(kind=IRNodeKind.BODY, children=()),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="1",
                children=(
                    IRNode(
                        kind=IRNodeKind.SCHEDULE_ENTRY,
                        text=(
                            '" Committed for trial " means—\n\n\n\n'
                            "in relation to England and Wales, committed in custody "
                            "or on bail by a magistrates' court; [1889]\n\n\n\n"
                            "in relation to Northern Ireland, committed in custody "
                            "or on bail by a magistrates' court. [1979]"
                        ),
                        attrs={"definition_term": "Committed for trial"},
                    ),
                    IRNode(
                        kind=IRNodeKind.SCHEDULE_ENTRY,
                        text='"Other term" means another value;',
                        attrs={"definition_term": "Other term"},
                    ),
                ),
            ),
        ),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_flat_definition_child_with_sibling",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("schedule", "1"),), root="supplements"),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.DELETE,
                selector=TextSelector(
                    match_text="TEXT_DEFINITION_CHILD_PARAGRAPH_Committed for trial\x1fa",
                    occurrence=0,
                ),
            ),
            source=_source(),
        )
    )

    first, second = executor.statute.supplements[0].children
    assert "England and Wales" not in (first.text or "")
    assert "Northern Ireland" in (first.text or "")
    assert second.text == '"Other term" means another value;'
    assert [finding.kind for finding in adjudications] == [
        "uk_replay_definition_child_flat_ordinal_text_rewrite_applied"
    ]


def test_executor_applies_definition_child_repeal_to_preserved_ordered_list_child() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="ukpga/2020/12",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="42",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="2",
                            text="\u201crelevant provision\u201d means-",
                            children=(
                                IRNode(
                                    kind=IRNodeKind.ITEM,
                                    label=None,
                                    text="section 13(2),",
                                    attrs={
                                        "source_rule_id": "uk_definition_ordered_list_child_preserved",
                                        "definition_term": "relevant provision",
                                        "definition_child_label": "a",
                                    },
                                ),
                                IRNode(
                                    kind=IRNodeKind.ITEM,
                                    label=None,
                                    text="paragraph 1(3) or 18(1) of Schedule 11.",
                                    attrs={
                                        "source_rule_id": "uk_definition_ordered_list_child_preserved",
                                        "definition_term": "relevant provision",
                                        "definition_child_label": "d",
                                    },
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_definition_child_repeal_preserved_ordered_list",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "42"), ("subsection", "2"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.DELETE,
                selector=TextSelector(
                    match_text="TEXT_DEFINITION_CHILD_PARAGRAPH_relevant provision\x1fd",
                    occurrence=0,
                ),
            ),
            source=_source(),
        )
    )

    subsection = executor.statute.body.children[0].children[0]
    assert [child.attrs["definition_child_label"] for child in subsection.children] == ["a"]
    assert subsection.text == "\u201crelevant provision\u201d means-"
    assert [finding.kind for finding in adjudications] == [
        "uk_replay_definition_child_structured_text_rewrite_applied"
    ]
    assert adjudications[0].detail["family"] == "text_rewrite_recovery"
    assert adjudications[0].detail["blocking"] is False
    assert adjudications[0].detail["strict_disposition"] == "record"
    assert adjudications[0].detail["source_shape"] == "structured_definition_child_selector"


def test_executor_removes_connector_from_preceding_child_before_definition_child_repeal() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="ukpga/2020/17",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="46",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="2",
                            text="definition carrier",
                            children=(
                                IRNode(
                                    kind=IRNodeKind.PARAGRAPH,
                                    label="b",
                                    text="a preceding failure, or",
                                    attrs={
                                        "definition_term": "relevant failure",
                                        "definition_child_label": "b",
                                        "source_rule_id": "uk_definition_ordered_list_child_preserved",
                                    },
                                ),
                                IRNode(
                                    kind=IRNodeKind.PARAGRAPH,
                                    label="c",
                                    text="a later failure.",
                                    attrs={
                                        "definition_term": "relevant failure",
                                        "definition_child_label": "c",
                                        "source_rule_id": "uk_definition_ordered_list_child_preserved",
                                    },
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)
    target = LegalAddress(path=(("section", "46"), ("subsection", "2")))

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_definition_child_preceding_connector",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=target,
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.DELETE,
                selector=TextSelector(
                    match_text=(
                        "TEXT_DEFINITION_CHILD_PARAGRAPH_relevant failure"
                        "\x1fc\x1fBEFORE_FINAL\x1for"
                    ),
                    occurrence=0,
                ),
            ),
            source=_source(),
        )
    )
    executor.apply_op(
        LegalOperation(
            op_id="uk_test_definition_child_repeal_after_connector",
            sequence=2,
            action=StructuralAction.TEXT_PATCH,
            target=target,
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.DELETE,
                selector=TextSelector(
                    match_text="TEXT_DEFINITION_CHILD_PARAGRAPH_relevant failure\x1fc",
                    occurrence=0,
                ),
            ),
            source=_source(),
        )
    )

    subsection = executor.statute.body.children[0].children[0]
    assert [(child.label, child.text) for child in subsection.children] == [
        ("b", "a preceding failure,"),
    ]
    assert [finding.kind for finding in adjudications] == [
        "uk_replay_definition_child_preceding_connector_rewrite_applied",
        "uk_replay_definition_child_structured_text_rewrite_applied",
    ]


def test_executor_rejects_preceding_connector_when_sibling_definition_term_differs() -> None:
    adjudications: list[CompileAdjudication] = []
    preceding = IRNode(
        kind=IRNodeKind.PARAGRAPH,
        label="b",
        text="an unrelated item, or",
        attrs={
            "definition_term": "other term",
            "definition_child_label": "b",
        },
    )
    deleted = IRNode(
        kind=IRNodeKind.PARAGRAPH,
        label="c",
        text="the relevant item.",
        attrs={
            "definition_term": "relevant failure",
            "definition_child_label": "c",
        },
    )
    statute = IRStatute(
        statute_id="ukpga/2020/17",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="46",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="2",
                            children=(preceding, deleted),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)
    executor.apply_op(
        LegalOperation(
            op_id="uk_test_definition_child_preceding_connector_wrong_term",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "46"), ("subsection", "2"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.DELETE,
                selector=TextSelector(
                    match_text=(
                        "TEXT_DEFINITION_CHILD_PARAGRAPH_relevant failure"
                        "\x1fc\x1fBEFORE_FINAL\x1for"
                    ),
                    occurrence=0,
                ),
            ),
            source=_source(),
        )
    )

    children = executor.statute.body.children[0].children[0].children
    assert [(child.label, child.text) for child in children] == [
        ("b", "an unrelated item, or"),
        ("c", "the relevant item."),
    ]
    assert "uk_replay_definition_child_preceding_connector_rewrite_applied" not in {
        finding.kind for finding in adjudications
    }


def test_executor_applies_definition_child_substitution_inside_definition_entry() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="ukpga/2022/32",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="36",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="1",
                            text=(
                                "\u201creview partner\u201d means a local authority; "
                                "a clinical commissioning group; "
                                "a Health Authority; a person; "
                                "\u201cother\u201d means another value;"
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_definition_child_substitution",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "36"), ("subsection", "1"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(
                    match_text="TEXT_DEFINITION_CHILD_PARAGRAPH_review partner\x1fc",
                    occurrence=0,
                ),
                replacement="an integrated care board, or",
            ),
            source=_source(),
        )
    )

    assert executor.statute.body.children[0].children[0].text == (
        "\u201creview partner\u201d means a local authority; "
        "a clinical commissioning group; an integrated care board, or; "
        "a person; \u201cother\u201d means another value;"
    )
    assert [finding.kind for finding in adjudications] == [
        "uk_replay_definition_child_flat_ordinal_text_rewrite_applied"
    ]
    assert adjudications[0].detail["family"] == "text_rewrite_recovery"
    assert adjudications[0].detail["blocking"] is False
    assert adjudications[0].detail["strict_disposition"] == "record"
    assert adjudications[0].detail["source_shape"] == "flat_definition_child_ordinal_selector"


def test_executor_inserts_source_carried_definition_children_after_anchor() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2001/2",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="82",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="1",
                            text="“local transport authority” means-",
                            children=(
                                IRNode(
                                    kind=IRNodeKind.ITEM,
                                    label=None,
                                    text="a local authority; or",
                                    attrs={
                                        "source_rule_id": "uk_definition_ordered_list_child_preserved",
                                        "definition_term": "local transport authority",
                                        "definition_child_label": "a",
                                    },
                                ),
                                IRNode(
                                    kind=IRNodeKind.ITEM,
                                    label=None,
                                    text="the Strathclyde Passenger Transport Authority;",
                                    attrs={
                                        "source_rule_id": "uk_definition_ordered_list_child_preserved",
                                        "definition_term": "local transport authority",
                                        "definition_child_label": "b",
                                    },
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_source_carried_definition_child_insert",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "82"), ("subsection", "1"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(
                    match_text="TEXT_AFTER_DEFINITION_PARAGRAPH_local transport authority_AFTER_a",
                    occurrence=0,
                ),
                replacement=(
                    "aa the Shetland Transport Partnership; "
                    "ab the South-West of Scotland Transport Partnership; ,"
                ),
            ),
            source=_source(),
        )
    )

    subsection = executor.statute.body.children[0].children[0]
    assert [child.attrs["definition_child_label"] for child in subsection.children] == [
        "a",
        "aa",
        "ab",
        "b",
    ]
    assert [child.text for child in subsection.children] == [
        "a local authority; or",
        "the Shetland Transport Partnership;",
        "the South-West of Scotland Transport Partnership;",
        "the Strathclyde Passenger Transport Authority;",
    ]
    assert [finding.kind for finding in adjudications] == [
        "uk_replay_after_definition_child_structured_insert_applied"
    ]
    assert adjudications[0].detail["family"] == "text_rewrite_recovery"
    assert adjudications[0].detail["blocking"] is False
    assert adjudications[0].detail["strict_disposition"] == "record"
    assert (
        adjudications[0].detail["source_shape"]
        == "structured_after_definition_child_insert_selector"
    )


def test_executor_inserts_definition_child_and_appends_anchor_connector() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2001/2",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="82",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="1",
                            text="“local transport authority” means-",
                            children=(
                                IRNode(
                                    kind=IRNodeKind.ITEM,
                                    label=None,
                                    text="the Strathclyde Passenger Transport Authority",
                                    attrs={
                                        "source_rule_id": "uk_definition_ordered_list_child_preserved",
                                        "definition_term": "local transport authority",
                                        "definition_child_label": "b",
                                    },
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_source_carried_definition_child_insert_suffix",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "82"), ("subsection", "1"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(
                    match_text="TEXT_AFTER_DEFINITION_PARAGRAPH_local transport authority_AFTER_b",
                    occurrence=0,
                ),
                replacement="; or c the West of Scotland Transport Partnership; .",
            ),
            source=_source(),
        )
    )

    subsection = executor.statute.body.children[0].children[0]
    assert [child.attrs["definition_child_label"] for child in subsection.children] == [
        "b",
        "c",
    ]
    assert [child.text for child in subsection.children] == [
        "the Strathclyde Passenger Transport Authority ; or",
        "the West of Scotland Transport Partnership;",
    ]
    assert [finding.kind for finding in adjudications] == [
        "uk_replay_after_definition_child_structured_insert_applied"
    ]
    assert adjudications[0].detail["family"] == "text_rewrite_recovery"
    assert adjudications[0].detail["blocking"] is False
    assert adjudications[0].detail["strict_disposition"] == "record"
    assert (
        adjudications[0].detail["source_shape"]
        == "structured_after_definition_child_insert_selector"
    )


def test_executor_scopes_source_carried_anchor_insert_to_definition_entry() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2001/2",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="82",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="1",
                            text=(
                                "“local authority” means a council; "
                                "“local transport strategy” means the strategy prepared by authority;"
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_scoped_definition_anchor_insert",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "82"), ("subsection", "1"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(
                    match_text=(
                        "TEXT_IN_DEFINITION_local transport strategy"
                        f"{US}AFTER{US}"
                        "authority"
                    ),
                    occurrence=0,
                ),
                replacement="authority; or b a local traffic authority,",
            ),
            source=_source(),
        )
    )

    subsection = executor.statute.body.children[0].children[0]
    assert subsection.text == (
        "“local authority” means a council; “local transport strategy” means "
        "the strategy prepared by authority; or b a local traffic authority,;"
    )
    assert [finding.kind for finding in adjudications] == [
        "uk_replay_in_definition_after_anchor_text_rewrite_applied"
    ]
    assert adjudications[0].detail["family"] == "text_rewrite_recovery"
    assert adjudications[0].detail["blocking"] is False
    assert adjudications[0].detail["strict_disposition"] == "record"
    assert adjudications[0].detail["source_shape"] == "definition_after_anchor_selector"


def test_executor_applies_definition_scoped_from_to_range() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2001/2",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="82",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="1",
                            text=(
                                "In this Act— “charging scheme” means a scheme made under this Act; "
                                "“local transport strategy” means the strategy prepared by authority "
                                "in accordance with section 79 of this Act; "
                                "“local authority” means a council;"
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_definition_scoped_from_to_range",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "82"), ("subsection", "1"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.DELETE,
                selector=TextSelector(
                    match_text=(
                        "TEXT_IN_DEFINITION_local transport strategy"
                        f"{US}FROM{US}"
                        f"in{US}TO{US}Act"
                    ),
                    occurrence=1,
                ),
            ),
            source=_source(),
        )
    )

    subsection = executor.statute.body.children[0].children[0]
    assert subsection.text == (
        "In this Act— “charging scheme” means a scheme made under this Act; "
        "“local transport strategy” means the strategy prepared by authority ; "
        "“local authority” means a council;"
    )
    assert [finding.kind for finding in adjudications] == [
        "uk_replay_in_definition_range_text_rewrite_applied"
    ]
    assert adjudications[0].detail["family"] == "text_rewrite_recovery"
    assert adjudications[0].detail["blocking"] is False
    assert adjudications[0].detail["strict_disposition"] == "record"
    assert adjudications[0].detail["source_shape"] == "definition_range_selector"


def test_executor_applies_definition_child_scoped_word_omission() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2001/2",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="82",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="1",
                            text="“local transport authority” means-",
                            children=(
                                IRNode(
                                    kind=IRNodeKind.ITEM,
                                    label=None,
                                    text="a local authority; or",
                                    attrs={
                                        "source_rule_id": "uk_definition_ordered_list_child_preserved",
                                        "definition_term": "local transport authority",
                                        "definition_child_label": "a",
                                    },
                                ),
                                IRNode(
                                    kind=IRNodeKind.ITEM,
                                    label=None,
                                    text="the Strathclyde Passenger Transport Authority;",
                                    attrs={
                                        "source_rule_id": "uk_definition_ordered_list_child_preserved",
                                        "definition_term": "local transport authority",
                                        "definition_child_label": "b",
                                    },
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_definition_child_scoped_word_omission",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "82"), ("subsection", "1"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.DELETE,
                selector=TextSelector(
                    match_text=(
                        "TEXT_IN_DEFINITION_CHILD_PARAGRAPH_local transport authority"
                        f"{US}a{US}"
                        "or"
                    ),
                    occurrence=0,
                ),
            ),
            source=_source(),
        )
    )

    subsection = executor.statute.body.children[0].children[0]
    assert [child.text for child in subsection.children] == [
        "a local authority;",
        "the Strathclyde Passenger Transport Authority;",
    ]
    assert [finding.kind for finding in adjudications] == [
        "uk_replay_in_definition_child_structured_text_rewrite_applied"
    ]
    assert adjudications[0].detail["family"] == "text_rewrite_recovery"
    assert adjudications[0].detail["blocking"] is False
    assert adjudications[0].detail["strict_disposition"] == "record"
    assert adjudications[0].detail["source_shape"] == "structured_in_definition_child_selector"


def test_executor_applies_definition_child_scoped_word_omission_to_flat_entry() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2001/2",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="82",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="1",
                            text=(
                                "“local transport authority” means a local authority; "
                                "or the Strathclyde Passenger Transport Authority;"
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_definition_child_scoped_word_omission_flat",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "82"), ("subsection", "1"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.DELETE,
                selector=TextSelector(
                    match_text=(
                        "TEXT_IN_DEFINITION_CHILD_PARAGRAPH_local transport authority"
                        f"{US}a{US}"
                        "or"
                    ),
                    occurrence=0,
                ),
            ),
            source=_source(),
        )
    )

    subsection = executor.statute.body.children[0].children[0]
    assert subsection.text == (
        "“local transport authority” means a local authority; the Strathclyde "
        "Passenger Transport Authority;"
    )
    assert [finding.kind for finding in adjudications] == [
        "uk_replay_in_definition_child_flat_ordinal_text_rewrite_applied"
    ]
    assert adjudications[0].detail["family"] == "text_rewrite_recovery"
    assert adjudications[0].detail["blocking"] is False
    assert adjudications[0].detail["strict_disposition"] == "record"
    assert adjudications[0].detail["source_shape"] == "flat_in_definition_child_ordinal_selector"


def test_executor_applies_definition_child_scoped_after_insert_to_structured_entry() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2001/2",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="48",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="1",
                            text="“relevant general policies” means-",
                            children=(
                                IRNode(
                                    kind=IRNodeKind.ITEM,
                                    label=None,
                                    text="where the authority is a local authority, policies;",
                                    attrs={
                                        "source_rule_id": "uk_definition_ordered_list_child_preserved",
                                        "definition_term": "relevant general policies",
                                        "definition_child_label": "a",
                                    },
                                ),
                                IRNode(
                                    kind=IRNodeKind.ITEM,
                                    label=None,
                                    text="where the authority is another body, policies;",
                                    attrs={
                                        "source_rule_id": "uk_definition_ordered_list_child_preserved",
                                        "definition_term": "relevant general policies",
                                        "definition_child_label": "b",
                                    },
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_definition_child_scoped_after_insert_structured",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "48"),)),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(
                    match_text=(
                        "TEXT_IN_DEFINITION_CHILD_PARAGRAPH_relevant general policies"
                        f"{US}a{US}AFTER{US}"
                        "authority"
                    ),
                    occurrence=2,
                ),
                replacement="authority (i) ",
            ),
            source=_source(),
        )
    )

    subsection = executor.statute.body.children[0].children[0]
    assert [child.text for child in subsection.children] == [
        "where the authority is a local authority (i) , policies;",
        "where the authority is another body, policies;",
    ]
    assert [finding.kind for finding in adjudications] == [
        "uk_replay_in_definition_child_structured_text_rewrite_applied"
    ]
    assert adjudications[0].detail["family"] == "text_rewrite_recovery"
    assert adjudications[0].detail["blocking"] is False
    assert adjudications[0].detail["strict_disposition"] == "record"
    assert adjudications[0].detail["source_shape"] == "structured_in_definition_child_selector"


def test_executor_applies_definition_child_scoped_at_end_insert_to_structured_entry() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2001/2",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="48",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="1",
                            text="“relevant general policies” means-",
                            children=(
                                IRNode(
                                    kind=IRNodeKind.ITEM,
                                    label=None,
                                    text=(
                                        "where the authority is a local authority (i), "
                                        "policies under section 63;"
                                    ),
                                    attrs={
                                        "source_rule_id": "uk_definition_ordered_list_child_preserved",
                                        "definition_term": "relevant general policies",
                                        "definition_child_label": "a",
                                    },
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_definition_child_scoped_at_end_insert_structured",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "48"),)),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(
                    match_text=(
                        "TEXT_IN_DEFINITION_CHILD_PARAGRAPH_relevant general policies"
                        f"{US}a{US}"
                        "AT_END"
                    ),
                    occurrence=0,
                ),
                replacement="; or ii policies which relate to matters;",
            ),
            source=_source(),
        )
    )

    child = executor.statute.body.children[0].children[0].children[0]
    assert child.text == (
        "where the authority is a local authority (i), policies under section 63; "
        "or ii policies which relate to matters;"
    )
    assert [finding.kind for finding in adjudications] == [
        "uk_replay_in_definition_child_structured_text_rewrite_applied"
    ]
    assert adjudications[0].detail["family"] == "text_rewrite_recovery"
    assert adjudications[0].detail["blocking"] is False
    assert adjudications[0].detail["strict_disposition"] == "record"
    assert adjudications[0].detail["source_shape"] == "structured_in_definition_child_selector"


def test_executor_applies_definition_child_scoped_after_insert_to_flat_entry() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2001/2",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="48",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="1",
                            text=(
                                "“relevant general policies” means where the authority is a local "
                                "authority, policies; where the authority is another body, policies;"
                            ),
                        ),
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="2",
                            text="Unrelated authority text must not be selected.",
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_definition_child_scoped_after_insert_flat",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "48"),)),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(
                    match_text=(
                        "TEXT_IN_DEFINITION_CHILD_PARAGRAPH_relevant general policies"
                        f"{US}a{US}AFTER{US}"
                        "authority"
                    ),
                    occurrence=2,
                ),
                replacement="authority (i) ",
            ),
            source=_source(),
        )
    )

    subsection = executor.statute.body.children[0].children[0]
    assert subsection.text == (
        "“relevant general policies” means where the authority is a local "
        "authority (i) , policies; where the authority is another body, policies;"
    )
    assert [finding.kind for finding in adjudications] == [
        "uk_replay_in_definition_child_flat_ordinal_text_rewrite_applied"
    ]
    assert adjudications[0].detail["family"] == "text_rewrite_recovery"
    assert adjudications[0].detail["blocking"] is False
    assert adjudications[0].detail["strict_disposition"] == "record"
    assert adjudications[0].detail["source_shape"] == "flat_in_definition_child_ordinal_selector"


def test_executor_deletes_source_carried_child_tail_from_collapsed_parent_text() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2000/1",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="21",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="5",
                            text=(
                                "For the purposes of subsection (3)(b) a person "
                                "is qualified if that person is— and “EEA State” "
                                "means a Contracting Party."
                            ),
                            children=(
                                IRNode(
                                    kind=IRNodeKind.PARAGRAPH,
                                    label="a",
                                    text="eligible for appointment as an auditor, or",
                                ),
                                IRNode(
                                    kind=IRNodeKind.PARAGRAPH,
                                    label="b",
                                    text="a member of a body of accountants;",
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_source_carried_child_tail_repeal",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "21"), ("subsection", "5"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.DELETE,
                selector=TextSelector(match_text="TEXT_AFTER_CHILD_TAIL_paragraph_b", occurrence=0),
            ),
            source=_source(),
        )
    )

    subsection = executor.statute.body.children[0].children[0]
    assert subsection.text == "For the purposes of subsection (3)(b) a person is qualified if that person is—"
    assert [child.label for child in subsection.children] == ["a", "b"]
    assert [child.text for child in subsection.children] == [
        "eligible for appointment as an auditor, or",
        "a member of a body of accountants;",
    ]
    assert [finding.kind for finding in adjudications] == [
        "uk_replay_source_carried_child_tail_text_rewrite_applied"
    ]
    assert adjudications[0].detail["text_match"] == "TEXT_AFTER_CHILD_TAIL_paragraph_b"
    assert adjudications[0].detail["family"] == "text_rewrite_recovery"
    assert adjudications[0].detail["blocking"] is False
    assert adjudications[0].detail["strict_disposition"] == "record"
    assert adjudications[0].detail["source_shape"] == "source_carried_child_tail_selector"


def test_executor_replaces_source_carried_child_tail_in_collapsed_parent_text() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="ukpga/2020/17",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="224",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="1",
                            text="The court may impose a sentence for— and old tail words.",
                            children=(
                                IRNode(kind=IRNodeKind.PARAGRAPH, label="a", text="condition a, or"),
                                IRNode(kind=IRNodeKind.PARAGRAPH, label="b", text="condition b;"),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_source_carried_child_tail_substitution",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "224"), ("subsection", "1"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="TEXT_AFTER_CHILD_TAIL_paragraph_b", occurrence=0),
                replacement="for a term exceeding the applicable limit",
            ),
            source=_source(),
        )
    )

    subsection = executor.statute.body.children[0].children[0]
    assert subsection.text == "The court may impose a sentence for— for a term exceeding the applicable limit"
    assert [child.label for child in subsection.children] == ["a", "b"]
    assert [finding.kind for finding in adjudications] == [
        "uk_replay_source_carried_child_tail_text_rewrite_applied"
    ]


def test_executor_replaces_source_carried_child_tail_when_tail_is_not_connector_word() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="ukpga/2020/17",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="224",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="1",
                            text=(
                                "A magistrates' court does not have power to impose— "
                                "for more than 6 months in respect of any one offence"
                            ),
                            children=(
                                IRNode(kind=IRNodeKind.PARAGRAPH, label="a", text="imprisonment, or"),
                                IRNode(kind=IRNodeKind.PARAGRAPH, label="b", text="detention;"),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_source_carried_child_tail_substitution_non_connector_tail",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "224"), ("subsection", "1"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="TEXT_AFTER_CHILD_TAIL_paragraph_b", occurrence=0),
                replacement="for a term exceeding the applicable limit in respect of any one offence",
            ),
            source=_source(),
        )
    )

    subsection = executor.statute.body.children[0].children[0]
    assert subsection.text == (
        "A magistrates' court does not have power to impose— "
        "for a term exceeding the applicable limit in respect of any one offence"
    )
    assert [child.label for child in subsection.children] == ["a", "b"]
    assert [finding.kind for finding in adjudications] == [
        "uk_replay_source_carried_child_tail_text_rewrite_applied"
    ]


def test_executor_rejects_child_tail_delete_when_anchor_is_not_last_child() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2000/1",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="21",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="5",
                            text="Opening words— and tail text.",
                            children=(
                                IRNode(kind=IRNodeKind.PARAGRAPH, label="a", text="first;"),
                                IRNode(kind=IRNodeKind.PARAGRAPH, label="b", text="second;"),
                                IRNode(kind=IRNodeKind.PARAGRAPH, label="c", text="third;"),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_source_carried_child_tail_repeal_not_last",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "21"), ("subsection", "5"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.DELETE,
                selector=TextSelector(match_text="TEXT_AFTER_CHILD_TAIL_paragraph_b", occurrence=0),
            ),
            source=_source(),
        )
    )

    subsection = executor.statute.body.children[0].children[0]
    assert subsection.text == "Opening words— and tail text."
    assert [finding.kind for finding in adjudications] == ["uk_replay_text_match_synthetic_selector_gap"]
    assert adjudications[0].detail["blocking"] is True


def test_executor_deletes_source_carried_child_list_tail_from_collapsed_parent_text() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="ukpga/1970/9",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="9",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="3",
                            text=(
                                "Where a return does not include a self-assessment— "
                                "and references in this Act to a self-assessment include one made by an officer."
                            ),
                            children=(
                                IRNode(kind=IRNodeKind.PARAGRAPH, label="a", text="make the assessment; and"),
                                IRNode(kind=IRNodeKind.PARAGRAPH, label="b", text="send a copy of it."),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_source_carried_child_list_tail_repeal",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "9"), ("subsection", "3"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.DELETE,
                selector=TextSelector(match_text="TEXT_AFTER_CHILD_LIST_TAIL_paragraph", occurrence=0),
            ),
            source=_source(),
        )
    )

    subsection = executor.statute.body.children[0].children[0]
    assert subsection.text == "Where a return does not include a self-assessment—"
    assert [child.label for child in subsection.children] == ["a", "b"]
    assert [finding.kind for finding in adjudications] == [
        "uk_replay_source_carried_child_list_tail_text_rewrite_applied"
    ]
    assert adjudications[0].detail["text_match"] == "TEXT_AFTER_CHILD_LIST_TAIL_paragraph"
    assert adjudications[0].detail["family"] == "text_rewrite_recovery"
    assert adjudications[0].detail["blocking"] is False
    assert adjudications[0].detail["strict_disposition"] == "record"
    assert adjudications[0].detail["source_shape"] == "source_carried_child_list_tail_selector"


def test_executor_rejects_child_list_tail_delete_when_final_child_is_not_in_list() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="ukpga/1970/9",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="9",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="3",
                            text="Opening words— and tail text.",
                            children=(
                                IRNode(kind=IRNodeKind.PARAGRAPH, label="a", text="first;"),
                                IRNode(kind=IRNodeKind.PARAGRAPH, label="b", text="second;"),
                                IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="i", text="not part of the paragraph list."),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_source_carried_child_list_tail_repeal_blocked",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "9"), ("subsection", "3"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.DELETE,
                selector=TextSelector(match_text="TEXT_AFTER_CHILD_LIST_TAIL_paragraph", occurrence=0),
            ),
            source=_source(),
        )
    )

    subsection = executor.statute.body.children[0].children[0]
    assert subsection.text == "Opening words— and tail text."
    assert [finding.kind for finding in adjudications] == ["uk_replay_text_match_synthetic_selector_gap"]
    assert adjudications[0].detail["blocking"] is True


def test_executor_deletes_source_carried_subparagraph_tail_from_collapsed_parent_text() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="ukpga/2020/17",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="9",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="3",
                            children=(
                                IRNode(
                                    kind=IRNodeKind.PARAGRAPH,
                                    label="a",
                                    text="The condition is met if— and the trailing words apply.",
                                    children=(
                                        IRNode(
                                            kind=IRNodeKind.SUBPARAGRAPH,
                                            label="i",
                                            text="first condition, or",
                                        ),
                                        IRNode(
                                            kind=IRNodeKind.SUBPARAGRAPH,
                                            label="ii",
                                            text="second condition;",
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_source_carried_subparagraph_tail_repeal",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "9"), ("subsection", "3"), ("paragraph", "a"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.DELETE,
                selector=TextSelector(match_text="TEXT_AFTER_CHILD_TAIL_subparagraph_2", occurrence=0),
            ),
            source=_source(),
        )
    )

    paragraph = executor.statute.body.children[0].children[0].children[0]
    assert paragraph.text == "The condition is met if—"
    assert [child.label for child in paragraph.children] == ["i", "ii"]
    assert [finding.kind for finding in adjudications] == [
        "uk_replay_source_carried_child_tail_text_rewrite_applied"
    ]


def test_executor_rejects_subparagraph_tail_delete_when_anchor_is_not_last_child() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="ukpga/2020/17",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="9",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="3",
                            children=(
                                IRNode(
                                    kind=IRNodeKind.PARAGRAPH,
                                    label="a",
                                    text="Opening words— and tail text.",
                                    children=(
                                        IRNode(
                                            kind=IRNodeKind.SUBPARAGRAPH,
                                            label="i",
                                            text="first;",
                                        ),
                                        IRNode(
                                            kind=IRNodeKind.SUBPARAGRAPH,
                                            label="ii",
                                            text="second;",
                                        ),
                                        IRNode(
                                            kind=IRNodeKind.SUBPARAGRAPH,
                                            label="iii",
                                            text="third;",
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_source_carried_subparagraph_tail_repeal_not_last",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "9"), ("subsection", "3"), ("paragraph", "a"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.DELETE,
                selector=TextSelector(match_text="TEXT_AFTER_CHILD_TAIL_subparagraph_2", occurrence=0),
            ),
            source=_source(),
        )
    )

    paragraph = executor.statute.body.children[0].children[0].children[0]
    assert paragraph.text == "Opening words— and tail text."
    assert [finding.kind for finding in adjudications] == ["uk_replay_text_match_synthetic_selector_gap"]
    assert adjudications[0].detail["blocking"] is True


def test_executor_deletes_source_carried_multi_subunit_text_only_from_named_children() -> None:
    adjudications: list[CompileAdjudication] = []
    omitted = "(in a case where the incapacity of the granter is by reason of mental disorder)"
    statute = IRStatute(
        statute_id="asp/2000/4",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="22",
                    text="",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="1",
                            text=f"Notify the local authority and {omitted} the Commission.",
                        ),
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="2",
                            text=f"Notify the granter and {omitted} the Commission.",
                        ),
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="3",
                            text=f"Do not touch {omitted} here.",
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_source_carried_multi_subunit_repeal",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "22"),)),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.DELETE,
                selector=TextSelector(
                    match_text=f"TEXT_IN_CHILDREN_subsection_1_2\x1f{omitted}",
                    occurrence=0,
                ),
            ),
            source=_source(),
        )
    )

    section = executor.statute.body.children[0]
    assert [child.text for child in section.children] == [
        "Notify the local authority and  the Commission.",
        "Notify the granter and  the Commission.",
        f"Do not touch {omitted} here.",
    ]
    assert [finding.kind for finding in adjudications] == [
        "uk_replay_source_carried_multi_child_text_rewrite_applied"
    ]
    assert adjudications[0].detail["text_match"] == f"TEXT_IN_CHILDREN_subsection_1_2\x1f{omitted}"
    assert adjudications[0].detail["family"] == "text_rewrite_recovery"
    assert adjudications[0].detail["blocking"] is False
    assert adjudications[0].detail["strict_disposition"] == "record"
    assert adjudications[0].detail["source_shape"] == "source_carried_multi_child_selector"


def test_executor_replaces_source_carried_multi_subunit_text_only_in_named_children() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="ukpga/2002/29",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="285",
                    text="",
                    children=(
                        IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="A poinding remedy."),
                        IRNode(kind=IRNodeKind.SUBSECTION, label="2", text="No poinding rewrite."),
                        IRNode(kind=IRNodeKind.SUBSECTION, label="7", text="Another poinding remedy."),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_source_carried_multi_subunit_substitution",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "285"),)),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(
                    match_text="TEXT_IN_CHILDREN_subsection_1_7\x1fpoinding",
                    occurrence=0,
                ),
                replacement="attachment",
            ),
            source=_source(),
        )
    )

    section = executor.statute.body.children[0]
    assert [child.text for child in section.children] == [
        "A attachment remedy.",
        "No poinding rewrite.",
        "Another attachment remedy.",
    ]
    assert [finding.kind for finding in adjudications] == [
        "uk_replay_source_carried_multi_child_text_rewrite_applied"
    ]
    assert adjudications[0].detail["source_shape"] == "source_carried_multi_child_selector"


def test_executor_rejects_multi_subunit_text_delete_when_named_child_missing() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2000/4",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="22",
                    children=(
                        IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="mental disorder"),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_source_carried_multi_subunit_missing_child",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "22"),)),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.DELETE,
                selector=TextSelector(
                    match_text="TEXT_IN_CHILDREN_subsection_1_2\x1fmental disorder",
                    occurrence=0,
                ),
            ),
            source=_source(),
        )
    )

    assert executor.statute.body.children[0].children[0].text == "mental disorder"
    assert [finding.kind for finding in adjudications] == ["uk_replay_text_match_synthetic_selector_gap"]
    assert adjudications[0].detail["blocking"] is True


def test_executor_rewrites_inserted_payload_of_target_amendment_instruction() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asc/2021/1",
        title="Test Act",
        body=IRNode(kind=IRNodeKind.BODY, label=None, text=""),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="5",
                children=(
                    IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label="17",
                        children=(
                            IRNode(
                                kind=IRNodeKind.ITEM,
                                label="a",
                                text=(
                                    "after paragraph (a) insert— aa its chief executive "
                                    "appointed under section 54 of the 2021 Act;"
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_amendment_inserted_text_substitution",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("schedule", "5"), ("paragraph", "17"), ("item", "a"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="TEXT_AFTER_AMENDMENT_INSERT_TO_END", occurrence=0),
                replacement=(
                    "aa its chief executive appointed under— i section 54 of the 2021 Act, "
                    "or ii regulations made under Part 5 of that Act"
                ),
            ),
            source=_source(),
        )
    )

    item = executor.statute.supplements[0].children[0].children[0]
    assert item.text == (
        "after paragraph (a) insert— aa its chief executive appointed under— "
        "i section 54 of the 2021 Act, or ii regulations made under Part 5 of that Act"
    )
    assert [finding.kind for finding in adjudications] == [
        "uk_replay_amendment_insert_tail_text_rewrite_applied"
    ]
    assert adjudications[0].detail["text_match"] == "TEXT_AFTER_AMENDMENT_INSERT_TO_END"
    assert adjudications[0].detail["family"] == "text_rewrite_recovery"
    assert adjudications[0].detail["blocking"] is False
    assert adjudications[0].detail["strict_disposition"] == "record"
    assert adjudications[0].detail["source_shape"] == "amendment_instruction_insert_tail_selector"


def test_executor_rejects_inserted_payload_rewrite_without_insert_verb() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asc/2021/1",
        title="Test Act",
        body=IRNode(kind=IRNodeKind.BODY, label=None, text=""),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="5",
                children=(
                    IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label="17",
                        children=(
                            IRNode(
                                kind=IRNodeKind.ITEM,
                                label="a",
                                text="after paragraph (a) omit the old words",
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_amendment_inserted_text_substitution_no_insert",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("schedule", "5"), ("paragraph", "17"), ("item", "a"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="TEXT_AFTER_AMENDMENT_INSERT_TO_END", occurrence=0),
                replacement="aa replacement text",
            ),
            source=_source(),
        )
    )

    item = executor.statute.supplements[0].children[0].children[0]
    assert item.text == "after paragraph (a) omit the old words"
    assert [finding.kind for finding in adjudications] == ["uk_replay_text_match_synthetic_selector_gap"]
    assert adjudications[0].detail["blocking"] is True


def test_executor_occurrence_text_replacements_preserve_later_occurrences() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="ukpga/2020/2",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="2",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="6",
                            text="retained status, retained law and retained references",
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)
    target = LegalAddress(path=(("section", "2"), ("subsection", "6")))

    for sequence, occurrence in ((1, 2), (2, 1)):
        executor.apply_op(
            LegalOperation(
                op_id=f"uk_test_first_second_occurrence_{occurrence}",
                sequence=sequence,
                action=StructuralAction.TEXT_PATCH,
                target=target,
                text_patch=TextPatchSpec(
                    kind=TextPatchKindEnum.REPLACE,
                    selector=TextSelector(match_text="retained", occurrence=occurrence),
                    replacement="assimilated",
                ),
                source=_source(),
            )
        )

    assert executor.statute.body.children[0].children[0].text == (
        "assimilated status, assimilated law and retained references"
    )
    assert adjudications == []


def test_executor_zero_occurrence_text_replacement_updates_all_matches() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="ukpga/2020/2",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="138",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="1",
                            text=(
                                "payment in respect of the child and recovery "
                                "in respect of the child"
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_all_occurrences_grouped_after_insert",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "138"), ("subsection", "1"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="of the child", occurrence=0),
                replacement="of the child or qualifying young person",
            ),
            source=_source(),
        )
    )

    assert executor.statute.body.children[0].children[0].text == (
        "payment in respect of the child or qualifying young person and recovery "
        "in respect of the child or qualifying young person"
    )
    assert adjudications == []


def test_executor_final_occurrence_text_repeal_preserves_earlier_occurrences() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="ukpga/2020/17",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="1",
                    text="and first and second and",
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_final_and_omission",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "1"),)),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="and", occurrence=-1),
                replacement="",
            ),
            source=_source(),
        )
    )

    assert executor.statute.body.children[0].text == "and first and second "
    assert adjudications == []


def test_executor_does_not_definition_entry_repeal_bare_phrase_occurrence() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2001/2",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="48",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="1",
                            text=(
                                "\u201cquality partnership scheme\u201d means a quality partnership scheme "
                                "or a quality contract scheme;"
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_definition_entry_repeal_negative",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "48"), ("subsection", "1"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.DELETE,
                selector=TextSelector(match_text="TEXT_DEFINITION_ENTRY_quality contract", occurrence=0),
            ),
            source=_source(),
        )
    )

    assert executor.statute.body.children[0].children[0].text == (
        "\u201cquality partnership scheme\u201d means a quality partnership scheme "
        "or a quality contract scheme;"
    )
    assert [adjudication.kind for adjudication in adjudications] == [
        "uk_replay_definition_entry_shape_gap"
    ]
    assert adjudications[0].detail["blocking"] is True
    assert adjudications[0].detail["strict_disposition"] == "block"


def test_executor_classifies_broad_schedule_text_miss_without_table_shape() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2002/7",
        title="Test Act",
        body=IRNode(kind=IRNodeKind.BODY, label=None, text="", children=()),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="1",
                text="Budget table collapsed to schedule title only",
                attrs={"eId": "schedule-1"},
                children=(),
            ),
        ),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_broad_schedule_table_shape_gap",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("schedule", "1"),)),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="£12,100,000", occurrence=0),
                replacement="£127,870,000",
            ),
            source=_source(),
        )
    )

    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_broad_schedule_table_shape_gap"
    assert adjudications[0].detail["blocking"] is True
    assert adjudications[0].detail["strict_disposition"] == "block"
    assert adjudications[0].detail["source_shape"] == "broad_schedule_without_table_or_provision_structure"


def test_executor_classifies_broad_schedule_part_text_miss_without_table_shape() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2001/4",
        title="Test Act",
        body=IRNode(kind=IRNodeKind.BODY, label=None, text="", children=()),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="2",
                attrs={"eId": "schedule-2"},
                children=(
                    IRNode(
                        kind=IRNodeKind.PART,
                        label="3",
                        text="Scottish Executive Education Department",
                        attrs={"eId": "schedule-2-part-3"},
                        children=(),
                    ),
                ),
            ),
        ),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_broad_schedule_part_table_shape_gap",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("schedule", "2"), ("part", "3"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="unparsed table amount", occurrence=0),
                replacement="replacement amount",
            ),
            source=_source(),
        )
    )

    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_broad_schedule_part_table_shape_gap"
    assert adjudications[0].detail["target_granularity"] == "part"
    assert adjudications[0].detail["source_shape"] == "broad_schedule_without_table_or_provision_structure"


def test_executor_records_paragraph_schedule_monetary_amount_preimage_gap() -> None:
    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="asp/2002/7",
        title="Test Act",
        body=IRNode(kind=IRNodeKind.BODY, label=None, text="", children=()),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="1",
                text="",
                attrs={"eId": "schedule-1"},
                children=(
                    IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label="1",
                        text="A real paragraph body without the requested amount",
                        attrs={"eId": "schedule-1-paragraph-1"},
                    ),
                ),
            ),
        ),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_broad_schedule_paragraph_text_miss",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("schedule", "1"),)),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="£12,100,000", occurrence=0),
                replacement="£127,870,000",
            ),
            source=_source(),
        )
    )

    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_text_monetary_amount_preimage_gap"
    assert adjudications[0].detail["target_text_preview"] == "A real paragraph body without the requested amount"
    assert adjudications[0].detail["source_shape"] == "monetary_amount_preimage_absent"
    assert adjudications[0].detail["prior_same_target_text_patch_count"] == 0
    assert adjudications[0].detail["target_container"] == "schedule"
    assert adjudications[0].detail["target_granularity"] == "schedule"


def test_executor_records_text_target_empty_surface_gap() -> None:
    adjudications: list[CompileAdjudication] = []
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
                    label="1",
                    text="",
                    children=(IRNode(kind=IRNodeKind.SUBSECTION, label="1", text=""),),
                ),
            ),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_text_target_empty_surface_gap",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "1"), ("subsection", "1"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="missing text", occurrence=0),
                replacement="new text",
            ),
            source=_source(),
        )
    )

    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_text_target_empty_surface_gap"
    assert adjudications[0].detail["blocking"] is True
    assert adjudications[0].detail["strict_disposition"] == "block"
    assert adjudications[0].detail["source_shape"] == "target_subtree_without_text_surface"
    assert adjudications[0].detail["target_text_preview"] == ""
    assert adjudications[0].detail["target_text_normalized_preview"] == ""


def test_replay_uk_ops_applies_whole_act_repeal() -> None:
    adjudications: list[CompileAdjudication] = []
    mutation_events: list[MutationEvent] = []
    op = LegalOperation(
        op_id="uk_test_whole_act_repeal",
        sequence=1,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=(), special=FacetKind.WHOLE_ACT),
        source=_source(),
    )

    replayed = replay_uk_ops(
        _base_statute(),
        [op],
        adjudications_out=adjudications,
        mutation_events_out=mutation_events,
    )

    assert adjudications == []
    assert replayed.body.children == ()
    assert replayed.supplements == ()
    assert len(mutation_events) == 1
    event = mutation_events[0]
    assert event.op_id == "uk_test_whole_act_repeal"
    assert event.action == "repeal"
    assert event.helper == "_apply_op_with_context"
    assert event.outcome == "whole_act_repealed"
    assert event.resolved_target_path == statute_forest_root_path()
    assert event.parent_path == statute_forest_root_path()
    assert event.removed_paths == (
        _body_path(()),
        _supplements_path(()),
    )


def test_replay_uk_ops_records_prepare_filtered_unsupported_whole_act_target() -> None:
    adjudications: list[CompileAdjudication] = []
    op = LegalOperation(
        op_id="uk_test_whole_act_prepare_filter",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(), special=FacetKind.WHOLE_ACT),
        payload=IRNode(kind=IRNodeKind.BODY),
        source=_source(),
    )

    replayed = replay_uk_ops(_base_statute(), [op], adjudications_out=adjudications)

    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_unsupported_action"
    assert adjudications[0].op_id == "uk_test_whole_act_prepare_filter"
    assert adjudications[0].detail == {
        "action": "replace",
        "blocking": True,
        "family": "unsupported_or_unresolved_action",
        "owner_phase": "replay_invariants",
        "phase": "replay",
        "quirks_disposition": "record",
        "reason": "whole_act_prepare_filter",
        "rule_id": "uk_replay_unsupported_action",
        "strict_disposition": "block",
        "target": "/whole_act",
    }
    assert tuple(child.label for child in replayed.body.children) == ("1",)


def test_prepare_replay_uk_ops_preserves_rejected_whole_act_adjudication_without_sink() -> None:
    whole_act_replace = LegalOperation(
        op_id="uk_test_prepare_filter_rejected",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(), special=FacetKind.WHOLE_ACT),
        payload=IRNode(kind=IRNodeKind.BODY),
        source=_source(),
    )
    whole_act_repeal = LegalOperation(
        op_id="uk_test_prepare_filter_repeal",
        sequence=2,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=(), special=FacetKind.WHOLE_ACT),
        payload=None,
        source=_source(),
    )
    section_replace = LegalOperation(
        op_id="uk_test_prepare_filter_normal",
        sequence=3,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "1"),)),
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new"),
        source=_source(),
    )

    prepared = _prepare_replay_uk_ops([whole_act_replace, whole_act_repeal, section_replace])

    assert prepared.accepted_ops == (whole_act_repeal, section_replace)
    assert prepared.rejected_ops == (whole_act_replace,)
    assert prepared.filter_result.accepted_items == prepared.accepted_ops
    assert prepared.filter_result.rejected_payloads == prepared.rejected_ops
    assert prepared.filter_result.rejected_items[0].reason == "whole_act_prepare_filter"
    assert prepared.filter_result.rejected_items[0].reason_code == "uk_replay_unsupported_action"
    assert prepared.filter_result.rejected_items[0].blocking is True
    assert len(prepared.rejected_adjudications) == 1
    rejection = prepared.rejected_adjudications[0]
    assert rejection.kind == "uk_replay_unsupported_action"
    assert rejection.op_id == "uk_test_prepare_filter_rejected"
    assert rejection.detail == {
        "action": "replace",
        "blocking": True,
        "family": "unsupported_or_unresolved_action",
        "owner_phase": "replay_invariants",
        "phase": "replay",
        "quirks_disposition": "record",
        "reason": "whole_act_prepare_filter",
        "rule_id": "uk_replay_unsupported_action",
        "strict_disposition": "block",
        "target": "/whole_act",
    }


def test_pipeline_apply_ops_records_prepare_filtered_unsupported_whole_act_target() -> None:
    adjudications: list[CompileAdjudication] = []
    op = LegalOperation(
        op_id="uk_test_pipeline_whole_act_prepare_filter",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(), special=FacetKind.WHOLE_ACT),
        payload=IRNode(kind=IRNodeKind.BODY),
        source=_source(),
    )

    replayed = UKReplayPipeline(Path(".")).apply_ops(
        _base_statute(),
        [op],
        adjudications_out=adjudications,
    )

    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_unsupported_action"
    assert adjudications[0].op_id == "uk_test_pipeline_whole_act_prepare_filter"
    assert adjudications[0].source_statute == "ukpga/2026/1"
    assert adjudications[0].detail == {
        "action": "replace",
        "blocking": True,
        "family": "unsupported_or_unresolved_action",
        "owner_phase": "replay_invariants",
        "phase": "replay",
        "quirks_disposition": "record",
        "reason": "whole_act_prepare_filter",
        "rule_id": "uk_replay_unsupported_action",
        "strict_disposition": "block",
        "target": "/whole_act",
    }
    assert tuple(child.label for child in replayed.body.children) == ("1",)


def test_replay_uk_ops_collects_text_duplication_warnings() -> None:
    adjudications: list[CompileAdjudication] = []

    replay_uk_ops(_duplicate_text_statute(), [], adjudications_out=adjudications)

    duplication_adjudications = [
        adjudication for adjudication in adjudications if adjudication.kind == "text_duplication_warning"
    ]

    assert [adjudication.detail.get("phase") for adjudication in duplication_adjudications] == ["replay_fold"]
    assert duplication_adjudications[0].detail["root"] == "body"
    assert duplication_adjudications[0].detail["owner_phase"] == "replay_invariants"
    assert duplication_adjudications[0].detail["blocking"] is False
    assert duplication_adjudications[0].detail["strict_disposition"] == "record"
    assert duplication_adjudications[0].detail["quirks_disposition"] == "record"

    evidence_rows = adjudication_finding_evidence_rows(
        duplication_adjudications,
        frontend_id="uk",
        base_id="ukpga/2000/1",
        as_of="2026-05-12",
    )
    assert evidence_rows[0].blocking is False
    assert evidence_rows[0].strict_disposition == "record"
    assert evidence_rows[0].quirks_disposition == "record"


def test_collect_renumber_before_insert_edges_matches_descendant_inserts() -> None:
    """Renumber source path prefixes descendant insert targets -> edge recorded."""
    from lawvm.uk_legislation.replay_prepare_ordering import _collect_renumber_before_insert_edges

    insert_ahead = LegalOperation(
        op_id="insert-subsection-2",
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "262"), ("subsection", "2"))),
        source=_source(),
        sequence=1,
    )
    insert_later = LegalOperation(
        op_id="insert-subsection-3",
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "262"), ("subsection", "3"))),
        source=_source(),
        sequence=2,
    )
    renumber = LegalOperation(
        op_id="renumber-section-262",
        action=StructuralAction.RENUMBER,
        target=LegalAddress(path=(("section", "262"),)),
        destination=LegalAddress(path=(("section", "262"), ("subsection", "1"))),
        source=_source(),
        sequence=3,
        witness_rule_id="uk_effect_metadata_renumber_lowered",
    )
    # Source order has inserts before renumber; edges must still point renumber->insert.
    edges = _collect_renumber_before_insert_edges([insert_ahead, insert_later, renumber])
    assert edges == {"renumber-section-262": {"insert-subsection-2", "insert-subsection-3"}}


def test_collect_renumber_before_insert_edges_preserves_root_and_ordinals() -> None:
    """Dependency edges must not cross compartments or duplicate occurrences."""
    from lawvm.uk_legislation.replay_prepare_ordering import (
        _collect_renumber_before_insert_edges,
    )

    renumber = LegalOperation(
        op_id="renumber-body-duplicate",
        action=StructuralAction.RENUMBER,
        target=LegalAddress(
            path=(("section", "262"),),
            ordinals=((0, 1),),
            root="body",
        ),
        destination=LegalAddress(
            path=(("section", "262"), ("subsection", "1")),
            ordinals=((0, 1), (1, 1)),
            root="body",
        ),
        source=_source(),
        sequence=1,
    )
    matching_insert = LegalOperation(
        op_id="insert-body-duplicate-child",
        action=StructuralAction.INSERT,
        target=LegalAddress(
            path=(("section", "262"), ("subsection", "2")),
            ordinals=((0, 1), (1, 1)),
            root="body",
        ),
        source=_source(),
        sequence=2,
    )
    other_occurrence = dc_replace(
        matching_insert,
        op_id="insert-body-other-occurrence",
        target=LegalAddress(
            path=(("section", "262"), ("subsection", "2")),
            ordinals=((0, 2), (1, 1)),
            root="body",
        ),
    )
    other_root = dc_replace(
        matching_insert,
        op_id="insert-supplements-same-path",
        target=LegalAddress(
            path=(("section", "262"), ("subsection", "2")),
            ordinals=((0, 1), (1, 1)),
            root="supplements",
        ),
    )

    edges = _collect_renumber_before_insert_edges(
        [other_occurrence, other_root, matching_insert, renumber]
    )

    assert edges == {"renumber-body-duplicate": {"insert-body-duplicate-child"}}


def test_same_source_text_patch_overlap_keeps_duplicate_targets_separate() -> None:
    """Ordinal overlap analysis must not borrow a broader patch from a sibling occurrence."""
    from lawvm.uk_legislation.replay_prepare_ordering import (
        _classify_same_source_text_patch_overlaps,
    )

    statute = IRStatute(
        statute_id="ukpga/2000/duplicate-overlap",
        title="Duplicate overlap",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(kind=IRNodeKind.SECTION, label="1", text="prefix amount"),
                IRNode(kind=IRNodeKind.SECTION, label="1", text="prefix amount"),
            ),
        ),
    )
    executor = UKReplayExecutor(statute)
    first_target = LegalAddress(path=(("section", "1"),), ordinals=((0, 1),))
    second_target = LegalAddress(path=(("section", "1"),), ordinals=((0, 2),))

    def _text_op(
        op_id: str,
        target: LegalAddress,
        match_text: str,
        occurrence: int,
    ) -> LegalOperation:
        return LegalOperation(
            op_id=op_id,
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=target,
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text=match_text, occurrence=occurrence),
                replacement="rewritten",
            ),
            source=OperationSource(
                statute_id="ukpga/2026/duplicate-overlap",
                title="Amending Act",
                effective="2026-01-01",
            ),
        )

    first_ordinal = _text_op("first-ordinal", first_target, "amount", 1)
    second_ordinal = _text_op("second-ordinal", second_target, "amount", 1)
    second_broader = _text_op("second-broader", second_target, "prefix amount", 0)

    classification = _classify_same_source_text_patch_overlaps(
        [first_ordinal, second_ordinal, second_broader],
        base_executor=executor,
    )

    assert classification.overlapping_op_ids == {"second-ordinal"}


def test_order_ops_by_before_edges_respects_renumber_insert_edges() -> None:
    """Topological order places the renumber op before its descendant inserts."""
    from lawvm.uk_legislation.replay_prepare_ordering import _order_ops_by_before_edges

    insert_sub_2 = LegalOperation(
        op_id="insert-subsection-2",
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "262"), ("subsection", "2"))),
        source=_source(),
        sequence=1,
    )
    insert_sub_3 = LegalOperation(
        op_id="insert-subsection-3",
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "262"), ("subsection", "3"))),
        source=_source(),
        sequence=2,
    )
    renumber = LegalOperation(
        op_id="renumber-section-262",
        action=StructuralAction.RENUMBER,
        target=LegalAddress(path=(("section", "262"),)),
        destination=LegalAddress(path=(("section", "262"), ("subsection", "1"))),
        source=_source(),
        sequence=3,
        witness_rule_id="uk_effect_metadata_renumber_lowered",
    )
    ordered = _order_ops_by_before_edges(
        [insert_sub_2, insert_sub_3, renumber],
        {"renumber-section-262": {"insert-subsection-2", "insert-subsection-3"}},
    )
    ordered_ids = [op.op_id for op in ordered]
    assert ordered_ids == ["renumber-section-262", "insert-subsection-2", "insert-subsection-3"]


def test_order_ops_by_before_edges_rejects_cycle_instead_of_using_input_order() -> None:
    """A cyclic dependency is a typed failure, never an input-order fallback."""
    from lawvm.uk_legislation.replay_prepare_ordering import (
        UKBeforeEdgeOrderingError,
        _order_ops_by_before_edges,
    )

    first = LegalOperation(
        op_id="cycle-first",
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "1"),)),
        source=_source(),
        sequence=1,
    )
    second = LegalOperation(
        op_id="cycle-second",
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "2"),)),
        source=_source(),
        sequence=2,
    )

    with pytest.raises(UKBeforeEdgeOrderingError) as raised:
        _order_ops_by_before_edges(
            [first, second],
            {"cycle-first": {"cycle-second"}, "cycle-second": {"cycle-first"}},
        )

    failure = raised.value
    assert failure.cycles
    assert failure.cycles[0].operation_ids == ("cycle-first", "cycle-second")
    assert failure.to_dict()["operation_ids"] == ["cycle-first", "cycle-second"]


def test_replay_prepare_blocks_ambiguous_text_preimage_chain_instead_of_input_order() -> None:
    """A branching exact chain is conserved and cannot choose a caller-order winner."""

    statute = IRStatute(
        statute_id="ukpga/1988/1",
        title="Text chain test",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old amount"),),
        ),
        supplements=(),
    )
    target = LegalAddress(path=(("section", "1"),))
    source = _source()

    def patch(op_id: str, match_text: str, replacement: str) -> LegalOperation:
        return LegalOperation(
            op_id=op_id,
            sequence=0,
            action=StructuralAction.TEXT_PATCH,
            target=target,
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text=match_text),
                replacement=replacement,
            ),
            source=source,
        )

    first = patch("chain-first", "old amount", "shared amount")
    second = patch("chain-second", "shared amount", "second amount")
    third = patch("chain-third", "shared amount", "third amount")
    ops = (second, third, first)

    prepared = _prepare_replay_uk_ops(ops, base_ir=statute)

    assert prepared.accepted_ops == ()
    assert prepared.rejected_input_indices == (0, 1, 2)
    assert [item.kind for item in prepared.rejected_adjudications] == [
        "uk_replay_text_patch_preimage_chain_blocked",
    ] * 3
    assert all(
        item.detail["reason"] == "same_target_text_patch_preimage_chain_not_unique"
        for item in prepared.rejected_adjudications
    )
    assert (
        classify_uk_replay_adjudication_bucket(
            "uk_replay_text_patch_preimage_chain_blocked"
        )
        == "source_shape"
    )

    adjudications: list[CompileAdjudication] = []
    mutation_events: list[MutationEvent] = []
    replayed = replay_uk_ops(
        statute,
        list(ops),
        adjudications_out=adjudications,
        mutation_events_out=mutation_events,
    )
    assert replayed.body.children[0].text == "old amount"
    assert mutation_events == []
    assert [item.kind for item in adjudications] == [
        "uk_replay_text_patch_preimage_chain_blocked",
    ] * 3


def test_replay_prepare_keeps_unique_text_preimage_chain_orderable() -> None:
    statute = IRStatute(
        statute_id="ukpga/1988/1",
        title="Text chain test",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old amount"),),
        ),
        supplements=(),
    )
    target = LegalAddress(path=(("section", "1"),))
    source = _source()

    def patch(op_id: str, match_text: str, replacement: str) -> LegalOperation:
        return LegalOperation(
            op_id=op_id,
            sequence=0,
            action=StructuralAction.TEXT_PATCH,
            target=target,
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text=match_text),
                replacement=replacement,
            ),
            source=source,
        )

    earlier = patch("chain-earlier", "old amount", "shared amount")
    later = patch("chain-later", "shared amount", "final amount")

    prepared = _prepare_replay_uk_ops((later, earlier), base_ir=statute)

    assert [op.op_id for op in prepared.accepted_ops] == [
        "chain-earlier",
        "chain-later",
    ]
    assert prepared.rejected_ops == ()


def test_conserved_replay_accounts_ambiguous_text_preimage_chain_positionally() -> None:
    statute = IRStatute(
        statute_id="ukpga/1988/1",
        title="Text chain test",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old amount"),),
        ),
        supplements=(),
    )
    target = LegalAddress(path=(("section", "1"),))
    source = _source()

    def patch(op_id: str, match_text: str, replacement: str) -> LegalOperation:
        return LegalOperation(
            op_id=op_id,
            sequence=0,
            action=StructuralAction.TEXT_PATCH,
            target=target,
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text=match_text),
                replacement=replacement,
            ),
            source=source,
        )

    ops = (
        patch("chain-second", "shared amount", "second amount"),
        patch("chain-third", "shared amount", "third amount"),
        patch("chain-first", "old amount", "shared amount"),
    )
    adjudications: list[CompileAdjudication] = []

    result = replay_uk_ops_conserved(
        statute,
        ops,
        adjudications_out=adjudications,
    )

    assert result.applied_ops == ()
    assert result.statute.body.children[0].text == "old amount"
    assert len(result.filter_result.rejected_items) == 3
    assert [item.reason_code for item in result.filter_result.rejected_items] == [
        "uk_replay_text_patch_preimage_chain_blocked",
    ] * 3
    assert [item.kind for item in adjudications] == [
        "uk_replay_text_patch_preimage_chain_blocked",
    ] * 3


def test_prepare_replay_orders_renumber_before_descendant_inserts() -> None:
    """Full prepare_replay_uk_ops reorders source-late renumber before descendant inserts."""
    statute = IRStatute(
        statute_id="ukpga/1988/1",
        title="Income and Corporation Taxes Act 1988",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="262",
                    text="Chargeable gains.",
                ),
            ),
        ),
        supplements=(),
    )
    # Source order from the Finance (No. 2) Act 1992: inserts precede the renumber.
    ops = [
        LegalOperation(
            op_id="insert-subsection-2",
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("section", "262"), ("subsection", "2"))),
            payload=IRNode(kind=IRNodeKind.SUBSECTION, label="2", text="Inserted subsection 2."),
            source=_source(),
            sequence=1,
        ),
        LegalOperation(
            op_id="insert-subsection-3",
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("section", "262"), ("subsection", "3"))),
            payload=IRNode(kind=IRNodeKind.SUBSECTION, label="3", text="Inserted subsection 3."),
            source=_source(),
            sequence=2,
        ),
        LegalOperation(
            op_id="insert-subsection-4",
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("section", "262"), ("subsection", "4"))),
            payload=IRNode(kind=IRNodeKind.SUBSECTION, label="4", text="Inserted subsection 4."),
            source=_source(),
            sequence=3,
        ),
        LegalOperation(
            op_id="renumber-section-262",
            action=StructuralAction.RENUMBER,
            target=LegalAddress(path=(("section", "262"),)),
            destination=LegalAddress(path=(("section", "262"), ("subsection", "1"))),
            source=_source(),
            sequence=4,
            witness_rule_id="uk_effect_metadata_renumber_lowered",
        ),
    ]
    result = _prepare_replay_uk_ops(ops, base_ir=statute)
    ordered_ids = [op.op_id for op in result.accepted_ops]
    renumber_idx = ordered_ids.index("renumber-section-262")
    for insert_op_id in ("insert-subsection-2", "insert-subsection-3", "insert-subsection-4"):
        assert ordered_ids.index(insert_op_id) > renumber_idx, (
            f"{insert_op_id} should run after the renumber that creates subsection:1"
        )


def test_prepare_replay_renumber_before_insert_prevents_nested_subsections() -> None:
    """Putting renumber before inserts yields a flat section/subsection list."""
    statute = IRStatute(
        statute_id="ukpga/1988/1",
        title="Income and Corporation Taxes Act 1988",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="262",
                    text="Chargeable gains.",
                ),
            ),
        ),
        supplements=(),
    )
    ops = [
        LegalOperation(
            op_id="insert-subsection-2",
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("section", "262"), ("subsection", "2"))),
            payload=IRNode(kind=IRNodeKind.SUBSECTION, label="2", text="Inserted subsection 2."),
            source=_source(),
            sequence=1,
        ),
        LegalOperation(
            op_id="renumber-section-262",
            action=StructuralAction.RENUMBER,
            target=LegalAddress(path=(("section", "262"),)),
            destination=LegalAddress(path=(("section", "262"), ("subsection", "1"))),
            source=_source(),
            sequence=2,
            witness_rule_id="uk_effect_metadata_renumber_lowered",
        ),
    ]
    replayed = replay_uk_ops(statute, ops, mutation_events_out=[])
    section = replayed.body.children[0]
    assert all(child.kind == IRNodeKind.SUBSECTION for child in section.children), (
        "section children should all be subsections after renumber-then-insert"
    )
    assert {child.label for child in section.children} == {"1", "2"}
