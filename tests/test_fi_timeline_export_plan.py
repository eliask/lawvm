import datetime as dt
from dataclasses import dataclass, replace as dc_replace
from types import SimpleNamespace
from typing import Literal, cast

import pytest

from tests.corpus_pin_helpers import pinned_replay, replay_xml_for_test

import lawvm.finland.apply_group_replay as apply_group_replay
from lawvm.core.compile_result import SourcePathology
from lawvm.core.elaboration_context import TargetContext, TargetUnitKind
from lawvm.core.execution_authorization import AssessmentVerdict, ExecutionAuthorization
from lawvm.core.ir import (
    IRNode,
    LegalAddress,
    LegalOperation,
    OperationSource,
)
from lawvm.core.ir_helpers import irnode_to_text, structural_subtree_hash
from lawvm.core.operation_calculus import project_operation_identity
from lawvm.core.temporal import (
    TemporalEvent,
    TemporalOperationSelector,
    TemporalScope,
)
from lawvm.core.timeline_temporal_events import (
    TemporalOperationSelectionInput,
    build_temporal_event_selection_account,
)
from lawvm.core.write_receipt import DivergenceKind, receipt_address_string
from lawvm.core.parse_witness import ParseWitness, ResolutionWitness
from lawvm.core.observed_write_audit import ObservedWriteAudit
from lawvm.core.payload_elaboration import PayloadCompletenessWitness
from lawvm.core.provenance import MigrationEvent
from lawvm.core.recovery_kind import RecoveryKind
from lawvm.core.semantic_types import FacetKind, IRNodeKind, StructuralAction
from lawvm.core.source_witness import SourceWitness
from lawvm.core.write_receipt import WriteReceipt
from lawvm.finland.ops import (
    AmendmentOp,
    OpType,
    POST_REPEAL_ITEM_SHIFT_RULE_ID,
    PostRepealItemShiftEffect,
    ResolvedOp,
    ScopeConfidence,
    ScopeResolutionConfidence,
    ScopeResolutionSource,
    SectionPathResolutionReason,
)
from lawvm.finland.target_selector_facades import fi_chapter_target
from lawvm.finland.source_language import (
    FI_TARGET_VERSION_LANGUAGE_ADMISSION_RULE_ID,
)
from lawvm.finland.source_normalization_kinds import (
    EXPRESSION_PAYLOAD_SOURCE_POSITIONAL_WITNESS_ATTR,
    HEADING_BODY_SUBSECTION_SPLIT_RULE_ATTR,
    INTRO_LIST_TAIL_MOMENT_SPLIT_RULE_ATTR,
)
from lawvm.finland.payload_normalize import (
    SubsectionSlotAssignmentResult,
    SubsectionSlotMap,
)
from lawvm.finland.apply_group_replay import (
    ApplyGroupSnapshotRequest,
    ApplyGroupSnapshotSinks,
    emit_apply_group_snapshot_if_allowed,
)
from lawvm.finland.apply_ops_executor import _with_amendment_temporal_source
from lawvm.finland.apply_ir_ops import _relabel_paragraph_ir
from lawvm.finland._receipt_path_norm import _resolve_canonical_receipt_path
from lawvm.finland.apply_loop_state import (
    AmendmentOpIdPopulationAccount,
    AppliedGroupMemberEvidence,
    AppliedPathState,
    ApplyGroupState,
    PrimaryTimelineOwnership,
)
from lawvm.finland.process_temporal_postprocessing import (
    KumotaanTargetStatus,
    _build_kumotaan_target_candidate_account,
)
from lawvm.finland.promotion_apply_occurrence import (
    FiExpiredTemporarySectionInsertProof,
    FiMutationBoundaryAccount,
    FiMutationBoundaryDisposition,
)
from lawvm.finland.replay_history_emission import (
    EXACT_INTRO_NODE_PROJECTION_RULE_ID,
    EXACT_SECTION_INTRO_CARRIER_PROJECTION_RULE_ID,
    FI_SOURCE_COMPLETE_CHAPTER_INSERT_BASE_MERGE_RULE_ID,
    FI_SOURCE_COMPLETE_CHAPTER_INSERT_OCCUPIED_REPLACEMENT_RULE_ID,
    FI_SOURCE_COMPLETE_CHAPTER_INSERT_PARENT_LANDING_RULE_ID,
    FI_SOURCE_COMPLETE_CHAPTER_OMISSION_REPEAL_RULE_ID,
    FI_SOURCE_COMPLETE_CHAPTER_REPLACE_PARENT_LANDING_RULE_ID,
    FI_COMPLETE_SECTION_CARRIED_HEADING_RULE_ID,
    FI_COMPLETE_SECTION_FACET_NOOP_ACCOUNT_RULE_ID,
    FI_FRAGMENTARY_SECTION_FACET_NOOP_ACCOUNT_RULE_ID,
    FI_FRAGMENTARY_SECTION_SHELL_PROJECTION_RULE_ID,
    FI_EXACT_IDEMPOTENT_FACET_NOOP_RULE_ID,
    FI_EXACT_IDEMPOTENT_HEADING_NOOP_RULE_ID,
    FI_EXACT_IDEMPOTENT_SUBSECTION_NOOP_RULE_ID,
    FI_PART_REBOUND_HEADING_PROJECTION_RULE_ID,
    FI_CROSS_VERB_MOVE_RETARGET_PROJECTION_RULE_ID,
    FI_SECTION_INSERT_CHAPTER_MERGE_ABSORB_PROJECTION_RULE_ID,
    FI_SUFFIX_MIGRATION_PARENT_EFFECT_DERIVATION_RULE_ID,
    FI_SECTION_MOVE_INSERT_DESTINATION_REBIND_PROJECTION_RULE_ID,
    FI_UNSCOPED_CHAPTER_REPEAL_PARENT_LANDING_RULE_ID,
    FI_PART_REBOUND_SECTION_REPEAL_PROJECTION_RULE_ID,
    _has_unproved_semantic_projection_attrs,
    _has_unproved_native_positional_witness,
    _exact_recovery_semantic_failure_reason,
    _exact_export_evidence_failure_reason,
    _exact_idempotent_facet_noop_is_proved,
    _exact_idempotent_heading_noop_is_proved,
    _exact_idempotent_subsection_noop_is_proved,
    _exact_sparse_parent_child_recovery_projections,
    _expression_payload_projection_is_proved,
    _omission_merge_source_payload_matches_landed,
    _part_rebound_exact_subsection_projection_proof,
    _receipt_proves_exact_repeal_landing,
    _exact_target_matches_unique_covering_state,
    _typed_divergence_failure_reason,
    _timeline_bound_target_matches,
    emit_landed_exact_timeline_ops,
    emit_landed_migration_timeline_ops,
    emit_landed_recovery_timeline_ops,
    emit_granular_subsection_timeline_ops,
)
from lawvm.finland.apply_resolved_op import (
    FI_TIMELINE_PART_CONTAINER_REBIND_RULE_ID,
    _part_container_scope_repeal_host,
    _part_container_scope_repeal_target,
)
from lawvm.finland.compile_group_elaboration import (
    FI_SOURCE_COMPLETE_CONTAINER_REPLACEMENT_RULE_ID,
)
from lawvm.finland.source_model import (
    EXPRESSION_PAYLOAD_OPERATION_STRUCTURE_PROJECTION_ATTR,
    EXPRESSION_PAYLOAD_OPERATION_STRUCTURE_PROJECTION_RULE_ID,
)
from lawvm.finland.migration_ledger import MigrationLedger
from lawvm.finland.compile_group_lowering import LowerGroupRequest, lower_group
from lawvm.finland.elaborated_group import ElaboratedGroup
from lawvm.finland.kumotaan_replay import (
    _inject_pure_kumotaan_repeal_ops,
    _primary_repeal_owns_candidate,
)
from lawvm.finland.statute import ReplayState
from lawvm.finland.source_pathology import (
    FI_RENUMBER_DESTINATION_PAYLOAD_ABSENT_SOURCE_RULE_ID,
    build_timeline_export_authority_unresolved_pathology,
)
from lawvm.finland.timeline_export_plan import (
    TimelineExportMode,
    TimelineExportPlan,
    classify_timeline_export_plan,
    partition_timeline_export_members,
    resolve_exact_descendant_target,
)

def test_timeline_export_plan_wire_projection_preserves_typed_fields() -> None:
    plan = TimelineExportPlan(
        TimelineExportMode.EXACT_DESCENDANT_OPS,
        reasons=("typed_exact_descendant_targets",),
        exact_descendant_targets=("chapter:1/section:2/subsection:1",),
    )

    assert plan.to_dict() == {
        "mode": "exact_descendant_ops",
        "reasons": ["typed_exact_descendant_targets"],
        "exact_descendant_targets": ["chapter:1/section:2/subsection:1"],
    }


def test_timeline_bound_target_accepts_explicit_chapter_wrapper() -> None:
    rop = SimpleNamespace(
        resolved_target_address=LegalAddress(
            path=(
                ("chapter", "1"),
                ("section", "48"),
                ("subsection", "1"),
            )
        ),
        resolved_scope_confidence=None,
    )
    assert _timeline_bound_target_matches(
        cast(ResolvedOp, rop),
        bound_path=(
            ("chapter", "1"),
            ("section", "48"),
            ("subsection", "1"),
        ),
        expected_path=(
            ("section", "48"),
            ("subsection", "1"),
        ),
    )
    assert not _timeline_bound_target_matches(
        cast(ResolvedOp, rop),
        bound_path=(
            ("chapter", "1"),
            ("section", "49"),
            ("subsection", "1"),
        ),
        expected_path=(
            ("section", "48"),
            ("subsection", "1"),
        ),
    )
    part_wrapped = SimpleNamespace(
        resolved_target_address=LegalAddress(
            path=(
                ("part", "1"),
                ("section", "48"),
                ("subsection", "1"),
            )
        ),
        resolved_scope_confidence=None,
    )
    assert not _timeline_bound_target_matches(
        cast(ResolvedOp, part_wrapped),
        bound_path=(
            ("part", "1"),
            ("section", "48"),
            ("subsection", "1"),
        ),
        expected_path=(
            ("section", "48"),
            ("subsection", "1"),
        ),
    )

_CLEAR_BOUNDARY = FiMutationBoundaryAccount(
    FiMutationBoundaryDisposition.CLEAR
)
_VIOLATION_BOUNDARY = FiMutationBoundaryAccount(
    FiMutationBoundaryDisposition.VIOLATION,
    diagnostic_code="REPLAY_UNDECLARED_TREE_TOUCH",
    out_of_scope_paths=((("section", "unrelated"),),),
)


def test_timeline_projection_distinguishes_source_witness_from_semantic_attrs() -> None:
    source_witness = IRNode(
        kind=IRNodeKind.CONTENT,
        text="source text",
        attrs={"lawvm_source_inline_tags": ("i",)},
    )

    assert not _has_unproved_semantic_projection_attrs(source_witness)
    positional_witness = dc_replace(
        source_witness,
        attrs={
            **source_witness.attrs,
            "lawvm_source_positional_label": "1",
        },
    )
    # A native parser-order coordinate is source evidence, not an unproved
    # semantic projection.  The covering recovery lane applies a stricter
    # native-witness check, while exact descendant rows may retain it.
    assert not _has_unproved_semantic_projection_attrs(positional_witness)
    assert _has_unproved_native_positional_witness(positional_witness)
    paired_expression_witness = dc_replace(
        positional_witness,
        attrs={
            **positional_witness.attrs,
            EXPRESSION_PAYLOAD_SOURCE_POSITIONAL_WITNESS_ATTR: True,
        },
    )
    assert not _has_unproved_semantic_projection_attrs(paired_expression_witness)
    assert not _has_unproved_native_positional_witness(paired_expression_witness)
    assert _has_unproved_semantic_projection_attrs(
        dc_replace(
            source_witness,
            attrs={
                **source_witness.attrs,
                "lawvm_repeal_placeholder": "1",
            },
        )
    )
    normalized_payload = dc_replace(
        source_witness,
        attrs={
            **source_witness.attrs,
            "lawvm_payload_normalization_rule": (
                "ELAB.HEADING_TAGGED_SUBSECTION_PAYLOAD",
            ),
        },
    )
    assert _has_unproved_semantic_projection_attrs(normalized_payload)
    assert not _has_unproved_semantic_projection_attrs(
        normalized_payload,
        proved_attrs=frozenset(
            {"lawvm_payload_normalization_rule"}
        ),
    )
    assert _has_unproved_semantic_projection_attrs(
        dc_replace(
            normalized_payload,
            attrs={
                **normalized_payload.attrs,
                "lawvm_repeal_placeholder": "1",
            },
        ),
        proved_attrs=frozenset(
            {"lawvm_payload_normalization_rule"}
        ),
    )


def test_omission_merge_projection_removes_only_owned_omission_markers() -> None:
    first = _content("first")
    second = _content("second")
    source = _subsection(
        "2",
        first,
        IRNode(
            kind=IRNodeKind.OMISSION,
            attrs={"name": "omission"},
        ),
        second,
    )
    landed = _subsection("2", first, second)

    assert _omission_merge_source_payload_matches_landed(source, landed)
    assert not _omission_merge_source_payload_matches_landed(
        source,
        _subsection("2", first),
    )


def test_expression_projection_marker_is_typed_and_fail_closed() -> None:
    """The exact-facet seam admits only its registered expression marker."""

    rop, _evidence, after_body = _source_complete_chapter_heading_fixture()
    heading = after_body.children[0].children[0]
    marked_heading = dc_replace(
        heading,
        attrs={
            EXPRESSION_PAYLOAD_OPERATION_STRUCTURE_PROJECTION_ATTR: (
                EXPRESSION_PAYLOAD_OPERATION_STRUCTURE_PROJECTION_RULE_ID
            )
        },
    )
    marked_rop = dc_replace(
        rop,
        muutos_ir=marked_heading,
        amend_sub_ir=marked_heading,
    )

    assert _expression_payload_projection_is_proved(
        marked_rop,
        marked_heading,
    )
    assert _expression_payload_projection_is_proved(
        marked_rop,
        marked_heading,
        canonical_payload=marked_heading,
    )

    unowned_heading = dc_replace(
        marked_heading,
        attrs={
            EXPRESSION_PAYLOAD_OPERATION_STRUCTURE_PROJECTION_ATTR: (
                "fi.test.unowned_projection"
            )
        },
    )
    assert not _expression_payload_projection_is_proved(
        dc_replace(
            marked_rop,
            muutos_ir=unowned_heading,
            amend_sub_ir=unowned_heading,
        ),
        unowned_heading,
    )


def test_expression_projection_marker_proves_whole_section_insert_payload() -> None:
    """A section INSERT owns its projected payload through ``muutos_ir``."""

    rop, _evidence, _after_body = _section_insert_chapter_merge_fixture()
    payload = rop.muutos_ir
    assert payload is not None
    marked_payload = dc_replace(
        payload,
        attrs={
            **payload.attrs,
            EXPRESSION_PAYLOAD_OPERATION_STRUCTURE_PROJECTION_ATTR: (
                EXPRESSION_PAYLOAD_OPERATION_STRUCTURE_PROJECTION_RULE_ID
            ),
        },
    )
    marked_rop = dc_replace(rop, muutos_ir=marked_payload)

    assert _expression_payload_projection_is_proved(marked_rop, marked_payload)
    assert not _expression_payload_projection_is_proved(
        dc_replace(
            marked_rop,
            muutos_ir=dc_replace(
                marked_payload,
                attrs={
                    **marked_payload.attrs,
                    EXPRESSION_PAYLOAD_OPERATION_STRUCTURE_PROJECTION_ATTR:
                    "fi.test.unowned_projection",
                },
            ),
        ),
        dc_replace(
            marked_payload,
            attrs={
                **marked_payload.attrs,
                EXPRESSION_PAYLOAD_OPERATION_STRUCTURE_PROJECTION_ATTR:
                "fi.test.unowned_projection",
            },
        ),
    )


def test_expression_projection_marker_proves_section_heading_facet_payload() -> None:
    """A heading facet projects from the marked section payload child."""

    rop, _evidence, _after_body = _section_insert_chapter_merge_fixture()
    payload = rop.muutos_ir
    assert payload is not None
    heading = IRNode(kind=IRNodeKind.HEADING, text="Projected heading")
    marked_heading = dc_replace(
        heading,
        attrs={
            EXPRESSION_PAYLOAD_OPERATION_STRUCTURE_PROJECTION_ATTR:
            EXPRESSION_PAYLOAD_OPERATION_STRUCTURE_PROJECTION_RULE_ID,
        },
    )
    marked_section = dc_replace(
        payload,
        children=(payload.children[0], marked_heading, *payload.children[1:]),
    )
    marked_rop = dc_replace(
        rop,
        muutos_ir=marked_section,
        _op_type_seed=OpType.REPLACE,
        _target_address_override=LegalAddress(
            path=(("chapter", "8"), ("section", "3")),
            special=FacetKind.HEADING,
        ),
    )

    assert _expression_payload_projection_is_proved(marked_rop, marked_heading)


def test_exact_target_omission_recovery_reconstructs_subparagraph_facets() -> None:
    """Nested ``a/b/c`` facets must remain part of the exact proof."""

    target = (("section", "15"), ("subsection", "2"))
    paragraph_one_before = _item("1", "old first paragraph")
    paragraph_one_after = _item("1", "new first paragraph")
    paragraph_two_before = IRNode(
        kind=IRNodeKind.PARAGRAPH,
        label="2",
        children=(
            IRNode(kind=IRNodeKind.INTRO, text="old intro"),
            IRNode(
                kind=IRNodeKind.SUBPARAGRAPH,
                label="a",
                children=(_content("old a"),),
            ),
            IRNode(
                kind=IRNodeKind.SUBPARAGRAPH,
                label="b",
                children=(_content("old b"),),
            ),
            IRNode(
                kind=IRNodeKind.SUBPARAGRAPH,
                label="c",
                children=(_content("old c"),),
            ),
        ),
    )
    paragraph_two_after = dc_replace(
        paragraph_two_before,
        children=(
            paragraph_two_before.children[0],
            dc_replace(
                paragraph_two_before.children[1],
                children=(_content("new a"),),
            ),
            dc_replace(
                paragraph_two_before.children[2],
                children=(_content("new b"),),
            ),
            dc_replace(
                paragraph_two_before.children[3],
                children=(_content("new c"),),
            ),
        ),
    )
    omission = IRNode(
        kind=IRNodeKind.OMISSION,
        attrs={"name": "source-omission"},
    )
    before = _subsection("2", paragraph_one_before, paragraph_two_before, omission)
    after = _subsection("2", paragraph_one_after, paragraph_two_after)
    exact = AppliedPathState(target, before, after)
    states = (
        AppliedPathState(
            (*target, ("paragraph", "1"), ("content", "")),
            paragraph_one_before.children[0],
            paragraph_one_after.children[0],
        ),
        *tuple(
            AppliedPathState(
                (*target, ("paragraph", "2"), ("subparagraph", label), ("content", "")),
                paragraph_two_before.children[index].children[0],
                paragraph_two_after.children[index].children[0],
            )
            for index, label in enumerate(("a", "b", "c"), start=1)
        ),
    )

    assert not _exact_target_matches_unique_covering_state(exact, states)
    assert _exact_target_matches_unique_covering_state(
        exact,
        states,
        allow_omission_removal=True,
    )

    hostile_after = dc_replace(
        after,
        children=(
            after.children[0],
            dc_replace(
                after.children[1],
                children=(
                    after.children[1].children[0],
                    after.children[1].children[1],
                    dc_replace(
                        after.children[1].children[2],
                        children=(_content("unaccounted b"),),
                    ),
                    after.children[1].children[3],
                ),
            ),
        ),
    )
    assert not _exact_target_matches_unique_covering_state(
        dc_replace(exact, after_node=hostile_after),
        states,
        allow_omission_removal=True,
    )


def test_timeline_export_accepts_only_truthful_typed_prefix_divergence() -> None:
    bound = (("section", "8"), ("subsection", "2"), ("paragraph", "6"))
    landed = (*bound, ("content", ""))
    receipt = WriteReceipt(
        op_id="replace-item-6",
        helper="test",
        action="replace",
        bound_target_path=bound,
        landed_primary_path=landed,
        divergence_kind=DivergenceKind.PREFIX_OF_LANDED,
    )

    assert _typed_divergence_failure_reason(receipt) is None
    assert _typed_divergence_failure_reason(
        dc_replace(receipt, divergence_kind=DivergenceKind.EXACT_MATCH)
    ) == "landed_write_divergence_carrier_inconsistent"
    assert _typed_divergence_failure_reason(
        dc_replace(
            receipt,
            landed_primary_path=(("section", "9"),),
            divergence_kind=DivergenceKind.PREFIX_OF_LANDED,
        )
    ) == "landed_write_divergence_carrier_inconsistent"


def test_timeline_export_pathology_preserves_chapter_scope() -> None:
    pathology = build_timeline_export_authority_unresolved_pathology(
        source_statute="2099/1",
        target_path=(("chapter", "8"),),
        op_id="chapter-op",
        reason_code="test_gap",
    )
    assert pathology.target_unit_kind == "chapter"
    assert pathology.target_label == "chapter:8"


def _content(text: str) -> IRNode:
    return IRNode(kind=IRNodeKind.CONTENT, text=text)


def _item(label: str, text: str) -> IRNode:
    return IRNode(
        kind=IRNodeKind.PARAGRAPH,
        label=label,
        children=(_content(text),),
    )


def _subsection(label: str, *children: IRNode) -> IRNode:
    return IRNode(kind=IRNodeKind.SUBSECTION, label=label, children=children)


def _section(label: str, *children: IRNode) -> IRNode:
    return IRNode(kind=IRNodeKind.SECTION, label=label, children=children)


def _body(*children: IRNode) -> IRNode:
    return IRNode(kind=IRNodeKind.BODY, children=children)


def _source_complete_chapter_heading_fixture() -> tuple[
    ResolvedOp,
    AppliedGroupMemberEvidence,
    IRNode,
]:
    chapter_path = (("chapter", "7"),)
    heading_path = (*chapter_path, ("heading", ""))
    before_heading = IRNode(kind=IRNodeKind.HEADING, text="Old heading")
    after_heading = IRNode(kind=IRNodeKind.HEADING, text="New heading")
    sections = (
        _section("1", _content("one")),
        _section("2", _content("two")),
        _section("3", _content("omitted")),
    )
    before_chapter = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="7",
        children=(before_heading, *sections),
    )
    after_chapter = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="7",
        children=(after_heading, *sections),
    )
    before_body = _body(before_chapter)
    after_body = _body(after_chapter)
    source = OperationSource(
        statute_id="2099/411",
        effective="2099-01-01",
        raw_text="7 luku muutetaan seuraavasti",
    )
    target = LegalAddress(path=chapter_path, special=FacetKind.HEADING)
    op = AmendmentOp(
        op_id="replace-chapter-7-heading",
        op_type=OpType.REPLACE,
        **fi_chapter_target("7", special_raw="otsikko"),
        source_statute=source.statute_id,
    )
    op.lo = LegalOperation(
        op_id=op.op_id,
        sequence=4,
        action=StructuralAction.HEADING_REPLACE,
        target=target,
        payload=after_heading,
        source=source,
        parse_witness=ParseWitness(rule_id="fi.test.complete_chapter"),
        witness_rule_id="fi.test.complete_chapter",
    )
    source_chapter = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="7",
        children=(sections[0], sections[1]),
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=source_chapter,
        cross_ir=None,
        target_unit_kind="chapter",
        target_norm="7",
        target_chapter=None,
        target_address=target,
        op_source=source,
        payload_completeness=PayloadCompletenessWitness(
            kind="complete",
            reasons=(FI_SOURCE_COMPLETE_CONTAINER_REPLACEMENT_RULE_ID,),
            tail_policy="replace_if_target_scope_requires",
            detail={"source_child_labels": ("1", "2")},
        ),
    )
    receipt = WriteReceipt(
        op_id=op.op_id,
        helper="fi.test.chapter_heading",
        action="replace",
        bound_target_path=chapter_path,
        landed_primary_path=heading_path,
        replaced_paths=(heading_path,),
        pre_hashes={
            receipt_address_string(heading_path):
                structural_subtree_hash(before_heading)
        },
        post_hashes={
            receipt_address_string(heading_path):
                structural_subtree_hash(after_heading)
        },
        divergence_kind=DivergenceKind.PREFIX_OF_LANDED,
    )
    evidence = AppliedGroupMemberEvidence(
        rop=rop,
        disposition="APPLIED",
        boundary_account=_CLEAR_BOUNDARY,
        write_receipt=receipt,
        write_audit=ObservedWriteAudit(
            op_id=op.op_id,
            observed_changed_paths=(heading_path,),
            receipt_declared_paths=(heading_path,),
            undeclared_paths=(),
            unobserved_declared_paths=(),
            audit_status="clean",
        ),
        path_states=(
            AppliedPathState(heading_path, before_heading, after_heading),
        ),
        apply_sequence=4,
        full_tree_before=before_body,
        full_tree_after=after_body,
    )
    return rop, evidence, after_body


def _source_complete_chapter_replace_fixture() -> tuple[
    ResolvedOp,
    AppliedGroupMemberEvidence,
    IRNode,
]:
    """Build an exact chapter replacement that omits one live section."""

    chapter_path = (("chapter", "7"),)
    before_chapter = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="7",
        children=(
            IRNode(kind=IRNodeKind.HEADING, text="Chapter"),
            _section("1", _content("one")),
            _section("2", _content("two")),
            _section("3", _content("omitted")),
        ),
    )
    after_chapter = dc_replace(
        before_chapter,
        children=before_chapter.children[:3],
    )
    before_body = _body(before_chapter)
    after_body = _body(after_chapter)
    source = OperationSource(
        statute_id="2099/412",
        effective="2099-01-01",
        raw_text="7 luku muutetaan seuraavasti",
    )
    target = LegalAddress(path=chapter_path)
    op = AmendmentOp(
        op_id="replace-chapter-7",
        op_type=OpType.REPLACE,
        **fi_chapter_target("7"),
        source_statute=source.statute_id,
    )
    op.lo = LegalOperation(
        op_id=op.op_id,
        sequence=4,
        action=StructuralAction.REPLACE,
        target=target,
        payload=after_chapter,
        source=source,
        parse_witness=ParseWitness(rule_id="fi.test.complete_chapter_replace"),
        witness_rule_id="fi.test.complete_chapter_replace",
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=after_chapter,
        cross_ir=None,
        target_unit_kind="chapter",
        target_norm="7",
        target_chapter=None,
        target_address=target,
        op_source=source,
        payload_completeness=PayloadCompletenessWitness(
            kind="complete",
            reasons=(FI_SOURCE_COMPLETE_CONTAINER_REPLACEMENT_RULE_ID,),
            tail_policy="replace_if_target_scope_requires",
            detail={"source_child_labels": ("1", "2")},
        ),
    )
    receipt = WriteReceipt(
        op_id=op.op_id,
        helper="fi.test.chapter_replace",
        action="replace",
        bound_target_path=chapter_path,
        landed_primary_path=chapter_path,
        replaced_paths=(chapter_path,),
        pre_hashes={receipt_address_string(chapter_path): structural_subtree_hash(before_chapter)},
        post_hashes={receipt_address_string(chapter_path): structural_subtree_hash(after_chapter)},
        divergence_kind=DivergenceKind.EXACT_MATCH,
    )
    evidence = AppliedGroupMemberEvidence(
        rop=rop,
        disposition="APPLIED",
        boundary_account=_CLEAR_BOUNDARY,
        write_receipt=receipt,
        write_audit=ObservedWriteAudit(
            op_id=op.op_id,
            observed_changed_paths=(chapter_path,),
            receipt_declared_paths=(chapter_path,),
            undeclared_paths=(),
            unobserved_declared_paths=(),
            audit_status="clean",
        ),
        path_states=(AppliedPathState(chapter_path, before_chapter, after_chapter),),
        apply_sequence=4,
        full_tree_before=before_body,
        full_tree_after=after_body,
    )
    return rop, evidence, after_body


def _source_complete_chapter_member_inventory_fixture(
    *,
    chapter: str,
    section: str,
    op_id: str,
) -> ResolvedOp:
    """Build one typed sibling used only for the flattened-source proof."""

    path = (("chapter", chapter), ("section", section))
    payload = _section(section, _content(f"section {section}"))
    source = OperationSource(
        statute_id="2099/411",
        effective="2099-01-01",
        raw_text=f"lisätään {chapter} luvun {section} §",
    )
    op = AmendmentOp(
        op_id=op_id,
        op_type=OpType.INSERT,
        target_unit_kind="section",
        target_section=section,
        target_chapter=chapter,
        source_statute=source.statute_id,
    )
    op.lo = LegalOperation(
        op_id=op_id,
        sequence=10,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=path),
        payload=payload,
        source=source,
        parse_witness=ParseWitness(rule_id="fi.test.chapter_member_inventory"),
        witness_rule_id="fi.test.chapter_member_inventory",
    )
    return ResolvedOp.from_amendment_op(
        op,
        muutos_ir=payload,
        cross_ir=None,
        target_unit_kind="section",
        target_norm=section,
        target_chapter=chapter,
        target_address=LegalAddress(path=path),
        op_source=source,
        payload_completeness=PayloadCompletenessWitness(
            kind="complete",
            reasons=("fi.test.chapter_member_inventory",),
            tail_policy="replace_if_target_scope_requires",
        ),
    )


def _section_insert_chapter_merge_fixture() -> tuple[
    ResolvedOp,
    AppliedGroupMemberEvidence,
    IRNode,
]:
    chapter_path = (("chapter", "8"),)
    target_path = (*chapter_path, ("section", "3"))
    before_chapter = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="8",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="8 luku"),
            IRNode(kind=IRNodeKind.HEADING, text="Chapter"),
            _section("1", _content("one")),
            _section("2", _content("two")),
        ),
    )
    payload = _section("3", _content("three"))
    after_chapter = dc_replace(
        before_chapter,
        children=(*before_chapter.children, payload),
    )
    before_body = _body(before_chapter)
    after_body = _body(after_chapter)
    source = OperationSource(
        statute_id="2099/413",
        effective="2099-01-01",
        raw_text="lisätään 8 lukuun uusi 3 §",
    )
    op = AmendmentOp(
        op_id="insert-section-3-chapter-merge",
        op_type=OpType.INSERT,
        target_unit_kind="section",
        target_section="3",
        target_chapter="8",
        source_statute=source.statute_id,
    )
    op.lo = LegalOperation(
        op_id=op.op_id,
        sequence=7,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=target_path),
        payload=None,
        source=source,
        parse_witness=ParseWitness(rule_id="fi.test.section_chapter_merge"),
        witness_rule_id="fi.test.section_chapter_merge",
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=payload,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="3",
        target_chapter="8",
        target_address=LegalAddress(path=target_path),
        op_source=source,
        payload_completeness=PayloadCompletenessWitness(
            kind="complete",
            reasons=("no_sparse_or_fragmentary_signals",),
            tail_policy="replace_if_target_scope_requires",
        ),
    )
    receipt = WriteReceipt(
        op_id=op.op_id,
        helper="fi.test.section_chapter_merge",
        action="insert",
        bound_target_path=target_path,
        landed_primary_path=chapter_path,
        replaced_paths=(chapter_path,),
        recovery_rule_ids=(RecoveryKind.SECTION_INSERT_CHAPTER_MERGE_ABSORB.value,),
        pre_hashes={
            receipt_address_string(chapter_path): structural_subtree_hash(
                before_chapter
            )
        },
        post_hashes={
            receipt_address_string(chapter_path): structural_subtree_hash(
                after_chapter
            )
        },
        divergence_kind=DivergenceKind.PREFIX_OF_LANDED,
    )
    evidence = AppliedGroupMemberEvidence(
        rop=rop,
        disposition="APPLIED",
        boundary_account=_CLEAR_BOUNDARY,
        write_receipt=receipt,
        write_audit=ObservedWriteAudit(
            op_id=op.op_id,
            observed_changed_paths=(chapter_path,),
            receipt_declared_paths=(chapter_path,),
            undeclared_paths=(),
            unobserved_declared_paths=(),
            audit_status="clean",
        ),
        path_states=(AppliedPathState(chapter_path, before_chapter, after_chapter),),
        apply_sequence=7,
        full_tree_before=before_body,
        full_tree_after=after_body,
    )
    return rop, evidence, after_body


def test_section_insert_chapter_merge_projects_only_exact_child() -> None:
    rop, evidence, after_body = _section_insert_chapter_merge_fixture()
    rows: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []

    emit_apply_group_snapshot_if_allowed(
        ApplyGroupSnapshotRequest(
            state=ReplayState(ir=after_body),
            group=ApplyGroupState(
                prev_group_key=rop.resolved_group_key_view,
                group_rops=[rop],
                group_path_hint=(("chapter", "8"),),
                member_evidence=[evidence],
            ),
            amendment_id="2099/413",
            source_title="Section chapter merge",
            amendment_issue_date=None,
            amendment_effective_date=dt.date(2099, 1, 1),
            migration_ledger=None,
        ),
        ApplyGroupSnapshotSinks(
            lo_ops_out=rows,
            source_pathologies_out=pathologies,
        ),
    )

    assert len(rows) == 1
    assert rows[0].action is StructuralAction.INSERT
    assert rows[0].target.path == (("chapter", "8"), ("section", "3"))
    assert rows[0].payload is not None
    assert rows[0].payload.label == "3"
    assert rows[0].witness_rule_id == (
        FI_SECTION_INSERT_CHAPTER_MERGE_ABSORB_PROJECTION_RULE_ID
    )
    assert pathologies == []


def test_section_insert_chapter_merge_rejects_sibling_content_delta() -> None:
    rop, evidence, after_body = _section_insert_chapter_merge_fixture()
    assert evidence.full_tree_after is not None
    before_chapter = evidence.path_states[0].before_node
    chapter = evidence.path_states[0].after_node
    assert before_chapter is not None and chapter is not None
    hostile_chapter = dc_replace(
        chapter,
        children=(
            chapter.children[0],
            chapter.children[1],
            _section("1", _content("silently changed")),
            *chapter.children[3:],
        ),
    )
    hostile_after = _body(hostile_chapter)
    assert evidence.write_receipt is not None
    hostile_receipt = dc_replace(
        evidence.write_receipt,
        post_hashes={
            receipt_address_string((('chapter', '8'),)): structural_subtree_hash(
                hostile_chapter
            )
        },
    )
    hostile_evidence = dc_replace(
        evidence,
        write_receipt=hostile_receipt,
        path_states=(
            AppliedPathState(
                (('chapter', '8'),), before_chapter, hostile_chapter
            ),
        ),
        full_tree_after=hostile_after,
    )
    rows: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []

    emit_apply_group_snapshot_if_allowed(
        ApplyGroupSnapshotRequest(
            state=ReplayState(ir=hostile_after),
            group=ApplyGroupState(
                prev_group_key=rop.resolved_group_key_view,
                group_rops=[rop],
                group_path_hint=(("chapter", "8"),),
                member_evidence=[hostile_evidence],
            ),
            amendment_id="2099/413",
            source_title="Section chapter merge",
            amendment_issue_date=None,
            amendment_effective_date=dt.date(2099, 1, 1),
            migration_ledger=None,
        ),
        ApplyGroupSnapshotSinks(
            lo_ops_out=rows,
            source_pathologies_out=pathologies,
        ),
    )

    assert rows == []
    assert any(
        pathology.detail.get("reason_code")
        == "section_insert_chapter_merge_absorb_sibling_delta_invalid"
        for pathology in pathologies
    )


def _section_move_insert_destination_rebind_fixture() -> tuple[
    ResolvedOp,
    AppliedGroupMemberEvidence,
    IRNode,
    tuple[tuple[str, str], ...],
]:
    source_path = (("section", "2"),)
    target_path = (
        ("part", "3"),
        ("chapter", "7"),
        ("section", "2"),
    )
    payload = _section("2", _content("moved section"))
    before = _body(
        payload,
        IRNode(
            kind=IRNodeKind.PART,
            label="3",
            children=(IRNode(kind=IRNodeKind.CHAPTER, label="7"),),
        ),
    )
    after = _body(
        IRNode(
            kind=IRNodeKind.PART,
            label="3",
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="7",
                    children=(payload,),
                ),
            ),
        ),
    )
    source = OperationSource(
        statute_id="2099/section-move",
        effective="2099-01-01",
        raw_text="lisätään 7 lukuun uusi 2 §",
    )
    op = AmendmentOp(
        op_id="section-move-insert",
        op_type=OpType.INSERT,
        target_unit_kind="section",
        target_section="2",
        target_chapter="7",
        source_statute=source.statute_id,
    )
    op.lo = LegalOperation(
        op_id=op.op_id,
        sequence=8,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("chapter", "7"), ("section", "2"))),
        payload=None,
        source=source,
        parse_witness=ParseWitness(rule_id="fi.test.section_move_insert"),
        witness_rule_id="fi.test.section_move_insert",
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=payload,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="2",
        target_chapter="7",
        target_address=LegalAddress(path=(("chapter", "7"), ("section", "2"))),
        op_source=source,
        payload_completeness=PayloadCompletenessWitness(
            kind="complete",
            reasons=("no_sparse_or_fragmentary_signals",),
            tail_policy="replace_if_target_scope_requires",
        ),
    )
    receipt = WriteReceipt(
        op_id=op.op_id,
        helper="fi.apply.resolved_op_write",
        action="insert",
        bound_target_path=(("chapter", "7"), ("section", "2")),
        landed_primary_path=(),
        replaced_paths=((),),
        recovery_rule_ids=(
            RecoveryKind.SECTION_MOVE_INSERT_DESTINATION_REBIND.value,
        ),
        pre_hashes={"": structural_subtree_hash(before)},
        post_hashes={"": structural_subtree_hash(after)},
        divergence_kind=DivergenceKind.EXPLAINED_BY_RULE,
    )
    migration = MigrationEvent(
        event_id="mig:2099/section:2→part:3/chapter:7/section:2",
        kind="move",
        from_address=LegalAddress(path=source_path),
        to_address=LegalAddress(path=target_path),
        source_statute=source.statute_id,
    )
    evidence = AppliedGroupMemberEvidence(
        rop=rop,
        disposition="APPLIED",
        boundary_account=_CLEAR_BOUNDARY,
        write_receipt=receipt,
        write_audit=ObservedWriteAudit(
            op_id=op.op_id,
            observed_changed_paths=((),),
            receipt_declared_paths=((),),
            undeclared_paths=(),
            unobserved_declared_paths=(),
            audit_status="clean",
        ),
        path_states=(AppliedPathState((), before, after),),
        migration_events=(migration,),
        apply_sequence=8,
        full_tree_before=before,
        full_tree_after=after,
    )
    return rop, evidence, after, target_path


def test_section_move_insert_destination_rebind_projects_typed_move() -> None:
    rop, evidence, after, target_path = (
        _section_move_insert_destination_rebind_fixture()
    )
    rows: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []

    owned = emit_landed_recovery_timeline_ops(
        [rop],
        (evidence,),
        rows,
        "2099/section-move",
        "Section move",
        None,
        dt.date(2099, 1, 1),
        pathologies,
    )

    assert owned == frozenset({rop.op_id})
    assert pathologies == []
    assert len(rows) == 1
    assert rows[0].action is StructuralAction.INSERT
    assert rows[0].target.path == target_path
    assert rows[0].payload == _section("2", _content("moved section"))
    assert rows[0].witness_rule_id == (
        FI_SECTION_MOVE_INSERT_DESTINATION_REBIND_PROJECTION_RULE_ID
    )

    hostile_after = dc_replace(
        after,
        children=(
            dc_replace(
                after.children[0],
                children=(
                    dc_replace(
                        after.children[0].children[0],
                        children=(_section("2", _content("hostile")),),
                    ),
                ),
            ),
        ),
    )
    hostile = dc_replace(
        evidence,
        full_tree_after=hostile_after,
        path_states=(AppliedPathState((), evidence.full_tree_before, hostile_after),),
        write_receipt=dc_replace(
            evidence.write_receipt
            if evidence.write_receipt is not None
            else pytest.fail("section-move fixture must carry a write receipt"),
            post_hashes={"": structural_subtree_hash(hostile_after)},
        ),
    )
    hostile_rows: list[LegalOperation] = []
    hostile_pathologies: list[SourcePathology] = []
    emit_landed_recovery_timeline_ops(
        [rop],
        (hostile,),
        hostile_rows,
        "2099/section-move",
        "Section move",
        None,
        dt.date(2099, 1, 1),
        hostile_pathologies,
    )
    assert hostile_rows == []
    assert any(
        pathology.detail.get("reason_code")
        == "section_move_insert_destination_rebind_target_transition_invalid"
        for pathology in hostile_pathologies
    )

    # The migration destination is part of the apply-owned target contract;
    # it may not silently disagree with the canonical operation/receipt target
    # while still presenting a valid full-tree move.
    before = evidence.full_tree_before
    assert before is not None
    payload = after.children[0].children[0].children[0]
    before_two_chapters = dc_replace(
        before,
        children=(
            before.children[0],
            dc_replace(
                before.children[1],
                children=(
                    IRNode(kind=IRNodeKind.CHAPTER, label="7"),
                    IRNode(kind=IRNodeKind.CHAPTER, label="8"),
                ),
            ),
        ),
    )
    after_two_chapters = _body(
        IRNode(
            kind=IRNodeKind.PART,
            label="3",
            children=(
                IRNode(kind=IRNodeKind.CHAPTER, label="7"),
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="8",
                    children=(payload,),
                ),
            ),
        ),
    )
    misbound_migration = dc_replace(
        evidence.migration_events[0],
        event_id="mig:2099/section:2→part:3/chapter:8/section:2",
        to_address=LegalAddress(
            path=(("part", "3"), ("chapter", "8"), ("section", "2"))
        ),
    )
    misbound = dc_replace(
        evidence,
        full_tree_before=before_two_chapters,
        full_tree_after=after_two_chapters,
        path_states=(
            AppliedPathState((), before_two_chapters, after_two_chapters),
        ),
        migration_events=(misbound_migration,),
        write_receipt=dc_replace(
            evidence.write_receipt
            if evidence.write_receipt is not None
            else pytest.fail("section-move fixture must carry a write receipt"),
            pre_hashes={"": structural_subtree_hash(before_two_chapters)},
            post_hashes={"": structural_subtree_hash(after_two_chapters)},
        ),
    )
    misbound_rows: list[LegalOperation] = []
    misbound_pathologies: list[SourcePathology] = []
    emit_landed_recovery_timeline_ops(
        [rop],
        (misbound,),
        misbound_rows,
        "2099/section-move",
        "Section move",
        None,
        dt.date(2099, 1, 1),
        misbound_pathologies,
    )
    assert misbound_rows == []
    assert any(
        pathology.detail.get("reason_code")
        == "section_move_insert_destination_rebind_migration_mismatch"
        for pathology in misbound_pathologies
    )


def test_complete_chapter_carrier_projects_only_proved_omitted_child() -> None:
    rop, evidence, after_body = _source_complete_chapter_heading_fixture()
    rows: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []

    emit_apply_group_snapshot_if_allowed(
        ApplyGroupSnapshotRequest(
            state=ReplayState(ir=after_body),
            group=ApplyGroupState(
                prev_group_key=rop.resolved_group_key_view,
                group_rops=[rop],
                group_path_hint=(("chapter", "7"),),
                member_evidence=[evidence],
            ),
            amendment_id="2099/411",
            source_title="Complete chapter",
            amendment_issue_date=None,
            amendment_effective_date=dt.date(2099, 1, 1),
            migration_ledger=None,
        ),
        ApplyGroupSnapshotSinks(
            lo_ops_out=rows,
            source_pathologies_out=pathologies,
        ),
    )

    omission_rows = [
        row
        for row in rows
        if row.witness_rule_id
        == FI_SOURCE_COMPLETE_CHAPTER_OMISSION_REPEAL_RULE_ID
    ]
    assert [(row.action, row.target.path) for row in omission_rows] == [
        (
            StructuralAction.REPEAL,
            (("chapter", "7"), ("section", "3")),
        )
    ]
    assert rop.op.lo is not None
    assert omission_rows[0].parse_witness == rop.op.lo.parse_witness
    assert omission_rows[0].execution_authorization is None
    # The heading facet remains a localized refusal; only the separately
    # proved omitted-child effect receives timeline authority.
    assert any(
        pathology.detail.get("reason_code")
        == "timeline_export_address_identity_unsupported"
        for pathology in pathologies
    )


def test_complete_chapter_replace_projects_omitted_child_from_exact_landing() -> None:
    rop, evidence, after_body = _source_complete_chapter_replace_fixture()
    rows: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []

    emit_apply_group_snapshot_if_allowed(
        ApplyGroupSnapshotRequest(
            state=ReplayState(ir=after_body),
            group=ApplyGroupState(
                prev_group_key=rop.resolved_group_key_view,
                group_rops=[rop],
                group_path_hint=(("chapter", "7"),),
                member_evidence=[evidence],
            ),
            amendment_id="2099/412",
            source_title="Complete chapter replacement",
            amendment_issue_date=None,
            amendment_effective_date=dt.date(2099, 1, 1),
            migration_ledger=None,
        ),
        ApplyGroupSnapshotSinks(
            lo_ops_out=rows,
            source_pathologies_out=pathologies,
        ),
    )

    omission_rows = [
        row
        for row in rows
        if row.witness_rule_id == FI_SOURCE_COMPLETE_CHAPTER_OMISSION_REPEAL_RULE_ID
    ]
    assert [(row.action, row.target.path) for row in omission_rows] == [
        (StructuralAction.REPEAL, (("chapter", "7"), ("section", "3")))
    ]
    parent_rows = [row for row in rows if row.target.path == (("chapter", "7"),)]
    assert len(parent_rows) == 1
    assert parent_rows[0].witness_rule_id == (
        FI_SOURCE_COMPLETE_CHAPTER_REPLACE_PARENT_LANDING_RULE_ID
    )
    assert parent_rows[0].snapshot_ownership == "complete_subtree"
    assert parent_rows[0].payload is not None
    assert "lawvm_tail_policy" not in parent_rows[0].payload.attrs
    assert pathologies == []


def test_complete_chapter_carrier_accepts_source_children_not_live_yet() -> None:
    """A complete source container may name children added by later members."""

    rop, evidence, after_body = _source_complete_chapter_heading_fixture()
    assert rop.payload_completeness is not None
    superset_witness = dc_replace(
        rop.payload_completeness,
        detail={"source_child_labels": ("1", "2", "3", "4")},
    )
    rop = dc_replace(rop, payload_completeness=superset_witness)
    evidence = dc_replace(evidence, rop=rop)
    rows: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []

    emit_apply_group_snapshot_if_allowed(
        ApplyGroupSnapshotRequest(
            state=ReplayState(ir=after_body),
            group=ApplyGroupState(
                prev_group_key=rop.resolved_group_key_view,
                group_rops=[rop],
                group_path_hint=(('chapter', '7'),),
                member_evidence=[evidence],
            ),
            amendment_id="2099/411",
            source_title="Complete chapter",
            amendment_issue_date=None,
            amendment_effective_date=dt.date(2099, 1, 1),
            migration_ledger=None,
        ),
        ApplyGroupSnapshotSinks(
            lo_ops_out=rows,
            source_pathologies_out=pathologies,
        ),
    )

    assert not any(
        pathology.detail.get("reason_code")
        == "source_complete_chapter_omission_child_account_mismatch"
        for pathology in pathologies
    )
    assert not any(
        row.witness_rule_id == FI_SOURCE_COMPLETE_CHAPTER_OMISSION_REPEAL_RULE_ID
        for row in rows
    )
    assert any(
        pathology.detail.get("reason_code")
        == "timeline_export_address_identity_unsupported"
        for pathology in pathologies
    )


def test_complete_chapter_carrier_accounts_flattened_cross_chapter_member_inventory() -> None:
    """Typed sibling targets may prove a flattened source inventory only."""

    rop, evidence, after_body = _source_complete_chapter_heading_fixture()
    local_member = _source_complete_chapter_member_inventory_fixture(
        chapter="7",
        section="1",
        op_id="insert-chapter-7-section-1",
    )
    foreign_member = _source_complete_chapter_member_inventory_fixture(
        chapter="8",
        section="2",
        op_id="insert-chapter-8-section-2",
    )
    rows: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []

    emit_apply_group_snapshot_if_allowed(
        ApplyGroupSnapshotRequest(
            state=ReplayState(ir=after_body),
            group=ApplyGroupState(
                prev_group_key=rop.resolved_group_key_view,
                group_rops=[rop],
                group_path_hint=(("chapter", "7"),),
                member_evidence=[evidence],
            ),
            amendment_id="2099/411",
            source_title="Complete chapter",
            amendment_issue_date=None,
            amendment_effective_date=dt.date(2099, 1, 1),
            migration_ledger=None,
            amendment_rops=(rop, local_member, foreign_member),
        ),
        ApplyGroupSnapshotSinks(
            lo_ops_out=rows,
            source_pathologies_out=pathologies,
        ),
    )

    assert not any(
        pathology.detail.get("reason_code")
        == "source_complete_chapter_omission_child_account_mismatch"
        for pathology in pathologies
    )
    assert not any(
        row.witness_rule_id == FI_SOURCE_COMPLETE_CHAPTER_OMISSION_REPEAL_RULE_ID
        for row in rows
    )
    # The heading facet still has its separate address-identity residual; the
    # sibling inventory only proves source accounting and never authorizes a
    # heading or child mutation.
    assert any(
        pathology.detail.get("reason_code")
        == "timeline_export_address_identity_unsupported"
        for pathology in pathologies
    )


def test_complete_chapter_carrier_rejects_duplicate_sibling_inventory_member() -> None:
    """A repeated canonical sibling cannot prove a one-to-one source census."""

    rop, evidence, after_body = _source_complete_chapter_heading_fixture()
    local_member = _source_complete_chapter_member_inventory_fixture(
        chapter="7",
        section="1",
        op_id="insert-chapter-7-section-1",
    )
    duplicate_member = _source_complete_chapter_member_inventory_fixture(
        chapter="7",
        section="1",
        op_id="insert-chapter-7-section-1-duplicate",
    )
    foreign_member = _source_complete_chapter_member_inventory_fixture(
        chapter="8",
        section="2",
        op_id="insert-chapter-8-section-2",
    )
    rows: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []

    emit_apply_group_snapshot_if_allowed(
        ApplyGroupSnapshotRequest(
            state=ReplayState(ir=after_body),
            group=ApplyGroupState(
                prev_group_key=rop.resolved_group_key_view,
                group_rops=[rop],
                group_path_hint=(("chapter", "7"),),
                member_evidence=[evidence],
            ),
            amendment_id="2099/411",
            source_title="Complete chapter",
            amendment_issue_date=None,
            amendment_effective_date=dt.date(2099, 1, 1),
            migration_ledger=None,
            amendment_rops=(rop, local_member, duplicate_member, foreign_member),
        ),
        ApplyGroupSnapshotSinks(
            lo_ops_out=rows,
            source_pathologies_out=pathologies,
        ),
    )

    assert any(
        pathology.detail.get("reason_code")
        == "source_complete_chapter_omission_child_account_duplicate_member"
        for pathology in pathologies
    ), pathologies
    assert not any(
        row.witness_rule_id == FI_SOURCE_COMPLETE_CHAPTER_OMISSION_REPEAL_RULE_ID
        for row in rows
    )


def test_complete_chapter_carrier_rejects_incomplete_sibling_inventory_member() -> None:
    """A partial canonical sibling census cannot fall back to omission proof."""

    rop, evidence, after_body = _source_complete_chapter_heading_fixture()
    local_member = _source_complete_chapter_member_inventory_fixture(
        chapter="7",
        section="1",
        op_id="insert-chapter-7-section-1",
    )
    rows: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []

    emit_apply_group_snapshot_if_allowed(
        ApplyGroupSnapshotRequest(
            state=ReplayState(ir=after_body),
            group=ApplyGroupState(
                prev_group_key=rop.resolved_group_key_view,
                group_rops=[rop],
                group_path_hint=(("chapter", "7"),),
                member_evidence=[evidence],
            ),
            amendment_id="2099/411",
            source_title="Complete chapter",
            amendment_issue_date=None,
            amendment_effective_date=dt.date(2099, 1, 1),
            migration_ledger=None,
            amendment_rops=(rop, local_member),
        ),
        ApplyGroupSnapshotSinks(
            lo_ops_out=rows,
            source_pathologies_out=pathologies,
        ),
    )

    assert any(
        pathology.detail.get("reason_code")
        == "source_complete_chapter_omission_child_account_incomplete_member_inventory"
        for pathology in pathologies
    ), pathologies
    assert not any(
        row.witness_rule_id == FI_SOURCE_COMPLETE_CHAPTER_OMISSION_REPEAL_RULE_ID
        for row in rows
    )


def test_complete_chapter_carrier_rejects_foreign_only_sibling_inventory() -> None:
    """A complete foreign-only census cannot prove the local chapter target."""

    rop, evidence, after_body = _source_complete_chapter_heading_fixture()
    foreign_first = _source_complete_chapter_member_inventory_fixture(
        chapter="8",
        section="1",
        op_id="insert-chapter-8-section-1",
    )
    foreign_second = _source_complete_chapter_member_inventory_fixture(
        chapter="8",
        section="2",
        op_id="insert-chapter-8-section-2",
    )
    rows: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []

    emit_apply_group_snapshot_if_allowed(
        ApplyGroupSnapshotRequest(
            state=ReplayState(ir=after_body),
            group=ApplyGroupState(
                prev_group_key=rop.resolved_group_key_view,
                group_rops=[rop],
                group_path_hint=(("chapter", "7"),),
                member_evidence=[evidence],
            ),
            amendment_id="2099/411",
            source_title="Complete chapter",
            amendment_issue_date=None,
            amendment_effective_date=dt.date(2099, 1, 1),
            migration_ledger=None,
            amendment_rops=(rop, foreign_first, foreign_second),
        ),
        ApplyGroupSnapshotSinks(
            lo_ops_out=rows,
            source_pathologies_out=pathologies,
        ),
    )

    assert any(
        pathology.detail.get("reason_code")
        == "source_complete_chapter_omission_child_account_incomplete_member_inventory"
        for pathology in pathologies
    ), pathologies
    assert not any(
        row.witness_rule_id == FI_SOURCE_COMPLETE_CHAPTER_OMISSION_REPEAL_RULE_ID
        for row in rows
    )


def test_complete_chapter_carrier_rejects_heading_only_sibling_inventory() -> None:
    """A supplied inventory containing only the heading is not a census."""

    rop, evidence, after_body = _source_complete_chapter_heading_fixture()
    rows: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []

    emit_apply_group_snapshot_if_allowed(
        ApplyGroupSnapshotRequest(
            state=ReplayState(ir=after_body),
            group=ApplyGroupState(
                prev_group_key=rop.resolved_group_key_view,
                group_rops=[rop],
                group_path_hint=(("chapter", "7"),),
                member_evidence=[evidence],
            ),
            amendment_id="2099/411",
            source_title="Complete chapter",
            amendment_issue_date=None,
            amendment_effective_date=dt.date(2099, 1, 1),
            migration_ledger=None,
            amendment_rops=(rop,),
        ),
        ApplyGroupSnapshotSinks(
            lo_ops_out=rows,
            source_pathologies_out=pathologies,
        ),
    )

    assert any(
        pathology.detail.get("reason_code")
        == "source_complete_chapter_omission_child_account_incomplete_member_inventory"
        for pathology in pathologies
    ), pathologies
    assert not any(
        row.witness_rule_id == FI_SOURCE_COMPLETE_CHAPTER_OMISSION_REPEAL_RULE_ID
        for row in rows
    )


def test_complete_chapter_carrier_rejects_incomparable_child_sets() -> None:
    """A mixed add/remove set stays a typed refusal until separately owned."""

    rop, evidence, after_body = _source_complete_chapter_heading_fixture()
    assert rop.payload_completeness is not None
    incomparable_witness = dc_replace(
        rop.payload_completeness,
        detail={"source_child_labels": ("1", "4")},
    )
    rop = dc_replace(rop, payload_completeness=incomparable_witness)
    evidence = dc_replace(evidence, rop=rop)
    rows: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []

    emit_apply_group_snapshot_if_allowed(
        ApplyGroupSnapshotRequest(
            state=ReplayState(ir=after_body),
            group=ApplyGroupState(
                prev_group_key=rop.resolved_group_key_view,
                group_rops=[rop],
                group_path_hint=(('chapter', '7'),),
                member_evidence=[evidence],
            ),
            amendment_id="2099/411",
            source_title="Complete chapter",
            amendment_issue_date=None,
            amendment_effective_date=dt.date(2099, 1, 1),
            migration_ledger=None,
        ),
        ApplyGroupSnapshotSinks(
            lo_ops_out=rows,
            source_pathologies_out=pathologies,
        ),
    )

    assert not any(
        row.witness_rule_id == FI_SOURCE_COMPLETE_CHAPTER_OMISSION_REPEAL_RULE_ID
        for row in rows
    )
    assert any(
        pathology.detail.get("reason_code")
        == "source_complete_chapter_omission_child_account_mismatch"
        for pathology in pathologies
    )


def test_complete_chapter_omission_guard_rejects_child_touch_in_production() -> None:
    rop, evidence, _ = _source_complete_chapter_heading_fixture()
    assert evidence.full_tree_after is not None
    after_chapter = evidence.full_tree_after.children[0]
    hostile_chapter = dc_replace(
        after_chapter,
        children=(
            *after_chapter.children[:-1],
            _section("3", _content("silently changed")),
        ),
    )
    hostile_after = _body(hostile_chapter)
    rows: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []

    emit_apply_group_snapshot_if_allowed(
        ApplyGroupSnapshotRequest(
            state=ReplayState(ir=hostile_after),
            group=ApplyGroupState(
                prev_group_key=rop.resolved_group_key_view,
                group_rops=[rop],
                group_path_hint=(("chapter", "7"),),
                member_evidence=[
                    dc_replace(evidence, full_tree_after=hostile_after)
                ],
            ),
            amendment_id="2099/411",
            source_title="Complete chapter",
            amendment_issue_date=None,
            amendment_effective_date=dt.date(2099, 1, 1),
            migration_ledger=None,
        ),
        ApplyGroupSnapshotSinks(
            lo_ops_out=rows,
            source_pathologies_out=pathologies,
        ),
    )

    assert not any(
        row.witness_rule_id
        == FI_SOURCE_COMPLETE_CHAPTER_OMISSION_REPEAL_RULE_ID
        for row in rows
    )
    assert any(
        pathology.detail.get("reason_code")
        == "source_complete_chapter_omission_heading_write_touched_children"
        for pathology in pathologies
    )


def _source_complete_chapter_parent_landing_fixture() -> tuple[
    ResolvedOp,
    AppliedGroupMemberEvidence,
    IRNode,
]:
    """Build a complete unscoped chapter INSERT that landed through a part."""

    parent_path = (("part", "3"),)
    chapter_path = (("chapter", "7"),)
    existing_chapter = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="6",
        children=(_section("1", _content("existing")),),
    )
    payload = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="7",
        children=(
            _section("1", _content("one")),
            _section("2", _content("two")),
        ),
    )
    before_part = IRNode(
        kind=IRNodeKind.PART,
        label="3",
        children=(existing_chapter,),
    )
    after_part = IRNode(
        kind=IRNodeKind.PART,
        label="3",
        children=(existing_chapter, payload),
    )
    before_body = _body(before_part)
    after_body = _body(after_part)
    source = OperationSource(
        statute_id="2099/412",
        effective="2099-01-01",
        raw_text="7 luku lisätään tähän lakiin",
    )
    op = AmendmentOp(
        op_id="insert-chapter-7-through-part",
        op_type=OpType.INSERT,
        **fi_chapter_target("7"),
        source_statute=source.statute_id,
    )
    op.lo = LegalOperation(
        op_id=op.op_id,
        sequence=6,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=chapter_path),
        payload=payload,
        source=source,
        parse_witness=ParseWitness(rule_id="fi.test.complete_chapter_insert"),
        witness_rule_id="fi.test.complete_chapter_insert",
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=payload,
        cross_ir=None,
        target_unit_kind="chapter",
        target_norm="7",
        target_chapter=None,
        target_address=LegalAddress(path=chapter_path),
        op_source=source,
        payload_completeness=PayloadCompletenessWitness(
            kind="complete",
            reasons=(FI_SOURCE_COMPLETE_CONTAINER_REPLACEMENT_RULE_ID,),
            tail_policy="replace_if_target_scope_requires",
            detail={"source_child_labels": ("1", "2")},
        ),
    )
    receipt = WriteReceipt(
        op_id=op.op_id,
        helper="fi.test.complete_chapter_insert_parent",
        action="insert",
        bound_target_path=chapter_path,
        landed_primary_path=parent_path,
        replaced_paths=(parent_path,),
        pre_hashes={receipt_address_string(parent_path): structural_subtree_hash(before_part)},
        post_hashes={receipt_address_string(parent_path): structural_subtree_hash(after_part)},
        divergence_kind=DivergenceKind.UNEXPLAINED_DIVERGENCE,
    )
    evidence = AppliedGroupMemberEvidence(
        rop=rop,
        disposition="APPLIED",
        boundary_account=_CLEAR_BOUNDARY,
        write_receipt=receipt,
        write_audit=ObservedWriteAudit(
            op_id=op.op_id,
            observed_changed_paths=(parent_path,),
            receipt_declared_paths=(parent_path,),
            undeclared_paths=(),
            unobserved_declared_paths=(),
            audit_status="clean",
        ),
        path_states=(AppliedPathState(parent_path, before_part, after_part),),
        apply_sequence=6,
        full_tree_before=before_body,
        full_tree_after=after_body,
    )
    return rop, evidence, after_body


def test_complete_chapter_insert_parent_landing_projects_qualified_insert() -> None:
    rop, evidence, after_body = _source_complete_chapter_parent_landing_fixture()
    rows: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []

    emit_apply_group_snapshot_if_allowed(
        ApplyGroupSnapshotRequest(
            state=ReplayState(ir=after_body),
            group=ApplyGroupState(
                prev_group_key=rop.resolved_group_key_view,
                group_rops=[rop],
                group_path_hint=(("part", "3"),),
                member_evidence=[evidence],
            ),
            amendment_id="2099/412",
            source_title="Complete chapter insert",
            amendment_issue_date=None,
            amendment_effective_date=dt.date(2099, 1, 1),
            migration_ledger=None,
        ),
        ApplyGroupSnapshotSinks(
            lo_ops_out=rows,
            source_pathologies_out=pathologies,
        ),
    )

    assert len(rows) == 1
    assert rows[0].action is StructuralAction.INSERT
    assert rows[0].target.path == (("part", "3"), ("chapter", "7"))
    after_part = evidence.path_states[0].after_node
    assert after_part is not None
    assert rows[0].payload == after_part.children[1]
    assert rows[0].witness_rule_id == (
        FI_SOURCE_COMPLETE_CHAPTER_INSERT_PARENT_LANDING_RULE_ID
    )
    assert pathologies == []


def test_complete_chapter_insert_parent_landing_rejects_sibling_touch() -> None:
    rop, evidence, _ = _source_complete_chapter_parent_landing_fixture()
    assert evidence.full_tree_before is not None
    assert evidence.full_tree_after is not None
    before_part = evidence.path_states[0].before_node
    after_part = evidence.path_states[0].after_node
    assert before_part is not None and after_part is not None
    changed_existing = dc_replace(
        before_part.children[0],
        children=(_section("1", _content("silently changed")),),
    )
    hostile_after_part = dc_replace(
        after_part,
        children=(changed_existing, *after_part.children[1:]),
    )
    hostile_after = _body(hostile_after_part)
    parent_path = (("part", "3"),)
    assert evidence.write_receipt is not None
    hostile_receipt = dc_replace(
        evidence.write_receipt,
        post_hashes={
            receipt_address_string(parent_path): structural_subtree_hash(
                hostile_after_part
            )
        },
    )
    hostile_evidence = dc_replace(
        evidence,
        write_receipt=hostile_receipt,
        path_states=(
            AppliedPathState(parent_path, before_part, hostile_after_part),
        ),
        full_tree_after=hostile_after,
    )
    rows: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []

    emit_apply_group_snapshot_if_allowed(
        ApplyGroupSnapshotRequest(
            state=ReplayState(ir=hostile_after),
            group=ApplyGroupState(
                prev_group_key=rop.resolved_group_key_view,
                group_rops=[rop],
                group_path_hint=parent_path,
                member_evidence=[hostile_evidence],
            ),
            amendment_id="2099/412",
            source_title="Complete chapter insert",
            amendment_issue_date=None,
            amendment_effective_date=dt.date(2099, 1, 1),
            migration_ledger=None,
        ),
        ApplyGroupSnapshotSinks(
            lo_ops_out=rows,
            source_pathologies_out=pathologies,
        ),
    )

    assert rows == []
    assert any(
        pathology.detail.get("reason_code")
        == "source_complete_chapter_insert_full_tree_delta_invalid"
        for pathology in pathologies
    )


def _source_complete_chapter_base_merge_fixture() -> tuple[
    ResolvedOp,
    AppliedGroupMemberEvidence,
    IRNode,
]:
    """Build a complete unscoped chapter INSERT over an occupied base slot."""

    parent_path = (("part", "3"),)
    chapter_path = (("chapter", "7"),)
    qualified_path = (*parent_path, *chapter_path)
    sibling = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="6",
        children=(_section("1", _content("sibling")),),
    )
    before_chapter = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="7",
        children=(_section("1", _content("old")),),
    )
    payload = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="7",
        children=(
            _section("1", _content("new")),
            _section("2", _content("added")),
        ),
    )
    before_part = IRNode(
        kind=IRNodeKind.PART,
        label="3",
        children=(sibling, before_chapter),
    )
    after_part = IRNode(
        kind=IRNodeKind.PART,
        label="3",
        children=(sibling, payload),
    )
    before_body = _body(before_part)
    after_body = _body(after_part)
    source = OperationSource(
        statute_id="2099/414",
        effective="2099-01-01",
        raw_text="lisätään uusi 7 luku",
    )
    op = AmendmentOp(
        op_id="insert-chapter-7-base-merge",
        op_type=OpType.INSERT,
        **fi_chapter_target("7"),
        source_statute=source.statute_id,
    )
    op.lo = LegalOperation(
        op_id=op.op_id,
        sequence=6,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=chapter_path),
        payload=payload,
        source=source,
        parse_witness=ParseWitness(rule_id="fi.test.complete_chapter_insert_base_merge"),
        witness_rule_id="fi.test.complete_chapter_insert_base_merge",
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=payload,
        cross_ir=None,
        target_unit_kind="chapter",
        target_norm="7",
        target_chapter=None,
        target_address=LegalAddress(path=chapter_path),
        op_source=source,
        payload_completeness=PayloadCompletenessWitness(
            kind="complete",
            reasons=(FI_SOURCE_COMPLETE_CONTAINER_REPLACEMENT_RULE_ID,),
            tail_policy="replace_if_target_scope_requires",
            detail={"source_child_labels": ("1", "2")},
        ),
    )
    receipt = WriteReceipt(
        op_id=op.op_id,
        helper="_apply_container_op",
        action="insert",
        bound_target_path=chapter_path,
        landed_primary_path=qualified_path,
        replaced_paths=(qualified_path,),
        pre_hashes={
            receipt_address_string(qualified_path): structural_subtree_hash(before_chapter),
        },
        post_hashes={
            receipt_address_string(qualified_path): structural_subtree_hash(payload),
        },
        divergence_kind=DivergenceKind.UNEXPLAINED_DIVERGENCE,
    )
    evidence = AppliedGroupMemberEvidence(
        rop=rop,
        disposition="APPLIED",
        boundary_account=_CLEAR_BOUNDARY,
        write_receipt=receipt,
        write_audit=ObservedWriteAudit(
            op_id=op.op_id,
            observed_changed_paths=(qualified_path,),
            receipt_declared_paths=(qualified_path,),
            undeclared_paths=(),
            unobserved_declared_paths=(),
            audit_status="clean",
        ),
        path_states=(AppliedPathState(qualified_path, before_chapter, payload),),
        apply_sequence=6,
        full_tree_before=before_body,
        full_tree_after=after_body,
    )
    return rop, evidence, after_body


def test_complete_chapter_insert_base_merge_projects_qualified_insert() -> None:
    rop, evidence, after_body = _source_complete_chapter_base_merge_fixture()
    rows: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []

    emit_apply_group_snapshot_if_allowed(
        ApplyGroupSnapshotRequest(
            state=ReplayState(ir=after_body),
            group=ApplyGroupState(
                prev_group_key=rop.resolved_group_key_view,
                group_rops=[rop],
                group_path_hint=(("part", "3"), ("chapter", "7")),
                member_evidence=[evidence],
            ),
            amendment_id="2099/414",
            source_title="Complete chapter base merge",
            amendment_issue_date=None,
            amendment_effective_date=dt.date(2099, 1, 1),
            migration_ledger=None,
        ),
        ApplyGroupSnapshotSinks(
            lo_ops_out=rows,
            source_pathologies_out=pathologies,
        ),
    )

    assert len(rows) == 1
    assert rows[0].action is StructuralAction.INSERT
    assert rows[0].target.path == (("part", "3"), ("chapter", "7"))
    assert rows[0].payload is not None
    assert rows[0].snapshot_ownership == "complete_subtree"
    assert "lawvm_tail_policy" not in rows[0].payload.attrs
    assert "lawvm_payload_completeness_kind" not in rows[0].payload.attrs
    assert rows[0].witness_rule_id == (
        FI_SOURCE_COMPLETE_CHAPTER_INSERT_BASE_MERGE_RULE_ID
    )
    assert pathologies == []


def test_landed_exact_complete_chapter_snapshot_names_snapshot_ownership() -> None:
    """A complete container row must name complete-subtree ownership after export.

    The apply fold does not stamp source-only markers onto the live node.  The
    exact timeline row is nevertheless a complete chapter snapshot, so the
    exporter names ``LegalOperation.snapshot_ownership`` from the typed witness;
    otherwise a same-date descendant row can be treated as sparse and resurrect
    stale base children during materialization.
    """

    rop, evidence, _after_body = _source_complete_chapter_base_merge_fixture()
    rows: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []

    emitted = emit_landed_exact_timeline_ops(
        [rop],
        (evidence,),
        rows,
        "2099/414",
        "Complete chapter base merge",
        None,
        dt.date(2099, 1, 1),
        pathologies,
    )

    assert emitted == frozenset({rop.op_id})
    assert pathologies == []
    assert len(rows) == 1
    assert rows[0].target.path == (("part", "3"), ("chapter", "7"))
    assert rows[0].payload is not None
    assert rows[0].snapshot_ownership == "complete_subtree"
    assert "lawvm_tail_policy" not in rows[0].payload.attrs
    assert "lawvm_payload_completeness_kind" not in rows[0].payload.attrs


def test_complete_chapter_insert_base_merge_rejects_sibling_touch() -> None:
    rop, evidence, after_body = _source_complete_chapter_base_merge_fixture()
    assert evidence.full_tree_before is not None
    part = next(
        child
        for child in after_body.children
        if child.kind is IRNodeKind.PART and child.label == "3"
    )
    changed_sibling = dc_replace(
        part.children[0],
        children=(_section("1", _content("silently changed")),),
    )
    hostile_part = dc_replace(
        part,
        children=(changed_sibling, part.children[1]),
    )
    hostile_after = _body(hostile_part)
    rows: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []
    emit_apply_group_snapshot_if_allowed(
        ApplyGroupSnapshotRequest(
            state=ReplayState(ir=hostile_after),
            group=ApplyGroupState(
                prev_group_key=rop.resolved_group_key_view,
                group_rops=[rop],
                group_path_hint=(("part", "3"), ("chapter", "7")),
                member_evidence=[dc_replace(evidence, full_tree_after=hostile_after)],
            ),
            amendment_id="2099/414",
            source_title="Complete chapter base merge",
            amendment_issue_date=None,
            amendment_effective_date=dt.date(2099, 1, 1),
            migration_ledger=None,
        ),
        ApplyGroupSnapshotSinks(
            lo_ops_out=rows,
            source_pathologies_out=pathologies,
        ),
    )

    assert rows == []
    assert any(
        pathology.detail.get("reason_code")
        == "source_complete_chapter_insert_base_merge_full_tree_delta_invalid"
        for pathology in pathologies
    )


def _source_complete_chapter_occupied_fixture() -> tuple[
    ResolvedOp,
    AppliedGroupMemberEvidence,
    IRNode,
]:
    chapter_path = (("chapter", "7"),)
    before_chapter = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="7",
        children=(_section("1", _content("old")),),
    )
    payload = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="7",
        children=(
            _section("1", _content("new")),
            _section("2", _content("added")),
        ),
    )
    source = OperationSource(
        statute_id="2099/415",
        effective="2099-01-01",
        raw_text="lisätään uusi 7 luku",
    )
    op = AmendmentOp(
        op_id="insert-chapter-7-occupied",
        op_type=OpType.INSERT,
        **fi_chapter_target("7"),
        source_statute=source.statute_id,
    )
    op.lo = LegalOperation(
        op_id=op.op_id,
        sequence=8,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=chapter_path),
        payload=payload,
        source=source,
        parse_witness=ParseWitness(rule_id="fi.test.complete_chapter_occupied"),
        witness_rule_id="fi.test.complete_chapter_occupied",
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=payload,
        cross_ir=None,
        target_unit_kind="chapter",
        target_norm="7",
        target_chapter=None,
        target_address=LegalAddress(path=chapter_path),
        op_source=source,
        payload_completeness=PayloadCompletenessWitness(
            kind="complete",
            reasons=("no_sparse_or_fragmentary_signals",),
            tail_policy="replace_if_target_scope_requires",
        ),
    )
    before_body = _body(before_chapter)
    after_body = _body(payload)
    receipt = WriteReceipt(
        op_id=op.op_id,
        helper="fi.test.complete_chapter_occupied",
        action="insert",
        bound_target_path=chapter_path,
        landed_primary_path=chapter_path,
        replaced_paths=(chapter_path,),
        pre_hashes={
            receipt_address_string(chapter_path): structural_subtree_hash(
                before_chapter
            )
        },
        post_hashes={
            receipt_address_string(chapter_path): structural_subtree_hash(payload)
        },
        divergence_kind=DivergenceKind.EXACT_MATCH,
    )
    evidence = AppliedGroupMemberEvidence(
        rop=rop,
        disposition="APPLIED",
        boundary_account=_CLEAR_BOUNDARY,
        write_receipt=receipt,
        write_audit=ObservedWriteAudit(
            op_id=op.op_id,
            observed_changed_paths=(chapter_path,),
            receipt_declared_paths=(chapter_path,),
            undeclared_paths=(),
            unobserved_declared_paths=(),
            audit_status="clean",
        ),
        path_states=(AppliedPathState(chapter_path, before_chapter, payload),),
        apply_sequence=8,
        full_tree_before=before_body,
        full_tree_after=after_body,
    )
    return rop, evidence, after_body


def test_complete_chapter_insert_occupied_projects_authored_insert() -> None:
    rop, evidence, after_body = _source_complete_chapter_occupied_fixture()
    rows: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []

    emit_apply_group_snapshot_if_allowed(
        ApplyGroupSnapshotRequest(
            state=ReplayState(ir=after_body),
            group=ApplyGroupState(
                prev_group_key=rop.resolved_group_key_view,
                group_rops=[rop],
                group_path_hint=(("chapter", "7"),),
                member_evidence=[evidence],
            ),
            amendment_id="2099/415",
            source_title="Complete chapter occupied",
            amendment_issue_date=None,
            amendment_effective_date=dt.date(2099, 1, 1),
            migration_ledger=None,
        ),
        ApplyGroupSnapshotSinks(
            lo_ops_out=rows,
            source_pathologies_out=pathologies,
        ),
    )

    assert len(rows) == 1
    assert rows[0].action is StructuralAction.INSERT
    assert rows[0].target.path == (("chapter", "7"),)
    assert rows[0].witness_rule_id == (
        FI_SOURCE_COMPLETE_CHAPTER_INSERT_OCCUPIED_REPLACEMENT_RULE_ID
    )
    assert rows[0].snapshot_ownership == "unresolved"
    assert rows[0].payload is not None
    assert "lawvm_tail_policy" not in rows[0].payload.attrs
    assert pathologies == []


def test_complete_chapter_insert_occupied_rejects_extra_full_tree_delta() -> None:
    rop, evidence, after_body = _source_complete_chapter_occupied_fixture()
    assert evidence.full_tree_after is not None
    chapter = evidence.full_tree_after.children[0]
    hostile_chapter = dc_replace(
        chapter,
        children=(_section("1", _content("silently changed")), *chapter.children[1:]),
    )
    hostile_after = _body(hostile_chapter)
    assert evidence.write_receipt is not None
    hostile_evidence = dc_replace(
        evidence,
        write_receipt=dc_replace(
            evidence.write_receipt,
            post_hashes={
                receipt_address_string((('chapter', '7'),)): structural_subtree_hash(
                    hostile_chapter
                )
            },
        ),
        path_states=(
            AppliedPathState(
                (('chapter', '7'),),
                evidence.path_states[0].before_node,
                hostile_chapter,
            ),
        ),
        full_tree_after=hostile_after,
    )
    rows: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []

    emit_apply_group_snapshot_if_allowed(
        ApplyGroupSnapshotRequest(
            state=ReplayState(ir=hostile_after),
            group=ApplyGroupState(
                prev_group_key=rop.resolved_group_key_view,
                group_rops=[rop],
                group_path_hint=(("chapter", "7"),),
                member_evidence=[hostile_evidence],
            ),
            amendment_id="2099/415",
            source_title="Complete chapter occupied",
            amendment_issue_date=None,
            amendment_effective_date=dt.date(2099, 1, 1),
            migration_ledger=None,
        ),
        ApplyGroupSnapshotSinks(
            lo_ops_out=rows,
            source_pathologies_out=pathologies,
        ),
    )

    assert rows == []
    assert any(
        pathology.detail.get("reason_code")
        == "source_complete_chapter_insert_occupied_target_transition_invalid"
        for pathology in pathologies
    )


def _unscoped_chapter_repeal_parent_landing_fixture() -> tuple[
    ResolvedOp,
    AppliedGroupMemberEvidence,
    IRNode,
]:
    """Build an unscoped whole-chapter REPEAL whose diff lands on its part."""

    parent_path = (("part", "3"),)
    chapter_path = (("chapter", "7"),)
    retained_chapter = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="6",
        children=(_section("1", _content("retained")),),
    )
    repealed_chapter = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="7",
        children=(_section("1", _content("repealed")),),
    )
    before_part = IRNode(
        kind=IRNodeKind.PART,
        label="3",
        children=(retained_chapter, repealed_chapter),
    )
    after_part = IRNode(
        kind=IRNodeKind.PART,
        label="3",
        children=(retained_chapter,),
    )
    before_body = _body(before_part)
    after_body = _body(after_part)
    source = OperationSource(
        statute_id="2099/413",
        effective="2099-01-01",
        raw_text="kumotaan 7 luku",
    )
    op = AmendmentOp(
        op_id="repeal-chapter-7-through-part",
        op_type=OpType.REPEAL,
        **fi_chapter_target("7"),
        source_statute=source.statute_id,
    )
    op.lo = LegalOperation(
        op_id=op.op_id,
        sequence=6,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=chapter_path),
        source=source,
        parse_witness=ParseWitness(rule_id="fi.test.unscoped_chapter_repeal"),
        witness_rule_id="fi.test.unscoped_chapter_repeal",
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="chapter",
        target_norm="7",
        target_chapter=None,
        target_address=LegalAddress(path=chapter_path),
        op_source=source,
    )
    receipt = WriteReceipt(
        op_id=op.op_id,
        helper="fi.test.unscoped_chapter_repeal_parent",
        action="repeal",
        bound_target_path=chapter_path,
        landed_primary_path=parent_path,
        replaced_paths=(parent_path,),
        pre_hashes={
            receipt_address_string(parent_path): structural_subtree_hash(before_part)
        },
        post_hashes={
            receipt_address_string(parent_path): structural_subtree_hash(after_part)
        },
        divergence_kind=DivergenceKind.UNEXPLAINED_DIVERGENCE,
    )
    evidence = AppliedGroupMemberEvidence(
        rop=rop,
        disposition="APPLIED",
        boundary_account=_CLEAR_BOUNDARY,
        write_receipt=receipt,
        write_audit=ObservedWriteAudit(
            op_id=op.op_id,
            observed_changed_paths=(parent_path,),
            receipt_declared_paths=(parent_path,),
            undeclared_paths=(),
            unobserved_declared_paths=(),
            audit_status="clean",
        ),
        path_states=(AppliedPathState(parent_path, before_part, after_part),),
        apply_sequence=6,
        full_tree_before=before_body,
        full_tree_after=after_body,
    )
    return rop, evidence, after_body


def test_unscoped_chapter_repeal_parent_landing_projects_qualified_repeal() -> None:
    rop, evidence, after_body = _unscoped_chapter_repeal_parent_landing_fixture()
    rows: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []

    emit_apply_group_snapshot_if_allowed(
        ApplyGroupSnapshotRequest(
            state=ReplayState(ir=after_body),
            group=ApplyGroupState(
                prev_group_key=rop.resolved_group_key_view,
                group_rops=[rop],
                group_path_hint=(("part", "3"),),
                member_evidence=[evidence],
            ),
            amendment_id="2099/413",
            source_title="Unscoped chapter repeal",
            amendment_issue_date=None,
            amendment_effective_date=dt.date(2099, 1, 1),
            migration_ledger=None,
        ),
        ApplyGroupSnapshotSinks(
            lo_ops_out=rows,
            source_pathologies_out=pathologies,
        ),
    )

    assert len(rows) == 1
    assert rows[0].action is StructuralAction.REPEAL
    assert rows[0].target.path == (("part", "3"), ("chapter", "7"))
    assert rows[0].witness_rule_id == (
        FI_UNSCOPED_CHAPTER_REPEAL_PARENT_LANDING_RULE_ID
    )
    assert pathologies == []


def test_unscoped_chapter_repeal_parent_landing_rejects_sibling_touch() -> None:
    rop, evidence, _ = _unscoped_chapter_repeal_parent_landing_fixture()
    assert evidence.write_receipt is not None
    before_part = evidence.path_states[0].before_node
    after_part = evidence.path_states[0].after_node
    assert before_part is not None and after_part is not None
    changed_retained = dc_replace(
        before_part.children[0],
        children=(_section("1", _content("silently changed")),),
    )
    hostile_after_part = dc_replace(
        after_part,
        children=(changed_retained,),
    )
    hostile_after = _body(hostile_after_part)
    parent_path = (("part", "3"),)
    hostile_receipt = dc_replace(
        evidence.write_receipt,
        post_hashes={
            receipt_address_string(parent_path): structural_subtree_hash(
                hostile_after_part
            )
        },
    )
    hostile_evidence = dc_replace(
        evidence,
        write_receipt=hostile_receipt,
        path_states=(AppliedPathState(parent_path, before_part, hostile_after_part),),
        full_tree_after=hostile_after,
    )
    rows: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []

    emit_apply_group_snapshot_if_allowed(
        ApplyGroupSnapshotRequest(
            state=ReplayState(ir=hostile_after),
            group=ApplyGroupState(
                prev_group_key=rop.resolved_group_key_view,
                group_rops=[rop],
                group_path_hint=parent_path,
                member_evidence=[hostile_evidence],
            ),
            amendment_id="2099/413",
            source_title="Unscoped chapter repeal",
            amendment_issue_date=None,
            amendment_effective_date=dt.date(2099, 1, 1),
            migration_ledger=None,
        ),
        ApplyGroupSnapshotSinks(
            lo_ops_out=rows,
            source_pathologies_out=pathologies,
        ),
    )

    assert rows == []
    assert any(
        pathology.detail.get("reason_code")
        == "unscoped_chapter_repeal_full_tree_delta_invalid"
        for pathology in pathologies
    )


def _part_rebound_section_repeal_fixture() -> tuple[
    ResolvedOp,
    AppliedGroupMemberEvidence,
    tuple[tuple[str, str], ...],
    IRNode,
    IRNode,
]:
    """Build a whole-section repeal whose diff is the part/chapter host."""

    target_path = (("chapter", "20"), ("section", "9"))
    qualified_path = (("part", "6"), *target_path)
    before_section = _section("9", _content("live section"))
    placeholder = IRNode(
        kind=IRNodeKind.SECTION,
        label="9",
        attrs={"lawvm_repeal_placeholder": "1"},
    )
    before_tree = _body(
        IRNode(
            kind=IRNodeKind.PART,
            label="6",
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="20",
                    children=(before_section,),
                ),
            ),
        )
    )
    after_tree = _body(
        IRNode(
            kind=IRNodeKind.PART,
            label="6",
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="20",
                    children=(placeholder,),
                ),
            ),
        )
    )
    source = OperationSource(
        statute_id="2099/section-repeal",
        effective="2099-01-01",
        raw_text="kumotaan 20 luvun 9 §",
    )
    op = AmendmentOp(
        op_id="part-rebound-section-repeal",
        op_type=OpType.REPEAL,
        target_unit_kind="section",
        target_section="9",
        target_chapter="20",
        scope_provenance_tags=("chapter_scope_from_explicit_chunk",),
        source_statute=source.statute_id,
    )
    op.lo = LegalOperation(
        op_id=op.op_id,
        sequence=1,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=target_path),
        source=source,
        parse_witness=ParseWitness(rule_id="fi.test.section_repeal"),
        witness_rule_id="fi.test.section_repeal",
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="9",
        target_chapter="20",
        target_address=LegalAddress(path=target_path),
        op_source=source,
    )
    rule = "fi.timeline.part_container_scope_rebind.v1"
    receipt = WriteReceipt(
        op_id=op.op_id,
        helper="fi.apply.resolved_op_write",
        action="repeal",
        bound_target_path=qualified_path,
        landed_primary_path=qualified_path,
        placeholder_created_paths=(qualified_path,),
        recovery_rule_ids=(rule,),
        pre_hashes={
            receipt_address_string(qualified_path): structural_subtree_hash(
                before_section
            )
        },
        post_hashes={
            receipt_address_string(qualified_path): structural_subtree_hash(
                placeholder
            )
        },
        divergence_kind=DivergenceKind.EXACT_MATCH,
    )
    evidence = AppliedGroupMemberEvidence(
        rop=rop,
        disposition="APPLIED",
        boundary_account=_CLEAR_BOUNDARY,
        write_receipt=receipt,
        write_audit=ObservedWriteAudit(
            op_id=op.op_id,
            observed_changed_paths=(qualified_path,),
            receipt_declared_paths=(qualified_path,),
            undeclared_paths=(),
            unobserved_declared_paths=(),
            audit_status="clean",
        ),
        path_states=(
            AppliedPathState(qualified_path, before_section, placeholder),
        ),
        exact_target_state=AppliedPathState(
            qualified_path,
            before_section,
            placeholder,
        ),
        # Deliberately differ from the canonical operation sequence so the
        # projection test catches accidental use of local apply-group order.
        apply_sequence=7,
        full_tree_before=before_tree,
        full_tree_after=after_tree,
    )
    return rop, evidence, qualified_path, before_tree, after_tree


def test_part_rebound_section_repeal_projects_typed_placeholder() -> None:
    rop, evidence, qualified_path, _before_tree, after_tree = (
        _part_rebound_section_repeal_fixture()
    )
    observed_host = (("part", "6"), ("chapter", "20"))
    target_address = rop.resolved_target_address
    assert target_address is not None
    assert _part_container_scope_repeal_target(
        rop,
        target_path=tuple(target_address.path),
        observed_paths=(observed_host,),
    ) == qualified_path
    assert _part_container_scope_repeal_host(
        rop,
        target_path=tuple(target_address.path),
        observed_paths=(observed_host,),
    ) == observed_host

    rows: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []
    emitted = emit_landed_recovery_timeline_ops(
        [rop],
        (evidence,),
        rows,
        "2099/section-repeal",
        "Section repeal",
        None,
        dt.date(2099, 1, 1),
        pathologies,
    )

    assert emitted == frozenset({rop.op_id})
    assert pathologies == []
    assert len(rows) == 1
    assert rows[0].action is StructuralAction.REPEAL
    assert rows[0].target.path == qualified_path
    assert rop.op.lo is not None
    assert rows[0].sequence == rop.op.lo.sequence
    assert rows[0].payload is None
    assert rows[0].witness_rule_id == (
        FI_PART_REBOUND_SECTION_REPEAL_PROJECTION_RULE_ID
    )
    assert after_tree is not None


def test_part_rebound_section_repeal_exact_lane_preserves_source_sequence() -> None:
    rop, evidence, qualified_path, _before_tree, _after_tree = (
        _part_rebound_section_repeal_fixture()
    )
    rows: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []

    emitted = emit_landed_exact_timeline_ops(
        [rop],
        (evidence,),
        rows,
        "2099/section-repeal",
        "Section repeal",
        None,
        dt.date(2099, 1, 1),
        pathologies,
    )

    assert emitted == frozenset({rop.op_id})
    assert pathologies == []
    assert len(rows) == 1
    assert rows[0].target.path == qualified_path
    assert rop.op.lo is not None
    assert rows[0].sequence == rop.op.lo.sequence


def test_part_rebound_section_repeal_rejects_host_sibling_change() -> None:
    rop, evidence, qualified_path, before_tree, after_tree = (
        _part_rebound_section_repeal_fixture()
    )
    assert evidence.write_receipt is not None
    assert before_tree.kind is after_tree.kind
    hostile_chapter = dc_replace(
        after_tree.children[0].children[0],
        children=(
            after_tree.children[0].children[0].children[0],
            _section("10", _content("unowned sibling")),
        ),
    )
    hostile_placeholder = hostile_chapter.children[0]
    hostile_part = dc_replace(
        after_tree.children[0],
        children=(hostile_chapter,),
    )
    hostile_after = _body(hostile_part)
    hostile_receipt = dc_replace(
        evidence.write_receipt,
        post_hashes={
            receipt_address_string(qualified_path): structural_subtree_hash(
                hostile_placeholder
            )
        },
    )
    hostile_evidence = dc_replace(
        evidence,
        write_receipt=hostile_receipt,
        path_states=(
            AppliedPathState(
                qualified_path,
                evidence.path_states[0].before_node,
                hostile_placeholder,
            ),
        ),
        exact_target_state=AppliedPathState(
            qualified_path,
            evidence.path_states[0].before_node,
            hostile_placeholder,
        ),
        full_tree_after=hostile_after,
    )
    pathologies: list[SourcePathology] = []
    rows: list[LegalOperation] = []
    emitted = emit_landed_recovery_timeline_ops(
        [rop],
        (hostile_evidence,),
        rows,
        "2099/section-repeal",
        "Section repeal",
        None,
        dt.date(2099, 1, 1),
        pathologies,
    )

    assert emitted == frozenset({rop.op_id})
    assert rows == []
    assert any(
        item.detail.get("reason_code")
        == "part_rebound_section_repeal_full_tree_delta_invalid"
        for item in pathologies
    )


def test_part_rebound_heading_projection_consumes_typed_heading_write() -> None:
    target = (("chapter", "18"), ("section", "15"))
    qualified = (("part", "5"), *target, ("heading", ""))
    before_heading = IRNode(
        kind=IRNodeKind.HEADING,
        text="old section heading",
    )
    after_heading = IRNode(
        kind=IRNodeKind.HEADING,
        text="new section heading",
    )
    before_section = _section("15", before_heading, _subsection("1"))
    after_section = _section("15", after_heading, _subsection("1"))
    before_tree = _body(
        IRNode(
            kind=IRNodeKind.PART,
            label="5",
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="18",
                    children=(before_section,),
                ),
            ),
        )
    )
    after_tree = _body(
        IRNode(
            kind=IRNodeKind.PART,
            label="5",
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="18",
                    children=(after_section,),
                ),
            ),
        )
    )
    source = OperationSource(
        statute_id="2099/heading-rebind",
        effective="2099-01-01",
        raw_text="18 luvun 15 §:n väliotsikko muutetaan",
    )
    op = AmendmentOp(
        op_id="part-rebound-heading",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="15",
        target_chapter="18",
        target_special="otsikko",
        scope_provenance_tags=("chapter_scope_from_explicit_chunk",),
        source_statute=source.statute_id,
    )
    op.lo = LegalOperation(
        op_id=op.op_id,
        sequence=3,
        action=StructuralAction.HEADING_REPLACE,
        target=LegalAddress(path=target, special=FacetKind.HEADING),
        payload=None,
        source=source,
        parse_witness=ParseWitness(rule_id="fi.test.heading_rebind"),
        witness_rule_id="fi.test.heading_rebind",
    )
    source_payload = _section("15", after_heading, _subsection("1"))
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=source_payload,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="15",
        target_chapter="18",
        target_address=LegalAddress(path=target, special=FacetKind.HEADING),
        op_source=source,
    )
    receipt = WriteReceipt(
        op_id=op.op_id,
        helper="fi.apply.resolved_op_write",
        action="replace",
        bound_target_path=target,
        landed_primary_path=qualified,
        replaced_paths=(qualified,),
        recovery_rule_ids=(FI_TIMELINE_PART_CONTAINER_REBIND_RULE_ID,),
        pre_hashes={
            receipt_address_string(qualified): structural_subtree_hash(
                before_heading
            )
        },
        post_hashes={
            receipt_address_string(qualified): structural_subtree_hash(
                after_heading
            )
        },
        divergence_kind=DivergenceKind.EXPLAINED_BY_RULE,
    )
    evidence = AppliedGroupMemberEvidence(
        rop=rop,
        disposition="APPLIED",
        boundary_account=_CLEAR_BOUNDARY,
        write_receipt=receipt,
        write_audit=ObservedWriteAudit(
            op_id=op.op_id,
            observed_changed_paths=(qualified,),
            receipt_declared_paths=(qualified,),
            undeclared_paths=(),
            unobserved_declared_paths=(),
            audit_status="clean",
        ),
        path_states=(AppliedPathState(qualified, before_heading, after_heading),),
        exact_target_state=AppliedPathState(
            qualified,
            before_heading,
            after_heading,
        ),
        apply_sequence=4,
        full_tree_before=before_tree,
        full_tree_after=after_tree,
    )

    rows: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []
    owned = emit_landed_recovery_timeline_ops(
        [rop],
        (evidence,),
        rows,
        source.statute_id,
        "Heading rebind",
        None,
        dt.date(2099, 1, 1),
        pathologies,
    )

    assert owned == frozenset({op.op_id})
    assert pathologies == []
    assert len(rows) == 1
    assert rows[0].action is StructuralAction.REPLACE
    assert rows[0].target.path == qualified
    assert rows[0].payload == after_heading
    assert rows[0].witness_rule_id == FI_PART_REBOUND_HEADING_PROJECTION_RULE_ID

    missing_tree_rows: list[LegalOperation] = []
    missing_tree_pathologies: list[SourcePathology] = []
    missing_tree_owned = emit_landed_recovery_timeline_ops(
        [rop],
        (dc_replace(evidence, full_tree_before=None),),
        missing_tree_rows,
        source.statute_id,
        "Heading rebind",
        None,
        dt.date(2099, 1, 1),
        missing_tree_pathologies,
    )
    assert missing_tree_owned == frozenset({op.op_id})
    assert missing_tree_rows == []
    assert len(missing_tree_pathologies) == 1
    assert (
        missing_tree_pathologies[0].detail.get("reason_code")
        == "landed_recovery_rule_not_projectable"
    )

    hostile_heading = IRNode(
        kind=IRNodeKind.HEADING,
        text="unproved heading",
    )
    hostile_after_section = _section("15", hostile_heading, _subsection("1"))
    hostile_after_tree = _body(
        IRNode(
            kind=IRNodeKind.PART,
            label="5",
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="18",
                    children=(hostile_after_section,),
                ),
            ),
        )
    )
    hostile_receipt = dc_replace(
        receipt,
        post_hashes={
            receipt_address_string(qualified): structural_subtree_hash(
                hostile_heading
            )
        },
    )
    hostile_evidence = dc_replace(
        evidence,
        write_receipt=hostile_receipt,
        path_states=(AppliedPathState(qualified, before_heading, hostile_heading),),
        exact_target_state=AppliedPathState(
            qualified,
            before_heading,
            hostile_heading,
        ),
        full_tree_after=hostile_after_tree,
    )
    hostile_rows: list[LegalOperation] = []
    hostile_pathologies: list[SourcePathology] = []
    emit_landed_recovery_timeline_ops(
        [rop],
        (hostile_evidence,),
        hostile_rows,
        source.statute_id,
        "Heading rebind",
        None,
        dt.date(2099, 1, 1),
        hostile_pathologies,
    )
    assert hostile_rows == []
    assert hostile_pathologies


def test_part_rebound_fragmentary_section_projection_preserves_typed_tail() -> None:
    target = (("chapter", "5"), ("section", "76"))
    qualified = (("part", "2"), *target)
    before = _section(
        "76",
        IRNode(kind=IRNodeKind.NUM, text="76 §"),
        IRNode(kind=IRNodeKind.HEADING, text="old heading"),
        _subsection("1", _content("old leading body")),
        _subsection("2", _content("preserved tail")),
    )
    source_payload = _section(
        "76",
        IRNode(kind=IRNodeKind.NUM, text="76 §"),
        IRNode(kind=IRNodeKind.HEADING, text="new heading"),
        _subsection(
            "1",
            dc_replace(
                _content("new leading body"),
                attrs={"lawvm_source_positional_label": "1"},
            ),
        ),
    )
    landed = IRNode(
        kind=IRNodeKind.SECTION,
        label="76",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="76 §"),
            IRNode(kind=IRNodeKind.HEADING, text="new heading"),
            _subsection(
                "1",
                dc_replace(
                    _content("new leading body"),
                    attrs={"lawvm_source_positional_label": "1"},
                ),
            ),
            _subsection("2", _content("preserved tail")),
        ),
    )
    before_tree = _body(
        IRNode(
            kind=IRNodeKind.PART,
            label="2",
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="5",
                    children=(before,),
                ),
            ),
        )
    )
    after_tree = _body(
        IRNode(
            kind=IRNodeKind.PART,
            label="2",
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="5",
                    children=(landed,),
                ),
            ),
        )
    )
    source = OperationSource(
        statute_id="2099/fragmentary-rebind",
        effective="2099-02-01",
        raw_text="76 § muutetaan osittain",
    )
    op = AmendmentOp(
        op_id="part-rebound-fragmentary",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="76",
        target_chapter="5",
        scope_provenance_tags=("chapter_scope_from_explicit_chunk",),
        source_statute=source.statute_id,
    )
    op.lo = LegalOperation(
        op_id=op.op_id,
        sequence=4,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=target),
        payload=None,
        source=source,
        parse_witness=ParseWitness(rule_id="fi.test.fragmentary_rebind"),
        witness_rule_id="fi.test.fragmentary_rebind",
    )
    completeness = PayloadCompletenessWitness(
        kind="fragmentary",
        reasons=("same_group_descendant_scoped_single_subsection_shell",),
        tail_policy="preserve_unstated_tail",
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=source_payload,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="76",
        target_chapter="5",
        target_address=LegalAddress(path=target),
        op_source=source,
        payload_completeness=completeness,
    )
    receipt = WriteReceipt(
        op_id=op.op_id,
        helper="fi.apply.resolved_op_write",
        action="replace",
        bound_target_path=target,
        landed_primary_path=qualified,
        replaced_paths=(qualified,),
        recovery_rule_ids=(FI_TIMELINE_PART_CONTAINER_REBIND_RULE_ID,),
        pre_hashes={receipt_address_string(qualified): structural_subtree_hash(before)},
        post_hashes={receipt_address_string(qualified): structural_subtree_hash(landed)},
        divergence_kind=DivergenceKind.EXPLAINED_BY_RULE,
    )
    evidence = AppliedGroupMemberEvidence(
        rop=rop,
        disposition="APPLIED",
        boundary_account=_CLEAR_BOUNDARY,
        write_receipt=receipt,
        write_audit=ObservedWriteAudit(
            op_id=op.op_id,
            observed_changed_paths=(qualified,),
            receipt_declared_paths=(qualified,),
            undeclared_paths=(),
            unobserved_declared_paths=(),
            audit_status="clean",
        ),
        path_states=(AppliedPathState(qualified, before, landed),),
        exact_target_state=AppliedPathState(qualified, before, landed),
        apply_sequence=5,
        full_tree_before=before_tree,
        full_tree_after=after_tree,
    )

    rows: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []
    owned = emit_landed_recovery_timeline_ops(
        [rop],
        (evidence,),
        rows,
        source.statute_id,
        "Fragmentary rebind",
        None,
        dt.date(2099, 2, 1),
        pathologies,
    )
    assert owned == frozenset({op.op_id})
    assert pathologies == []
    assert len(rows) == 1
    assert rows[0].target.path == qualified
    assert rows[0].payload == landed
    assert rows[0].witness_rule_id == FI_FRAGMENTARY_SECTION_SHELL_PROJECTION_RULE_ID

    hostile_landed = dc_replace(
        landed,
        children=(*landed.children[:-1], _subsection("2", _content("drifted tail"))),
    )
    hostile_after_tree = _body(
        IRNode(
            kind=IRNodeKind.PART,
            label="2",
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="5",
                    children=(hostile_landed,),
                ),
            ),
        )
    )
    hostile_evidence = dc_replace(
        evidence,
        write_receipt=dc_replace(
            receipt,
            post_hashes={
                receipt_address_string(qualified): structural_subtree_hash(
                    hostile_landed
                )
            },
        ),
        path_states=(AppliedPathState(qualified, before, hostile_landed),),
        exact_target_state=AppliedPathState(qualified, before, hostile_landed),
        full_tree_after=hostile_after_tree,
    )
    hostile_rows: list[LegalOperation] = []
    hostile_pathologies: list[SourcePathology] = []
    emit_landed_recovery_timeline_ops(
        [rop],
        (hostile_evidence,),
        hostile_rows,
        source.statute_id,
        "Fragmentary rebind",
        None,
        dt.date(2099, 2, 1),
        hostile_pathologies,
    )
    assert hostile_rows == []
    assert hostile_pathologies


def test_real_1994_674_part_rebound_section_repeals_reach_timeline() -> None:
    operations: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []
    pinned_replay(
        "1994/674",
        mode="official_consolidation",
        quiet=True,
        lo_ops_out=operations,
        source_pathologies_out=pathologies,
    )

    expected_targets = {
        (
            ("part", "1"),
            ("chapter", "1"),
            ("section", label),
        )
        for label in ("8", "8a", "8b", "8c")
    } | {
        (("part", "6"), ("chapter", "20"), ("section", "9")),
    }
    emitted_targets = {
        operation.target.path
        for operation in operations
        if operation.source is not None
        and operation.source.statute_id == "2009/1688"
        and operation.action is StructuralAction.REPEAL
    }
    assert expected_targets <= emitted_targets
    assert not any(
        pathology.code == "FI_TIMELINE_EXPORT_AUTHORITY_UNRESOLVED"
        and pathology.source_statute == "2009/1688"
        and pathology.detail.get("op_id") in {
            "op_0",
            "op_1",
            "op_2",
            "op_3",
            "op_4",
            "op_5",
        }
        for pathology in pathologies
    )
    rebound_rows = {
        operation.target.path: operation
        for operation in operations
        if operation.source is not None
        and operation.source.statute_id == "1997/98"
        and operation.witness_rule_id
        in {
            FI_PART_REBOUND_HEADING_PROJECTION_RULE_ID,
            FI_FRAGMENTARY_SECTION_SHELL_PROJECTION_RULE_ID,
        }
    }
    assert rebound_rows[
        (
            ("part", "5"),
            ("chapter", "18"),
            ("section", "15"),
            ("heading", ""),
        )
    ].witness_rule_id == FI_PART_REBOUND_HEADING_PROJECTION_RULE_ID
    assert rebound_rows[
        (("part", "5"), ("chapter", "18"), ("section", "15"))
    ].witness_rule_id == FI_FRAGMENTARY_SECTION_SHELL_PROJECTION_RULE_ID
    assert not any(
        pathology.code == "FI_TIMELINE_EXPORT_AUTHORITY_UNRESOLVED"
        and pathology.source_statute == "1997/98"
        and pathology.detail.get("op_id") in {"op_0", "op_2"}
        for pathology in pathologies
    )
    exact_subsection_repeals = [
        row
        for row in operations
        if row.source is not None
        and row.source.statute_id == "2009/1688"
        and row.target.path
        == (
            ("part", "2"),
            ("chapter", "6"),
            ("section", "1"),
            ("subsection", "2"),
        )
    ]
    assert len(exact_subsection_repeals) == 1
    assert exact_subsection_repeals[0].action is StructuralAction.REPEAL
    assert exact_subsection_repeals[0].payload is None


def test_real_1994_674_section_move_insert_rebind_is_accounted() -> None:
    operations: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []
    pinned_replay(
        "1994/674",
        mode="legal_pit",
        quiet=True,
        lo_ops_out=operations,
        source_pathologies_out=pathologies,
    )

    expected_targets = {
        (("part", "3"), ("chapter", "7"), ("section", label))
        for label in ("2", "3")
    }
    emitted_targets = {
        operation.target.path
        for operation in operations
        if operation.source is not None
        and operation.source.statute_id == "2013/264"
        and operation.op_id
        in {"landed_recovery_timeline_op_0", "landed_recovery_timeline_op_1"}
    }
    assert expected_targets <= emitted_targets
    assert not any(
        pathology.code == "FI_TIMELINE_EXPORT_AUTHORITY_UNRESOLVED"
        and pathology.source_statute == "2013/264"
        and pathology.detail.get("op_id") in {"op_0", "op_1"}
        for pathology in pathologies
    )


@dataclass(frozen=True, slots=True)
class _PostRepealItemShiftFixture:
    rop: ResolvedOp
    evidence: AppliedGroupMemberEvidence
    after_body: IRNode
    target_path: tuple[tuple[str, str], ...]


def _post_repeal_item_shift_fixture() -> _PostRepealItemShiftFixture:
    parent_path = (("section", "2"), ("subsection", "1"))
    target_path = (*parent_path, ("paragraph", "d"))
    e_path = (*parent_path, ("paragraph", "e"))
    f_path = (*parent_path, ("paragraph", "f"))
    before_d = _item("d", "repealed")
    before_e = _item("e", "moves to d")
    before_f = _item("f", "moves to e")
    after_d = _relabel_paragraph_ir(before_e, "d")
    after_e = _relabel_paragraph_ir(before_f, "e")
    before_body = _body(
        _section(
            "2",
            _subsection("1", before_d, before_e, before_f),
        )
    )
    after_body = _body(
        _section(
            "2",
            _subsection("1", after_d, after_e),
        )
    )
    parse_witness = ParseWitness(
        rule_id=POST_REPEAL_ITEM_SHIFT_RULE_ID,
        source_span=(0, 12),
    )
    effect = PostRepealItemShiftEffect(
        source_items=("e", "f"),
        target_items=("d", "e"),
        source_clause="d kohdan, jolloin kohdat e–f muuttuvat kohdiksi d–e",
        source_span=(0, 53),
        parse_witness=parse_witness,
        rule_id=POST_REPEAL_ITEM_SHIFT_RULE_ID,
    )
    source = OperationSource(
        statute_id="2099/2",
        effective="2099-02-01",
        raw_text=effect.source_clause,
    )
    op = AmendmentOp(
        op_id="repeal-d-and-shift",
        op_type=OpType.REPEAL,
        target_unit_kind="section",
        target_section="2",
        target_paragraph=1,
        target_item="d",
        source_statute=source.statute_id,
    )
    item_target = LegalAddress(
        path=(
            ("section", "2"),
            ("subsection", "1"),
            ("item", "d"),
        )
    )
    op.lo = LegalOperation(
        op_id=op.op_id,
        sequence=7,
        action=StructuralAction.REPEAL,
        target=item_target,
        source=source,
        parse_witness=parse_witness,
        witness_rule_id=POST_REPEAL_ITEM_SHIFT_RULE_ID,
    )
    op.post_repeal_item_shift_effect = effect
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="2",
        target_chapter=None,
        target_address=item_target,
        op_source=source,
    )
    states = (
        AppliedPathState(target_path, before_d, after_d),
        AppliedPathState(e_path, before_e, after_e),
        AppliedPathState(f_path, before_f, None),
    )
    receipt = WriteReceipt(
        op_id=op.op_id,
        helper="test_post_repeal_item_shift",
        action="repeal",
        bound_target_path=target_path,
        landed_primary_path=target_path,
        consumed_paths=(target_path,),
        renumbered_paths=((e_path, target_path), (f_path, e_path)),
        migration_rule_ids=(POST_REPEAL_ITEM_SHIFT_RULE_ID,),
        pre_hashes={
            receipt_address_string(state.path):
                structural_subtree_hash(state.before_node)
            for state in states
        },
        post_hashes={
            receipt_address_string(state.path):
                structural_subtree_hash(state.after_node)
            for state in states
        },
        divergence_kind=DivergenceKind.EXACT_MATCH,
    )
    paths = receipt.declared_footprint()
    audit = ObservedWriteAudit(
        op_id=op.op_id,
        observed_changed_paths=paths,
        receipt_declared_paths=paths,
        undeclared_paths=(),
        unobserved_declared_paths=(),
        matched_rule_ids=(POST_REPEAL_ITEM_SHIFT_RULE_ID,),
        audit_status="qualified",
    )
    events = tuple(
        MigrationEvent(
            event_id=f"test:{source_path[-1][1]}:{destination_path[-1][1]}",
            kind="renumber",
            from_address=LegalAddress(path=source_path),
            to_address=LegalAddress(path=destination_path),
            effective=source.effective,
            source_statute=source.statute_id,
            witness=effect,
        )
        for source_path, destination_path in receipt.renumbered_paths
    )
    evidence = AppliedGroupMemberEvidence(
        rop=rop,
        disposition="APPLIED",
        boundary_account=_CLEAR_BOUNDARY,
        write_receipt=receipt,
        write_audit=audit,
        path_states=states,
        exact_target_state=states[0],
        migration_events=events,
        apply_sequence=7,
        full_tree_before=before_body,
        full_tree_after=after_body,
    )
    return _PostRepealItemShiftFixture(
        rop=rop,
        evidence=evidence,
        after_body=after_body,
        target_path=target_path,
    )


def test_exact_item_shift_projection_requires_complete_composite_proof() -> None:
    fixture = _post_repeal_item_shift_fixture()

    def _emit(
        evidence: AppliedGroupMemberEvidence,
    ) -> tuple[list[LegalOperation], list[SourcePathology]]:
        rows: list[LegalOperation] = []
        pathologies: list[SourcePathology] = []
        emit_apply_group_snapshot_if_allowed(
            ApplyGroupSnapshotRequest(
                state=ReplayState(ir=fixture.after_body),
                group=ApplyGroupState(
                    prev_group_key=fixture.rop.resolved_group_key_view,
                    group_rops=[fixture.rop],
                    group_path_hint=(("section", "2"),),
                    member_evidence=[evidence],
                ),
                amendment_id="2099/2",
                source_title="Exact composite item shift",
                amendment_issue_date=None,
                amendment_effective_date=dt.date(2099, 2, 1),
                migration_ledger=None,
            ),
            ApplyGroupSnapshotSinks(
                lo_ops_out=rows,
                source_pathologies_out=pathologies,
            ),
        )
        return rows, pathologies

    rows, pathologies = _emit(fixture.evidence)

    assert pathologies == []
    assert [
        (
            row.action,
            row.target.path,
            row.destination.path if row.destination else None,
        )
        for row in rows
    ] == [
        (StructuralAction.REPEAL, fixture.target_path, None),
        (
            StructuralAction.RENUMBER,
            (("section", "2"), ("subsection", "1"), ("paragraph", "e")),
            fixture.target_path,
        ),
        (
            StructuralAction.RENUMBER,
            (("section", "2"), ("subsection", "1"), ("paragraph", "f")),
            (("section", "2"), ("subsection", "1"), ("paragraph", "e")),
        ),
    ]
    assert all(row.sequence == 7 for row in rows)
    assert all(row.execution_authorization is None for row in rows[1:])

    forged_event = dc_replace(
        fixture.evidence.migration_events[0],
        to_address=LegalAddress(
            path=(
                ("section", "2"),
                ("subsection", "1"),
                ("paragraph", "z"),
            )
        ),
    )
    forged_rows, forged_pathologies = _emit(
        dc_replace(
            fixture.evidence,
            migration_events=(
                forged_event,
                fixture.evidence.migration_events[1],
            ),
        )
    )

    assert forged_rows == []
    assert [item.detail["reason_code"] for item in forged_pathologies] == [
        "exact_item_shift_migration_event_account_mismatch"
    ]


def test_exact_target_capture_is_reconstructed_from_one_contained_facet() -> None:
    target = (("section", "8"), ("subsection", "2"), ("paragraph", "6"))
    content_path = (*target, ("content", ""))
    before_content = _content("old wording.")
    after_content = _content("new wording;")
    before = IRNode(
        kind=IRNodeKind.PARAGRAPH,
        label="6",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="6)"),
            before_content,
        ),
    )
    after = dc_replace(
        before,
        children=(before.children[0], after_content),
    )
    exact = AppliedPathState(target, before, after)
    contained = AppliedPathState(
        content_path,
        before_content,
        after_content,
    )

    assert _exact_target_matches_unique_covering_state(exact, (contained,))
    assert not _exact_target_matches_unique_covering_state(
        dc_replace(
            exact,
            after_node=dc_replace(
                after,
                children=(
                    IRNode(kind=IRNodeKind.NUM, text="7)"),
                    after_content,
                ),
            ),
        ),
        (contained,),
    )


def test_exact_target_capture_is_reconstructed_from_all_contained_facets() -> None:
    target = (("section", "9b"), ("subsection", "1"))
    intro_path = (*target, ("intro", ""))
    item_path = (*target, ("paragraph", "1"), ("content", ""))
    old_intro = IRNode(kind=IRNodeKind.INTRO, text="Old intro.")
    new_intro = IRNode(kind=IRNodeKind.INTRO, text="New intro.")
    old_item = _content("old item")
    new_item = _content("new item")
    item = IRNode(
        kind=IRNodeKind.PARAGRAPH,
        label="1",
        children=(IRNode(kind=IRNodeKind.NUM, text="1)"), old_item),
    )
    before = _subsection("1", old_intro, item)
    after = dc_replace(
        before,
        children=(
            new_intro,
            dc_replace(item, children=(item.children[0], new_item)),
        ),
    )
    exact = AppliedPathState(target, before, after)
    states = (
        AppliedPathState(intro_path, old_intro, new_intro),
        AppliedPathState(item_path, old_item, new_item),
    )

    assert _exact_target_matches_unique_covering_state(exact, states)
    assert not _exact_target_matches_unique_covering_state(
        dc_replace(
            exact,
            after_node=dc_replace(after, attrs={"unexplained": "change"}),
        ),
        states,
    )
    assert not _exact_target_matches_unique_covering_state(
        exact,
        (*states, states[0]),
    )


def _clean_exact_write_evidence(
    rop: ResolvedOp,
    target_path: tuple[tuple[str, str], ...],
) -> AppliedGroupMemberEvidence:
    if rop.op.lo is None:
        action = {
            "REPLACE": StructuralAction.REPLACE,
            "INSERT": StructuralAction.INSERT,
            "REPEAL": StructuralAction.REPEAL,
        }[rop.resolved_action_type]
        rop.op.lo = LegalOperation(
            op_id=rop.op_id or "",
            sequence=0,
            action=action,
            target=LegalAddress(path=target_path),
            source=rop.resolved_op_source,
            parse_witness=ParseWitness(rule_id="fi.test.exact_apply_seam"),
            witness_rule_id="fi.test.exact_apply_seam",
        )
    payload = rop.resolved_amend_sub_ir()
    created_paths: tuple[tuple[tuple[str, str], ...], ...] = ()
    replaced_paths: tuple[tuple[tuple[str, str], ...], ...] = ()
    consumed_paths: tuple[tuple[tuple[str, str], ...], ...] = ()
    if rop.resolved_action_type == "INSERT":
        before_node = None
        after_node = payload
        created_paths = (target_path,)
    elif rop.resolved_action_type == "REPLACE":
        before_node = (
            _subsection(target_path[-1][1], _content("prior value"))
            if target_path[-1][0] == "subsection"
            else _item(target_path[-1][1], "prior value")
        )
        after_node = payload
        replaced_paths = (target_path,)
    else:
        before_node = (
            _subsection(target_path[-1][1], _content("prior value"))
            if target_path[-1][0] == "subsection"
            else _item(target_path[-1][1], "prior value")
        )
        after_node = None
        consumed_paths = (target_path,)
    receipt = WriteReceipt(
        op_id=rop.op_id or "",
        helper="test_exact_apply_seam",
        action=rop.resolved_action_type.lower(),
        bound_target_path=target_path,
        landed_primary_path=target_path,
        created_paths=created_paths,
        replaced_paths=replaced_paths,
        consumed_paths=consumed_paths,
        pre_hashes={
            receipt_address_string(target_path):
                structural_subtree_hash(before_node)
        },
        post_hashes={
            receipt_address_string(target_path):
                structural_subtree_hash(after_node)
        },
        divergence_kind=DivergenceKind.EXACT_MATCH,
    )
    audit = ObservedWriteAudit(
        op_id=receipt.op_id,
        observed_changed_paths=(target_path,),
        receipt_declared_paths=(target_path,),
        undeclared_paths=(),
        unobserved_declared_paths=(),
        audit_status="clean",
    )
    return AppliedGroupMemberEvidence(
        rop=rop,
        disposition="APPLIED",
        boundary_account=_CLEAR_BOUNDARY,
        write_receipt=receipt,
        write_audit=audit,
        path_states=(
            AppliedPathState(
                path=target_path,
                before_node=before_node,
                after_node=after_node,
            ),
        ),
    )


def _part_rebound_subsection_fixture() -> tuple[
    ResolvedOp,
    AppliedGroupMemberEvidence,
    tuple[tuple[str, str], ...],
    IRNode,
]:
    """Build a source-carrier-only subsection REPLACE under one part."""

    target_path = (
        ("chapter", "5"),
        ("section", "8"),
        ("subsection", "3"),
    )
    landed_path = (("part", "2"), *target_path)
    before_subsection = _subsection("3", _content("old wording"))
    payload = _subsection("3", _content("authored wording"))
    before_section = _section("8", before_subsection)
    after_section = _section("8", payload)
    before_body = _body(
        IRNode(
            kind=IRNodeKind.PART,
            label="2",
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="5",
                    children=(before_section,),
                ),
            ),
        )
    )
    after_body = _body(
        IRNode(
            kind=IRNodeKind.PART,
            label="2",
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="5",
                    children=(after_section,),
                ),
            ),
        )
    )
    source = OperationSource(
        statute_id="2098/8",
        effective="2099-01-01",
        raw_text="muutetaan 5 luku 8 § 3 mom",
    )
    op = AmendmentOp(
        op_id="part-rebound-subsection",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="8",
        target_chapter="5",
        target_paragraph=3,
        source_statute=source.statute_id,
        scope_confidence=ScopeConfidence(
            tag="chapter_scope_from_explicit_chunk",
            source=ScopeResolutionSource.EXPLICIT_CHUNK,
            confidence=ScopeResolutionConfidence.EXPLICIT,
            resolved_chapter="5",
        ),
    )
    op.lo = LegalOperation(
        op_id=op.op_id,
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=target_path),
        payload=None,
        source=source,
        parse_witness=ParseWitness(rule_id="fi.test.part_rebound_subsection"),
        witness_rule_id="fi.test.part_rebound_subsection",
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=payload,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="8",
        target_chapter="5",
        target_address=LegalAddress(path=target_path),
        op_source=source,
    )
    rop = dc_replace(rop, amend_sub_ir=payload)
    receipt = WriteReceipt(
        op_id=op.op_id,
        helper="fi.test.part_rebound_subsection",
        action="replace",
        bound_target_path=target_path,
        landed_primary_path=landed_path,
        replaced_paths=(landed_path,),
        recovery_rule_ids=("fi.timeline.part_container_scope_rebind.v1",),
        pre_hashes={receipt_address_string(landed_path): structural_subtree_hash(before_subsection)},
        post_hashes={receipt_address_string(landed_path): structural_subtree_hash(payload)},
        divergence_kind=DivergenceKind.EXPLAINED_BY_RULE,
    )
    audit = ObservedWriteAudit(
        op_id=op.op_id,
        observed_changed_paths=(landed_path,),
        receipt_declared_paths=(landed_path,),
        undeclared_paths=(),
        unobserved_declared_paths=(),
        audit_status="clean",
    )
    evidence = AppliedGroupMemberEvidence(
        rop=rop,
        disposition="APPLIED",
        boundary_account=_CLEAR_BOUNDARY,
        write_receipt=receipt,
        write_audit=audit,
        path_states=(AppliedPathState(landed_path, before_subsection, payload),),
        full_tree_before=before_body,
        full_tree_after=after_body,
        apply_sequence=1,
    )
    return rop, evidence, landed_path, payload


def test_part_rebound_subsection_projection_uses_typed_source_carrier() -> None:
    rop, evidence, landed_path, payload = _part_rebound_subsection_fixture()
    assert evidence.write_receipt is not None
    assert evidence.write_audit is not None
    source = rop.resolved_op_source
    assert source is not None

    proof = _part_rebound_exact_subsection_projection_proof(
        rop,
        evidence,
        receipt=evidence.write_receipt,
        audit=evidence.write_audit,
        source=source,
        amendment_id="2098/8",
        path_hint=(("part", "2"), ("chapter", "5"), ("section", "8")),
    )

    assert proof is not None
    assert proof.target_path == landed_path
    assert proof.payload == payload


def test_part_rebound_subsection_projection_rejects_sibling_touch() -> None:
    rop, evidence, _landed_path, _payload = _part_rebound_subsection_fixture()
    assert evidence.write_receipt is not None
    assert evidence.write_audit is not None
    source = rop.resolved_op_source
    assert source is not None
    assert evidence.full_tree_after is not None
    part = evidence.full_tree_after.children[0]
    chapter = part.children[0]
    section = chapter.children[0]
    sibling = _section("9", _subsection("1", _content("unowned")))
    hostile_chapter = dc_replace(chapter, children=(section, sibling))
    hostile_part = dc_replace(part, children=(hostile_chapter,))
    hostile_evidence = dc_replace(
        evidence,
        full_tree_after=_body(hostile_part),
    )

    assert (
        _part_rebound_exact_subsection_projection_proof(
            rop,
            hostile_evidence,
            receipt=evidence.write_receipt,
            audit=evidence.write_audit,
            source=source,
            amendment_id="2098/8",
            path_hint=(("part", "2"), ("chapter", "5"), ("section", "8")),
        )
        is None
    )


def _landed_section_insert_fixture(
    label: str,
    *,
    op_id: str,
    resolved_label: str | None = None,
    is_temporary: bool = False,
) -> tuple[ResolvedOp, AppliedGroupMemberEvidence]:
    path = (("section", label),)
    payload = _section(label, _subsection("1", _content(f"section {label}")))
    source = OperationSource(
        statute_id="2099/1",
        effective="2099-01-01",
        expires="2100-01-01" if is_temporary else "",
        raw_text=f"lisätään uusi {label} §",
    )
    op = AmendmentOp(
        op_id=op_id,
        op_type=OpType.INSERT,
        target_unit_kind="section",
        target_section=resolved_label or label,
        source_statute="2099/1",
        is_temporary=is_temporary,
    )
    op.lo = LegalOperation(
        op_id=op_id,
        sequence=0,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=path),
        payload=payload,
        source=source,
        parse_witness=ParseWitness(rule_id="fi.test.landed_exact"),
        witness_rule_id="fi.test.landed_exact",
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=payload,
        cross_ir=None,
        target_unit_kind="section",
        target_norm=resolved_label or label,
        target_chapter=None,
        target_address=LegalAddress(
            path=(("section", resolved_label or label),)
        ),
        op_source=source,
    )
    receipt = WriteReceipt(
        op_id=op_id,
        helper="test_landed_exact",
        action="insert",
        bound_target_path=path,
        landed_primary_path=path,
        created_paths=(path,),
        pre_hashes={receipt_address_string(path): ""},
        post_hashes={
            receipt_address_string(path): structural_subtree_hash(payload)
        },
        divergence_kind=DivergenceKind.EXACT_MATCH,
    )
    audit = ObservedWriteAudit(
        op_id=op_id,
        observed_changed_paths=(path,),
        receipt_declared_paths=(path,),
        undeclared_paths=(),
        unobserved_declared_paths=(),
        audit_status="clean",
    )
    return rop, AppliedGroupMemberEvidence(
        rop=rop,
        disposition="APPLIED",
        boundary_account=_CLEAR_BOUNDARY,
        write_receipt=receipt,
        write_audit=audit,
        path_states=(AppliedPathState(path, None, payload),),
    )


def test_landed_exact_expired_section_insert_proof_is_revalidated() -> None:
    """Exporter accepts the exact proof and rejects a forged overlay hash."""

    rop, seed = _landed_section_insert_fixture(
        "27",
        op_id="insert-expired-section-slot",
    )
    target = (("section", "27"),)
    content_path = (
        *target,
        ("subsection", "1"),
        ("content", ""),
    )
    assert rop.op.lo is not None
    payload = rop.op.lo.payload
    assert payload is not None
    before = _section(
        "27",
        _subsection("1", _content("expired temporary section")),
    )
    before_content = before.children[0].children[0]
    after_content = payload.children[0].children[0]
    receipt = WriteReceipt(
        op_id=rop.op_id or "",
        helper="test_expired_section_slot",
        action="insert",
        bound_target_path=target,
        landed_primary_path=content_path,
        replaced_paths=(content_path,),
        pre_hashes={
            receipt_address_string(content_path):
                structural_subtree_hash(before_content)
        },
        post_hashes={
            receipt_address_string(content_path):
                structural_subtree_hash(after_content)
        },
        divergence_kind=DivergenceKind.PREFIX_OF_LANDED,
    )
    audit = ObservedWriteAudit(
        op_id=rop.op_id or "",
        observed_changed_paths=(content_path,),
        receipt_declared_paths=(content_path,),
        undeclared_paths=(),
        unobserved_declared_paths=(),
        audit_status="clean",
    )
    proof = FiExpiredTemporarySectionInsertProof(
        target_path=target,
        temporary_owner_op_id="temporary-owner",
        temporary_owner_source_statute="2098/1",
        temporary_owner_action=StructuralAction.REPLACE,
        temporary_owner_effective="2098-01-01",
        temporary_owner_expires="2098-12-31",
        temporary_owner_payload_hash=structural_subtree_hash(before),
        incoming_op_id=rop.op_id or "",
        incoming_source_statute="2099/1",
        incoming_effective="2099-01-01",
        incoming_payload_hash=structural_subtree_hash(payload),
        underlying_repeal_op_id="prior-repeal",
        underlying_repeal_source_statute="2097/1",
        underlying_repeal_effective="2097-01-01",
        temporal_target_statute="test-statute",
    )
    history_frame = (
        LegalOperation(
            op_id="prior-repeal",
            sequence=1,
            action=StructuralAction.REPEAL,
            target=LegalAddress(path=target),
            source=OperationSource(
                statute_id="2097/1",
                effective="2097-01-01",
            ),
        ),
        LegalOperation(
            op_id="temporary-owner",
            sequence=2,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=target),
            payload=before,
            source=OperationSource(
                statute_id="2098/1",
                effective="2098-01-01",
                expires="2098-12-31",
            ),
        ),
    )
    repeal_source = history_frame[0].source
    temporary_source = history_frame[1].source
    assert rop.op.lo is not None
    incoming_source = rop.op.lo.source
    assert repeal_source is not None
    assert temporary_source is not None
    assert incoming_source is not None
    temporal_events = (
        TemporalEvent(
            event_id="test:repeal:commence",
            kind="commence",
            scope=TemporalScope(target_statute="test-statute"),
            effective=repeal_source.effective,
            source=repeal_source,
            target_operation=TemporalOperationSelector(
                source_statute=repeal_source.statute_id,
                operation_id=history_frame[0].op_id,
            ),
        ),
        TemporalEvent(
            event_id="test:temporary:commence",
            kind="commence",
            scope=TemporalScope(target_statute="test-statute"),
            effective=temporary_source.effective,
            source=temporary_source,
            target_operation=TemporalOperationSelector(
                source_statute=temporary_source.statute_id,
                operation_id=history_frame[1].op_id,
            ),
        ),
        TemporalEvent(
            event_id="test:temporary:expire",
            kind="expire",
            scope=TemporalScope(
                target_statute="test-statute",
                exact_addresses=(history_frame[1].target,),
            ),
            expires=temporary_source.expires,
            source=temporary_source,
            target_operation=TemporalOperationSelector(
                source_statute=temporary_source.statute_id,
                operation_id=history_frame[1].op_id,
            ),
        ),
        TemporalEvent(
            event_id="test:incoming:commence",
            kind="commence",
            scope=TemporalScope(target_statute="test-statute"),
            effective=incoming_source.effective,
            source=incoming_source,
            target_operation=TemporalOperationSelector(
                source_statute=incoming_source.statute_id,
                operation_id=rop.op_id,
            ),
        ),
    )
    temporal_selection_account = build_temporal_event_selection_account(
        tuple(
            TemporalOperationSelectionInput(
                operation=operation,
                touched_addresses=(operation.target,),
            )
            for operation in (
                history_frame[0],
                history_frame[1],
                rop.op.lo,
            )
        ),
        temporal_events,
        target_statute="test-statute",
    )
    evidence = dc_replace(
        seed,
        write_receipt=receipt,
        write_audit=audit,
        path_states=(
            AppliedPathState(content_path, before_content, after_content),
        ),
        exact_target_state=AppliedPathState(target, before, payload),
        full_tree_before=_body(before),
        full_tree_after=_body(payload),
        expired_temporary_section_insert_proof=proof,
        expired_temporary_section_history_frame=history_frame,
        expired_temporary_section_base_frame=_body(
            _section("27", _content("base section"))
        ),
        expired_temporary_section_migration_frame=(),
        expired_temporary_section_temporal_events_frame=temporal_events,
        expired_temporary_section_temporal_selection_account=(
            temporal_selection_account
        ),
    )

    rows: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []
    emit_apply_group_snapshot_if_allowed(
        ApplyGroupSnapshotRequest(
            state=ReplayState(ir=_body(payload)),
            group=ApplyGroupState(
                prev_group_key=rop.resolved_group_key_view,
                group_rops=[rop],
                group_path_hint=target,
                member_evidence=[evidence],
            ),
            amendment_id="2099/1",
            source_title="Expired section overlay",
            amendment_issue_date=None,
            amendment_effective_date=dt.date(2099, 1, 1),
            migration_ledger=None,
        ),
        ApplyGroupSnapshotSinks(
            lo_ops_out=rows,
            source_pathologies_out=pathologies,
        ),
    )

    assert pathologies == []
    assert len(rows) == 1
    assert rows[0].action is StructuralAction.INSERT
    assert rows[0].target.path == target
    assert rows[0].payload == payload
    assert proof.rule_id in rows[0].provenance_tags

    hostile_rows: list[LegalOperation] = []
    hostile_pathologies: list[SourcePathology] = []
    hostile_proof = dc_replace(
        proof,
        temporary_owner_payload_hash=structural_subtree_hash(payload),
    )
    emit_apply_group_snapshot_if_allowed(
        ApplyGroupSnapshotRequest(
            state=ReplayState(ir=_body(payload)),
            group=ApplyGroupState(
                prev_group_key=rop.resolved_group_key_view,
                group_rops=[rop],
                group_path_hint=target,
                member_evidence=[
                    dc_replace(
                        evidence,
                        expired_temporary_section_insert_proof=hostile_proof,
                    )
                ],
            ),
            amendment_id="2099/1",
            source_title="Expired section overlay",
            amendment_issue_date=None,
            amendment_effective_date=dt.date(2099, 1, 1),
            migration_ledger=None,
        ),
        ApplyGroupSnapshotSinks(
            lo_ops_out=hostile_rows,
            source_pathologies_out=hostile_pathologies,
        ),
    )

    assert hostile_rows == []
    assert [item.detail["reason_code"] for item in hostile_pathologies] == [
        "landed_exact_expired_temporary_section_insert_proof_"
        "temporary_payload_mismatch"
    ]


@dataclass(frozen=True, slots=True)
class _BootstrapSectionFixture:
    rop: ResolvedOp
    evidence: AppliedGroupMemberEvidence
    parent_path: tuple[tuple[str, str], ...]
    target_path: tuple[tuple[str, str], ...]
    payload: IRNode


def _bootstrap_section_fixture(
    *,
    root_level: bool = False,
) -> _BootstrapSectionFixture:
    parent_path = () if root_level else (("chapter", "12"),)
    target_path = (*parent_path, ("section", "1"))
    payload = _section("1", _content("new exact section"))
    sibling = _section("2", _content("unchanged sibling"))
    before_parent = IRNode(
        kind=IRNodeKind.BODY if root_level else IRNodeKind.CHAPTER,
        label=None if root_level else "12",
        attrs={"owner": "source-frame"},
        children=(sibling,),
    )
    after_parent = dc_replace(
        before_parent,
        children=(payload, sibling),
    )
    source = OperationSource(
        statute_id="2099/12",
        effective="2099-12-01",
        raw_text=(
            "muutetaan 1 §"
            if root_level
            else "muutetaan 12 luvun 1 §"
        ),
    )
    op = AmendmentOp(
        op_id="bootstrap-section-1",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="1",
        target_chapter=None if root_level else "12",
        source_statute=source.statute_id,
    )
    op.lo = LegalOperation(
        op_id=op.op_id,
        sequence=3,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=target_path),
        payload=payload,
        source=source,
        parse_witness=ParseWitness(rule_id="fi.test.bootstrap_section"),
        witness_rule_id="fi.test.bootstrap_section",
    )
    completeness = PayloadCompletenessWitness(
        kind="complete",
        reasons=("no_sparse_or_fragmentary_signals",),
        tail_policy="replace_if_target_scope_requires",
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=payload,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="1",
        target_chapter=None if root_level else "12",
        target_address=LegalAddress(path=target_path),
        payload_completeness=completeness,
        op_source=source,
    )
    rule = RecoveryKind.SECTION_REPLACE_BOOTSTRAP_GAP_ESTABLISH.value
    receipt = WriteReceipt(
        op_id=op.op_id,
        helper="fi.test.bootstrap_section",
        action="replace",
        bound_target_path=target_path,
        landed_primary_path=parent_path,
        replaced_paths=(parent_path,),
        recovery_rule_ids=(rule,),
        pre_hashes={
            receipt_address_string(parent_path):
                structural_subtree_hash(before_parent)
        },
        post_hashes={
            receipt_address_string(parent_path):
                structural_subtree_hash(after_parent)
        },
        divergence_kind=DivergenceKind.EXPLAINED_BY_RULE,
    )
    audit = ObservedWriteAudit(
        op_id=op.op_id,
        observed_changed_paths=(parent_path,),
        receipt_declared_paths=(parent_path,),
        undeclared_paths=(),
        unobserved_declared_paths=(),
        audit_status="clean",
    )
    return _BootstrapSectionFixture(
        rop=rop,
        evidence=AppliedGroupMemberEvidence(
            rop=rop,
            disposition="APPLIED",
            boundary_account=_CLEAR_BOUNDARY,
            write_receipt=receipt,
            write_audit=audit,
            path_states=(
                AppliedPathState(parent_path, before_parent, after_parent),
            ),
            exact_target_state=AppliedPathState(
                target_path,
                None,
                payload,
            ),
            apply_sequence=3,
        ),
        parent_path=parent_path,
        target_path=target_path,
        payload=payload,
    )


def _bootstrap_with_parent_transition(
    fixture: _BootstrapSectionFixture,
    *,
    before_parent: IRNode,
    after_parent: IRNode,
    before_target: IRNode | None,
    after_target: IRNode | None,
) -> AppliedGroupMemberEvidence:
    receipt = fixture.evidence.write_receipt
    assert receipt is not None
    return dc_replace(
        fixture.evidence,
        write_receipt=dc_replace(
            receipt,
            pre_hashes={
                receipt_address_string(fixture.parent_path):
                    structural_subtree_hash(before_parent)
            },
            post_hashes={
                receipt_address_string(fixture.parent_path):
                    structural_subtree_hash(after_parent)
            },
        ),
        path_states=(
            AppliedPathState(
                fixture.parent_path,
                before_parent,
                after_parent,
            ),
        ),
        exact_target_state=AppliedPathState(
            fixture.target_path,
            before_target,
            after_target,
        ),
    )


def _emit_bootstrap_fixture(
    fixture: _BootstrapSectionFixture,
    evidence: AppliedGroupMemberEvidence | None = None,
) -> tuple[list[LegalOperation], list[SourcePathology]]:
    rows: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []
    emit_landed_recovery_timeline_ops(
        [fixture.rop],
        (fixture.evidence if evidence is None else evidence,),
        rows,
        "2099/12",
        "Bootstrap exact section",
        None,
        dt.date(2099, 12, 1),
        pathologies,
        path_hint=fixture.target_path,
    )
    return rows, pathologies


@pytest.mark.parametrize("root_level", (False, True))
def test_bootstrap_section_projection_requires_independent_exact_parent_proof(
    root_level: bool,
) -> None:
    fixture = _bootstrap_section_fixture(root_level=root_level)
    rows, pathologies = _emit_bootstrap_fixture(fixture)
    assert pathologies == []
    assert len(rows) == 1
    assert rows[0].action is StructuralAction.INSERT
    assert rows[0].target.path == fixture.target_path
    assert rows[0].payload == fixture.payload
    assert rows[0].witness_rule_id == (
        RecoveryKind.SECTION_REPLACE_BOOTSTRAP_GAP_ESTABLISH.value
    )
    assert rows[0].execution_authorization is None

    parent = fixture.evidence.path_states[0]
    assert parent.before_node is not None
    assert parent.after_node is not None
    sibling = parent.before_node.children[0]
    occupied = _section("1", _content("occupied old section"))
    occupied_before = dc_replace(
        parent.before_node,
        children=(occupied, sibling),
    )
    occupied_after = dc_replace(
        parent.after_node,
        children=(fixture.payload, sibling),
    )
    changed_sibling = _section("2", _content("illicit sibling change"))
    sibling_changed_after = dc_replace(
        parent.after_node,
        children=(fixture.payload, changed_sibling),
    )
    duplicate_after = dc_replace(
        parent.after_node,
        children=(fixture.payload, fixture.payload, sibling),
    )
    cases = (
        (
            _bootstrap_with_parent_transition(
                fixture,
                before_parent=occupied_before,
                after_parent=occupied_after,
                before_target=occupied,
                after_target=fixture.payload,
            ),
            "landed_bootstrap_exact_target_occupancy_invalid",
        ),
        (
            dc_replace(
                fixture.evidence,
                exact_target_state=AppliedPathState(
                    fixture.target_path,
                    None,
                    _section("1", _content("forged payload")),
                ),
            ),
            "landed_bootstrap_landed_write_exact_target_state_mismatch",
        ),
        (
            _bootstrap_with_parent_transition(
                fixture,
                before_parent=parent.before_node,
                after_parent=sibling_changed_after,
                before_target=None,
                after_target=fixture.payload,
            ),
            "landed_bootstrap_parent_reconstruction_mismatch",
        ),
        (
            _bootstrap_with_parent_transition(
                fixture,
                before_parent=parent.before_node,
                after_parent=duplicate_after,
                before_target=None,
                after_target=fixture.payload,
            ),
            "landed_bootstrap_landed_write_exact_target_state_mismatch",
        ),
        (
            fixture.evidence,
            "landed_bootstrap_complete_payload_witness_missing",
        ),
    )
    for evidence, expected_reason in cases:
        case_fixture = fixture
        if expected_reason == "landed_bootstrap_complete_payload_witness_missing":
            rop = dc_replace(fixture.rop, payload_completeness=None)
            case_fixture = dc_replace(
                fixture,
                rop=rop,
                evidence=dc_replace(evidence, rop=rop),
            )
            evidence = case_fixture.evidence
        blocked, blocked_pathologies = _emit_bootstrap_fixture(
            case_fixture,
            evidence,
        )
        assert blocked == []
        assert [p.detail["reason_code"] for p in blocked_pathologies] == [
            expected_reason
        ]


def test_landed_exact_export_is_identity_target_state_total_and_ordered() -> None:
    first_rop, first = _landed_section_insert_fixture("5 a", op_id="insert-5a")
    second_rop, second = _landed_section_insert_fixture("5 b", op_id="insert-5b")
    first = dc_replace(first, apply_sequence=1)
    second = dc_replace(second, apply_sequence=2)
    emitted: list[LegalOperation] = []

    assert emit_landed_exact_timeline_ops(
        [first_rop],
        (first,),
        emitted,
        "2099/1",
        "Amendment",
        None,
        dt.date(2099, 1, 1),
        [],
    )
    assert emit_landed_exact_timeline_ops(
        [second_rop],
        (second,),
        emitted,
        "2099/1",
        "Amendment",
        None,
        dt.date(2099, 1, 1),
        [],
    )

    assert [op.sequence for op in emitted] == [1, 2]
    assert [op.target.path for op in emitted] == [
        (("section", "5 a"),),
        (("section", "5 b"),),
    ]
    assert emitted[0].payload == first.path_states[0].after_node


def test_receipt_directed_temporary_whole_section_uses_captured_state_only() -> None:
    rop, evidence = _landed_section_insert_fixture(
        "5 c",
        op_id="temporary-insert-5c",
        is_temporary=True,
    )
    landed = evidence.path_states[0].after_node
    assert landed is not None
    contradictory_current = _section("5 c", _content("later fold value"))

    def _emit(
        evidence_rows: list[AppliedGroupMemberEvidence],
    ) -> tuple[list[LegalOperation], list[SourcePathology]]:
        rows: list[LegalOperation] = []
        pathologies: list[SourcePathology] = []
        emit_apply_group_snapshot_if_allowed(
            ApplyGroupSnapshotRequest(
                state=ReplayState(ir=_body(contradictory_current)),
                group=ApplyGroupState(
                    prev_group_key=rop.resolved_group_key_view,
                    group_rops=[rop],
                    group_path_hint=(("section", "5 c"),),
                    member_evidence=evidence_rows,
                ),
                amendment_id="2099/1",
                source_title="Temporary whole section",
                amendment_issue_date=None,
                amendment_effective_date=dt.date(2099, 1, 1),
                migration_ledger=None,
            ),
            ApplyGroupSnapshotSinks(
                lo_ops_out=rows,
                source_pathologies_out=pathologies,
            ),
        )
        return rows, pathologies

    rows, pathologies = _emit([evidence])
    assert pathologies == []
    assert len(rows) == 1
    assert rows[0].payload == landed
    assert rows[0].payload != contradictory_current
    assert rows[0].source is not None
    assert rows[0].source.expires == "2100-01-01"

    missing_rows, missing_pathologies = _emit([])
    assert missing_rows == []
    assert [item.detail["reason_code"] for item in missing_pathologies] == [
        "timeline_export_member_unaccounted"
    ]


def test_landed_exact_rejects_canonical_operation_donor_mismatch() -> None:
    rop, evidence = _landed_section_insert_fixture(
        "5 d",
        op_id="insert-5d",
    )
    template = rop.op.lo
    assert template is not None
    assert template.source is not None
    cases = (
        (
            dc_replace(template, op_id="donor-op"),
            "landed_exact_canonical_operation_op_id_mismatch",
        ),
        (
            dc_replace(template, action=StructuralAction.REPLACE),
            "landed_exact_canonical_operation_action_mismatch",
        ),
        (
            dc_replace(template, payload=_section("5 d", _content("forged"))),
            "landed_exact_payload_not_canonical_source",
        ),
        (
            dc_replace(
                template,
                source=dc_replace(
                    template.source,
                    effective="2099-01-02",
                ),
            ),
            "landed_exact_canonical_operation_source_identity_mismatch",
        ),
        (
            dc_replace(
                template,
                source=dc_replace(
                    template.source,
                    branch_id="hostile-branch",
                    scenario_id="hostile-scenario",
                ),
            ),
            "landed_exact_canonical_operation_source_identity_mismatch",
        ),
    )

    for donor, expected_reason in cases:
        donor_op = dc_replace(rop.op, lo=donor)
        donor_rop = dc_replace(rop, op=donor_op)
        donor_evidence = dc_replace(evidence, rop=donor_rop)
        rows: list[LegalOperation] = []
        pathologies: list[SourcePathology] = []

        emit_landed_exact_timeline_ops(
            [donor_rop],
            (donor_evidence,),
            rows,
            "2099/1",
            "Amendment",
            None,
            dt.date(2099, 1, 1),
            pathologies,
        )

        assert rows == []
        assert [item.detail["reason_code"] for item in pathologies] == [
            expected_reason
        ]


def test_landed_exact_accepts_source_completeness_markers_stripped_from_state() -> None:
    """Source leftover completeness attrs must not block an exact PIT row.

    Completeness is named on the typed witness and
    ``LegalOperation.snapshot_ownership``.  Leftover ``lawvm_*`` completeness
    attrs on the source payload are stripped for comparison only.  The landed
    IR must not carry them.
    """

    rop, evidence = _landed_section_insert_fixture(
        "5 marker",
        op_id="insert-5-marker",
    )
    template = rop.op.lo
    assert template is not None
    canonical = template.payload
    assert canonical is not None
    witness = PayloadCompletenessWitness(
        kind="complete",
        reasons=("no_sparse_or_fragmentary_signals",),
        tail_policy="replace_if_target_scope_requires",
    )
    canonical = dc_replace(
        canonical,
        attrs={
            "lawvm_tail_policy": witness.tail_policy,
            "lawvm_payload_completeness_kind": witness.kind,
        },
    )
    landed = dc_replace(canonical, attrs={})
    marker_op = dc_replace(
        rop.op,
        lo=dc_replace(template, payload=canonical),
    )
    marker_rop = dc_replace(
        rop,
        op=marker_op,
        muutos_ir=canonical,
        payload_completeness=witness,
    )
    target = ("section", "5 marker")
    target_path = (target,)
    assert evidence.write_receipt is not None
    marker_receipt = dc_replace(
        evidence.write_receipt,
        post_hashes={receipt_address_string(target_path): structural_subtree_hash(landed)},
    )
    marker_evidence = dc_replace(
        evidence,
        rop=marker_rop,
        write_receipt=marker_receipt,
        path_states=(AppliedPathState(target_path, None, landed),),
        exact_target_state=AppliedPathState(target_path, None, landed),
    )

    rows: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []
    emitted = emit_landed_exact_timeline_ops(
        [marker_rop],
        (marker_evidence,),
        rows,
        "2099/1",
        "Amendment",
        None,
        dt.date(2099, 1, 1),
        pathologies,
    )

    assert emitted == frozenset({marker_rop.op_id})
    assert pathologies == []
    assert len(rows) == 1
    assert rows[0].payload == landed
    assert rows[0].payload is not None
    assert "lawvm_tail_policy" not in rows[0].payload.attrs


def test_landed_exact_rejects_leftover_completeness_attrs_as_complete_owner_proof() -> None:
    """Leftover landed completeness attrs are not a complete-owner proof.

    ``emit_landed_exact_timeline_ops`` must refuse a landing whose only
    difference from the canonical source is leftover
    ``lawvm_tail_policy`` / ``lawvm_payload_completeness_kind`` /
    ``lawvm_materialization_policy`` attrs.  Completeness is named on the
    typed witness, not on those attrs.
    """

    rop, evidence = _landed_section_insert_fixture(
        "5 leftover",
        op_id="insert-5-leftover",
    )
    template = rop.op.lo
    assert template is not None
    canonical = template.payload
    assert canonical is not None
    witness = PayloadCompletenessWitness(
        kind="complete",
        reasons=("no_sparse_or_fragmentary_signals",),
        tail_policy="replace_if_target_scope_requires",
    )
    landed = dc_replace(
        canonical,
        attrs={
            "lawvm_tail_policy": witness.tail_policy,
            "lawvm_payload_completeness_kind": witness.kind,
            "lawvm_materialization_policy": "replace_if_target_scope_requires",
        },
    )
    leftover_op = dc_replace(
        rop.op,
        lo=dc_replace(template, payload=canonical, snapshot_ownership="unresolved"),
    )
    leftover_rop = dc_replace(
        rop,
        op=leftover_op,
        muutos_ir=canonical,
        payload_completeness=witness,
    )
    target = ("section", "5 leftover")
    target_path = (target,)
    assert evidence.write_receipt is not None
    leftover_receipt = dc_replace(
        evidence.write_receipt,
        post_hashes={
            receipt_address_string(target_path): structural_subtree_hash(landed)
        },
    )
    leftover_evidence = dc_replace(
        evidence,
        rop=leftover_rop,
        write_receipt=leftover_receipt,
        path_states=(AppliedPathState(target_path, None, landed),),
        exact_target_state=AppliedPathState(target_path, None, landed),
    )

    rows: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []
    emit_landed_exact_timeline_ops(
        [leftover_rop],
        (leftover_evidence,),
        rows,
        "2099/1",
        "Amendment",
        None,
        dt.date(2099, 1, 1),
        pathologies,
    )

    assert rows == []
    assert [item.detail["reason_code"] for item in pathologies] == [
        "landed_exact_payload_not_canonical_source"
    ]


def _landed_section_replace_carried_heading_fixture() -> tuple[
    ResolvedOp,
    AppliedGroupMemberEvidence,
]:
    path = (("section", "5"),)
    source = OperationSource(
        statute_id="2099/2",
        effective="2099-01-01",
        raw_text="5 § muutetaan.",
    )
    witness = PayloadCompletenessWitness(
        kind="complete",
        reasons=("no_sparse_or_fragmentary_signals",),
        tail_policy="replace_if_target_scope_requires",
    )
    canonical = _section(
        "5",
        IRNode(kind=IRNodeKind.NUM, text="5 §"),
        _subsection("1", _content("new content")),
    )
    canonical_with_markers = dc_replace(
        canonical,
        attrs={
            "lawvm_tail_policy": witness.tail_policy,
            "lawvm_payload_completeness_kind": witness.kind,
        },
    )
    before = _section(
        "5",
        IRNode(kind=IRNodeKind.NUM, text="5 §"),
        IRNode(kind=IRNodeKind.HEADING, text="Existing heading"),
        _subsection("1", _content("old content")),
    )
    landed = _section(
        "5",
        IRNode(kind=IRNodeKind.NUM, text="5 §"),
        IRNode(kind=IRNodeKind.HEADING, text="Existing heading"),
        _subsection("1", _content("new content")),
    )
    op = AmendmentOp(
        op_id="replace-5-carried-heading",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="5",
        source_statute=source.statute_id,
    )
    op.lo = LegalOperation(
        op_id=op.op_id,
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=path),
        payload=canonical_with_markers,
        source=source,
        parse_witness=ParseWitness(rule_id="fi.test.complete_section_replace"),
        witness_rule_id="fi.test.complete_section_replace",
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=canonical,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="5",
        target_chapter=None,
        target_address=LegalAddress(path=path),
        op_source=source,
        payload_completeness=witness,
    )
    receipt = WriteReceipt(
        op_id=op.op_id,
        helper="test_landed_exact",
        action="replace",
        bound_target_path=path,
        landed_primary_path=path,
        replaced_paths=(path,),
        pre_hashes={receipt_address_string(path): structural_subtree_hash(before)},
        post_hashes={receipt_address_string(path): structural_subtree_hash(landed)},
        divergence_kind=DivergenceKind.EXACT_MATCH,
    )
    evidence = AppliedGroupMemberEvidence(
        rop=rop,
        disposition="APPLIED",
        boundary_account=_CLEAR_BOUNDARY,
        write_receipt=receipt,
        write_audit=ObservedWriteAudit(
            op_id=op.op_id,
            observed_changed_paths=(path,),
            receipt_declared_paths=(path,),
            undeclared_paths=(),
            unobserved_declared_paths=(),
            audit_status="clean",
        ),
        path_states=(AppliedPathState(path, before, landed),),
        full_tree_before=_body(before),
        full_tree_after=_body(landed),
        apply_sequence=1,
    )
    return rop, evidence


def _landed_cross_verb_move_retarget_fixture() -> tuple[
    ResolvedOp,
    AppliedGroupMemberEvidence,
]:
    target_path = (("chapter", "9"), ("section", "85b"))
    parent_path = target_path[:-1]
    source = OperationSource(
        statute_id="2099/retarget",
        effective="2099-01-01",
        raw_text=(
            "muutetaan 85 b §, siirretään muutettu 85 b § 9 lukuun."
        ),
    )
    before = _section("85b", _subsection("1", _content("old wording")))
    payload = _section("85b", _subsection("1", _content("new wording")))
    move_destination = LegalAddress(path=parent_path)
    parse_witness = ParseWitness(
        rule_id="fi.test.cross_verb_move_retarget",
        resolution=ResolutionWitness(
            resolver_rule_id=(
                "fi.surface_resolution.cross_verb_move_retarget.v1"
            ),
            context={
                "resolution_kind": "cross_verb_move_retarget",
                "resolution_detail": "85b",
            },
        ),
    )
    op = AmendmentOp(
        op_id="replace-cross-verb-85b",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="85b",
        target_chapter="9",
        source_statute=source.statute_id,
        move_clause_target_unit_kind="chapter",
    )
    op.lo = LegalOperation(
        op_id=op.op_id,
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=target_path),
        payload=payload,
        source=source,
        parse_witness=parse_witness,
        witness_rule_id="fi.test.cross_verb_move_retarget",
        move_destination=move_destination,
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=payload,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="85b",
        target_chapter="9",
        target_address=LegalAddress(path=target_path),
        op_source=source,
    )
    receipt = WriteReceipt(
        op_id=op.op_id,
        helper="test_cross_verb_move_retarget",
        action="replace",
        bound_target_path=target_path,
        landed_primary_path=target_path,
        replaced_paths=(target_path,),
        pre_hashes={
            receipt_address_string(target_path): structural_subtree_hash(before)
        },
        post_hashes={
            receipt_address_string(target_path): structural_subtree_hash(payload)
        },
        divergence_kind=DivergenceKind.EXACT_MATCH,
    )
    evidence = AppliedGroupMemberEvidence(
        rop=rop,
        disposition="APPLIED",
        boundary_account=_CLEAR_BOUNDARY,
        write_receipt=receipt,
        write_audit=ObservedWriteAudit(
            op_id=op.op_id,
            observed_changed_paths=(target_path,),
            receipt_declared_paths=(target_path,),
            undeclared_paths=(),
            unobserved_declared_paths=(),
            audit_status="clean",
        ),
        path_states=(AppliedPathState(target_path, before, payload),),
        full_tree_before=_body(before),
        full_tree_after=_body(payload),
        apply_sequence=1,
    )
    return rop, evidence


def test_landed_exact_projects_typed_cross_verb_move_retarget() -> None:
    rop, evidence = _landed_cross_verb_move_retarget_fixture()
    rows: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []

    emitted = emit_landed_exact_timeline_ops(
        [rop],
        (evidence,),
        rows,
        "2099/retarget",
        "Cross-verb retarget",
        None,
        dt.date(2099, 1, 1),
        pathologies,
    )

    assert emitted == frozenset({rop.op_id})
    assert pathologies == []
    assert len(rows) == 1
    assert rows[0].target.path == (("chapter", "9"), ("section", "85b"))
    assert rows[0].move_destination is None
    assert FI_CROSS_VERB_MOVE_RETARGET_PROJECTION_RULE_ID in rows[0].provenance_tags


def test_2010_290_cross_verb_retarget_has_timeline_effect() -> None:
    result = replay_xml_for_test("2010/290", mode="official_consolidation", quiet=True)
    target_path = (("chapter", "9"), ("section", "85b"))
    address = next(
        address for address in result.products.timelines if address.path == target_path
    )
    assert any(
        version.source is not None
        and version.source.statute_id == "2020/575"
        for version in result.products.timelines[address].versions
    )
    assert not any(
        row.get("source_statute") == "2020/575"
        and row.get("code") == "FI_TIMELINE_EXPORT_AUTHORITY_UNRESOLVED"
        for row in result.source_pathology_rows()
    )


def test_landed_exact_accepts_complete_section_replace_carried_heading() -> None:
    """A live heading may survive a complete replace only with a tree witness."""

    rop, evidence = _landed_section_replace_carried_heading_fixture()
    rows: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []

    emitted = emit_landed_exact_timeline_ops(
        [rop],
        (evidence,),
        rows,
        "2099/2",
        "Amendment",
        None,
        dt.date(2099, 1, 1),
        pathologies,
    )

    assert emitted == frozenset({rop.op_id})
    assert pathologies == []
    assert len(rows) == 1
    assert rows[0].payload == evidence.path_states[0].after_node
    assert FI_COMPLETE_SECTION_CARRIED_HEADING_RULE_ID in rows[0].provenance_tags


def test_landed_exact_rejects_changed_carried_heading() -> None:
    """The carry proof cannot authorize a newly changed heading."""

    rop, evidence = _landed_section_replace_carried_heading_fixture()
    path = (("section", "5"),)
    assert evidence.full_tree_after is not None
    landed = evidence.path_states[0].after_node
    assert landed is not None
    changed_heading = IRNode(kind=IRNodeKind.HEADING, text="Changed heading")
    hostile = dc_replace(
        landed,
        children=(landed.children[0], changed_heading, *landed.children[2:]),
    )
    assert evidence.write_receipt is not None
    hostile_evidence = dc_replace(
        evidence,
        path_states=(AppliedPathState(path, evidence.path_states[0].before_node, hostile),),
        full_tree_after=_body(hostile),
        write_receipt=dc_replace(
            evidence.write_receipt,
            post_hashes={receipt_address_string(path): structural_subtree_hash(hostile)},
        ),
    )
    rows: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []

    emit_landed_exact_timeline_ops(
        [rop],
        (hostile_evidence,),
        rows,
        "2099/2",
        "Amendment",
        None,
        dt.date(2099, 1, 1),
        pathologies,
    )

    assert rows == []
    assert [item.detail["reason_code"] for item in pathologies] == [
        "landed_exact_payload_not_canonical_source"
    ]


def test_apply_group_withholds_unowned_nonmigration_riders_and_events() -> None:
    rop, evidence = _landed_section_insert_fixture(
        "5 e",
        op_id="insert-5e",
    )
    template = rop.op.lo
    assert template is not None
    path = (("section", "5 e"),)
    event = MigrationEvent(
        event_id="hostile-nonmigration-event",
        kind="move",
        from_address=LegalAddress(path=path),
        to_address=LegalAddress(path=(("section", "99"),)),
    )
    cases = (
        (
            dc_replace(
                rop,
                op=dc_replace(
                    rop.op,
                    lo=dc_replace(
                        template,
                        move_destination=LegalAddress(
                            path=(("section", "99"),)
                        ),
                    ),
                ),
            ),
            evidence,
            "landed_exact_canonical_operation_unowned_semantic_rider",
        ),
        (
            rop,
            dc_replace(evidence, migration_events=(event,)),
            "landed_exact_unowned_migration_events",
        ),
    )

    for hostile_rop, hostile_evidence, expected_reason in cases:
        hostile_evidence = dc_replace(
            hostile_evidence,
            rop=hostile_rop,
        )
        rows: list[LegalOperation] = []
        pathologies: list[SourcePathology] = []
        after_node = evidence.path_states[0].after_node
        assert after_node is not None
        emit_apply_group_snapshot_if_allowed(
            ApplyGroupSnapshotRequest(
                state=ReplayState(ir=_body(after_node)),
                group=ApplyGroupState(
                    prev_group_key=hostile_rop.resolved_group_key_view,
                    group_rops=[hostile_rop],
                    group_path_hint=path,
                    member_evidence=[hostile_evidence],
                ),
                amendment_id="2099/1",
                source_title="Hostile nonmigration carrier",
                amendment_issue_date=None,
                amendment_effective_date=dt.date(2099, 1, 1),
                migration_ledger=None,
            ),
            ApplyGroupSnapshotSinks(
                lo_ops_out=rows,
                source_pathologies_out=pathologies,
            ),
        )

        assert rows == []
        assert [item.detail["reason_code"] for item in pathologies] == [
            expected_reason
        ]


def test_landed_exact_repeal_never_derives_action_from_placeholder_attr() -> None:
    path = (("section", "9"),)
    before = _section("9", _content("live"))
    after = IRNode(
        kind=before.kind,
        label=before.label,
        text=before.text,
        attrs={"lawvm_repeal_placeholder": "1"},
        children=before.children,
    )
    assert structural_subtree_hash(before) == structural_subtree_hash(after)
    source = OperationSource(
        statute_id="2099/9",
        effective="2099-09-01",
        raw_text="kumotaan 9 §",
    )
    op = AmendmentOp(
        op_id="repeal-9",
        op_type=OpType.REPEAL,
        target_unit_kind="section",
        target_section="9",
        source_statute=source.statute_id,
    )
    op.lo = LegalOperation(
        op_id=op.op_id,
        sequence=1,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=path),
        source=source,
        parse_witness=ParseWitness(rule_id="fi.test.repeal"),
        witness_rule_id="fi.test.repeal",
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="9",
        target_chapter=None,
        target_address=LegalAddress(path=path),
        op_source=source,
    )
    receipt = WriteReceipt(
        op_id=op.op_id,
        helper="test_attrs_blind_repeal",
        action="repeal",
        bound_target_path=path,
        landed_primary_path=path,
        consumed_paths=(path,),
        pre_hashes={
            receipt_address_string(path): structural_subtree_hash(before)
        },
        post_hashes={
            receipt_address_string(path): structural_subtree_hash(after)
        },
    )
    audit = ObservedWriteAudit(
        op_id=op.op_id,
        observed_changed_paths=(path,),
        receipt_declared_paths=(path,),
        undeclared_paths=(),
        unobserved_declared_paths=(),
        audit_status="clean",
    )
    evidence = AppliedGroupMemberEvidence(
        rop=rop,
        disposition="APPLIED",
        boundary_account=_CLEAR_BOUNDARY,
        write_receipt=receipt,
        write_audit=audit,
        path_states=(AppliedPathState(path, before, after),),
    )
    rows: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []

    emit_landed_exact_timeline_ops(
        [rop],
        (evidence,),
        rows,
        source.statute_id,
        "Amendment",
        None,
        dt.date(2099, 9, 1),
        pathologies,
    )

    assert rows == []
    assert [item.detail["reason_code"] for item in pathologies] == [
        "landed_exact_landed_write_category_occupancy_mismatch"
    ]


def test_landed_exact_repeal_accepts_exact_replacement_placeholder_receipt() -> None:
    path = (("section", "9"),)
    before = _section("9", _content("live"))
    placeholder = IRNode(
        kind=IRNodeKind.SECTION,
        label="9",
        attrs={"lawvm_repeal_placeholder": "1"},
    )
    source = OperationSource(
        statute_id="2099/9",
        effective="2099-09-01",
        raw_text="kumotaan 9 §",
    )
    op = AmendmentOp(
        op_id="repeal-9-as-placeholder",
        op_type=OpType.REPEAL,
        target_unit_kind="section",
        target_section="9",
        source_statute=source.statute_id,
    )
    op.lo = LegalOperation(
        op_id=op.op_id,
        sequence=1,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=path),
        source=source,
        parse_witness=ParseWitness(rule_id="fi.test.repeal"),
        witness_rule_id="fi.test.repeal",
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="9",
        target_chapter=None,
        target_address=LegalAddress(path=path),
        op_source=source,
    )
    receipt = WriteReceipt(
        op_id=op.op_id,
        helper="test_exact_placeholder_repeal",
        action="repeal",
        bound_target_path=path,
        landed_primary_path=path,
        replaced_paths=(path,),
        pre_hashes={
            receipt_address_string(path): structural_subtree_hash(before)
        },
        post_hashes={
            receipt_address_string(path):
                structural_subtree_hash(placeholder)
        },
        divergence_kind=DivergenceKind.EXACT_MATCH,
    )
    evidence = AppliedGroupMemberEvidence(
        rop=rop,
        disposition="APPLIED",
        boundary_account=_CLEAR_BOUNDARY,
        write_receipt=receipt,
        write_audit=ObservedWriteAudit(
            op_id=op.op_id,
            observed_changed_paths=(path,),
            receipt_declared_paths=(path,),
            undeclared_paths=(),
            unobserved_declared_paths=(),
            audit_status="clean",
        ),
        path_states=(AppliedPathState(path, before, placeholder),),
        full_tree_before=_body(before),
        full_tree_after=_body(placeholder),
    )
    rows: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []

    emit_landed_exact_timeline_ops(
        [rop],
        (evidence,),
        rows,
        source.statute_id,
        "Amendment",
        None,
        dt.date(2099, 9, 1),
        pathologies,
    )

    assert pathologies == []
    assert len(rows) == 1
    assert rows[0].action is StructuralAction.REPEAL
    assert rows[0].target.path == path
    assert rows[0].payload is None


def test_exact_repeal_proof_accepts_native_placeholder_receipt_only_for_placeholder() -> None:
    path = (("section", "6"),)
    before = _section("6", _content("live"))
    placeholder = IRNode(
        kind=IRNodeKind.SECTION,
        label="6",
        attrs={"lawvm_repeal_placeholder": "1"},
    )
    receipt = WriteReceipt(
        op_id="native-repeal-6",
        helper="test_native_placeholder_repeal",
        action="repeal",
        bound_target_path=path,
        landed_primary_path=path,
        placeholder_created_paths=(path,),
    )

    assert _receipt_proves_exact_repeal_landing(
        receipt,
        AppliedPathState(path, before, placeholder),
        path,
    )
    assert not _receipt_proves_exact_repeal_landing(
        receipt,
        AppliedPathState(path, before, _section("6", _content("still live"))),
        path,
    )


def test_exact_repeal_proof_accepts_one_step_part_rebound_placeholder() -> None:
    target = (
        ("part", "2"),
        ("chapter", "6"),
        ("section", "1"),
        ("subsection", "2"),
    )
    bound = target[1:]
    before = _subsection("2", _content("live"))
    placeholder = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="2",
        attrs={"lawvm_repeal_placeholder": "1"},
    )
    receipt = WriteReceipt(
        op_id="part-rebound-subsection-repeal",
        helper="fi.apply.resolved_op_write",
        action="repeal",
        bound_target_path=bound,
        landed_primary_path=target,
        replaced_paths=(target,),
        recovery_rule_ids=(FI_TIMELINE_PART_CONTAINER_REBIND_RULE_ID,),
        divergence_kind=DivergenceKind.EXPLAINED_BY_RULE,
    )

    assert _receipt_proves_exact_repeal_landing(
        receipt,
        AppliedPathState(target, before, placeholder),
        target,
    )
    # A sibling-qualified target or a non-placeholder after-state must remain
    # refused even when the apply marker is present.
    sibling = (*target[:-1], ("subsection", "3"))
    assert not _receipt_proves_exact_repeal_landing(
        receipt,
        AppliedPathState(sibling, before, placeholder),
        sibling,
    )
    assert not _receipt_proves_exact_repeal_landing(
        receipt,
        AppliedPathState(target, before, _subsection("2", _content("live"))),
        target,
    )


def test_exact_recovery_projects_only_source_owned_repeal_placeholder_reuse() -> None:
    path = (("chapter", "5"), ("section", "51"), ("subsection", "3"))
    payload = _subsection("3", _content("new source-owned occupant"))
    source = OperationSource(
        statute_id="2022/1149",
        effective="2023-01-01",
        raw_text="lisätään 51 §:ään kumotun 3 momentin tilalle uusi 3 momentti",
    )
    op = AmendmentOp(
        op_id="insert-repealed-slot",
        op_type=OpType.INSERT,
        target_unit_kind="section",
        target_section="51",
        target_chapter="5",
        target_paragraph=3,
        source_statute=source.statute_id,
        lo=LegalOperation(
            op_id="insert-repealed-slot",
            sequence=1,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=path),
            source=source,
            parse_witness=ParseWitness(rule_id="fi.test.repealed_slot_insert"),
            witness_rule_id="fi.test.repealed_slot_insert",
        ),
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=payload,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="51",
        target_chapter="5",
        target_address=LegalAddress(path=path),
        op_source=source,
    )
    rop = dc_replace(rop, amend_sub_ir=payload)
    placeholder = _subsection("3")
    placeholder = dc_replace(
        placeholder,
        attrs={"lawvm_repeal_placeholder": "1"},
    )
    state = AppliedPathState(path, placeholder, payload)

    assert (
        _exact_recovery_semantic_failure_reason(
            rop,
            recovery_kind=(
                RecoveryKind
                .SUBSECTION_INSERT_REPEAL_PLACEHOLDER_REPLACE
            ),
            target_state=state,
        )
        is None
    )
    assert _exact_recovery_semantic_failure_reason(
        rop,
        recovery_kind=(
            RecoveryKind
            .SUBSECTION_INSERT_REPEAL_PLACEHOLDER_REPLACE
        ),
        target_state=dc_replace(
            state,
            after_node=_subsection("3", _content("forged occupant")),
        ),
    ) == "exact_repeal_placeholder_reuse_payload_mismatch"
    assert _exact_recovery_semantic_failure_reason(
        rop,
        recovery_kind=(
            RecoveryKind
            .SUBSECTION_INSERT_REPEAL_PLACEHOLDER_REPLACE
        ),
        target_state=dc_replace(
            state,
            before_node=_subsection("3", _content("still live")),
        ),
    ) == "exact_repeal_placeholder_reuse_transition_invalid"


def test_landed_exact_export_rejects_forged_or_incomplete_proof() -> None:
    rop, evidence = _landed_section_insert_fixture("5 a", op_id="insert-5a")
    assert evidence.write_receipt is not None
    assert evidence.write_audit is not None
    extra_path = (("section", "unrelated"),)
    cases = (
        dc_replace(
            evidence,
            boundary_account=_VIOLATION_BOUNDARY,
        ),
        dc_replace(
            evidence,
            write_receipt=dc_replace(
                evidence.write_receipt,
                divergence_kind=None,
            ),
        ),
        dc_replace(
            evidence,
            write_receipt=dc_replace(
                evidence.write_receipt,
                divergence_kind=DivergenceKind.PREFIX_OF_LANDED,
            ),
        ),
        dc_replace(
            evidence,
            write_receipt=dc_replace(evidence.write_receipt, op_id="forged"),
        ),
        dc_replace(
            evidence,
            write_audit=dc_replace(evidence.write_audit, op_id="forged"),
        ),
        dc_replace(
            evidence,
            write_receipt=dc_replace(evidence.write_receipt, action="repeal"),
        ),
        dc_replace(
            evidence,
            write_receipt=dc_replace(
                evidence.write_receipt,
                created_paths=(),
                replaced_paths=evidence.write_receipt.created_paths,
            ),
        ),
        dc_replace(
            evidence,
            write_receipt=dc_replace(
                evidence.write_receipt,
                created_paths=(
                    *evidence.write_receipt.created_paths,
                    *evidence.write_receipt.created_paths,
                ),
            ),
        ),
        dc_replace(
            evidence,
            write_audit=dc_replace(
                evidence.write_audit,
                observed_changed_paths=(extra_path,),
                undeclared_paths=(extra_path,),
                audit_status="violation",
            ),
        ),
        dc_replace(
            evidence,
            write_audit=dc_replace(
                evidence.write_audit,
                observed_changed_paths=(),
                unobserved_declared_paths=(
                    evidence.write_receipt.created_paths
                ),
                audit_status="violation",
            ),
        ),
        dc_replace(
            evidence,
            path_states=(
                *evidence.path_states,
                AppliedPathState(extra_path, None, _section("unrelated")),
            ),
        ),
    )

    reasons = []
    for case in cases:
        emitted: list[LegalOperation] = []
        pathologies = []
        assert emit_landed_exact_timeline_ops(
            [rop],
            (case,),
            emitted,
            "2099/1",
            "Amendment",
            None,
            dt.date(2099, 1, 1),
            pathologies,
        )
        assert emitted == []
        reasons.append(pathologies[0].detail["reason_code"])

    wrong_target_rop, wrong_target = _landed_section_insert_fixture(
        "5 a",
        op_id="insert-wrong-target",
        resolved_label="5 b",
    )
    emitted = []
    pathologies = []
    assert emit_landed_exact_timeline_ops(
        [wrong_target_rop],
        (wrong_target,),
        emitted,
        "2099/1",
        "Amendment",
        None,
        dt.date(2099, 1, 1),
        pathologies,
    )
    assert emitted == []
    reasons.append(pathologies[0].detail["reason_code"])

    assert reasons == [
        "landed_exact_landed_mutation_boundary_violation",
        "landed_exact_landed_write_divergence_carrier_inconsistent",
        "landed_exact_landed_write_divergence_carrier_inconsistent",
        "landed_exact_write_identity_mismatch",
        "landed_exact_write_identity_mismatch",
        "landed_exact_receipt_action_mismatch",
        "landed_exact_landed_write_category_occupancy_mismatch",
        "landed_exact_landed_write_category_multiplicity_invalid",
        "landed_exact_landed_write_audit_account_invalid",
        "landed_exact_landed_write_audit_account_invalid",
        "landed_exact_landed_write_path_state_account_invalid",
        "landed_exact_resolved_target_mismatch",
    ]


def test_landed_exact_export_totalizes_missing_and_failed_peers() -> None:
    first_rop, first = _landed_section_insert_fixture("5 a", op_id="insert-5a")
    missing_rop, _ = _landed_section_insert_fixture("5 b", op_id="insert-5b")
    failed_rop, _ = _landed_section_insert_fixture("5 c", op_id="insert-5c")
    failed = AppliedGroupMemberEvidence(
        rop=failed_rop,
        disposition="APPLY_FAILED",
        boundary_account=_CLEAR_BOUNDARY,
        write_receipt=None,
        write_audit=None,
    )
    emitted: list[LegalOperation] = []
    pathologies = []

    assert emit_landed_exact_timeline_ops(
        [first_rop, missing_rop, failed_rop],
        (first, failed),
        emitted,
        "2099/1",
        "Amendment",
        None,
        dt.date(2099, 1, 1),
        pathologies,
    )

    assert [op.op_id for op in emitted] == [
        "landed_exact_timeline_insert-5a"
    ]
    assert {
        (item.detail["op_id"], item.detail["reason_code"])
        for item in pathologies
    } == {
        (
            "insert-5b",
            "landed_exact_member_evidence_missing_or_ambiguous",
        ),
        ("insert-5c", "landed_exact_member_write_proof_missing"),
    }


def test_landed_recovery_export_rejects_unregistered_named_rule() -> None:
    target = (("section", "12"), ("subsection", "4"))
    landed = (("section", "12"),)
    before = _section("12")
    after = _section(
        "12",
        _subsection("4", _content("new fourth")),
        _subsection("5", _content("carried former fourth")),
    )
    source = OperationSource(
        statute_id="2099/2",
        raw_text="muutetaan 12 §:n 4 momentti",
    )
    op = AmendmentOp(
        op_id="recover-tail",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="12",
        target_paragraph=4,
        source_statute="2099/2",
    )
    op.lo = LegalOperation(
        op_id=op.op_id,
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=target),
        source=source,
        parse_witness=ParseWitness(rule_id="fi.test.recovery"),
        witness_rule_id="fi.test.recovery",
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=_section("12", _subsection("4", _content("new fourth"))),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="12",
        target_chapter=None,
        target_address=LegalAddress(path=target),
        op_source=source,
    )
    rule = RecoveryKind.SUBSECTION_REPLACE_PREDECESSOR_TAIL_EXTRACT_INSERT.value
    receipt = WriteReceipt(
        op_id=op.op_id,
        helper="test_landed_recovery",
        action="replace",
        bound_target_path=target,
        landed_primary_path=landed,
        replaced_paths=(landed,),
        recovery_rule_ids=(rule,),
        pre_hashes={
            receipt_address_string(landed): structural_subtree_hash(before)
        },
        post_hashes={
            receipt_address_string(landed): structural_subtree_hash(after)
        },
        divergence_kind=DivergenceKind.EXPLAINED_BY_RULE,
    )
    audit = ObservedWriteAudit(
        op_id=op.op_id,
        observed_changed_paths=(landed,),
        receipt_declared_paths=(landed,),
        undeclared_paths=(),
        unobserved_declared_paths=(),
        audit_status="clean",
    )
    evidence = AppliedGroupMemberEvidence(
        rop=rop,
        disposition="APPLIED",
        boundary_account=_CLEAR_BOUNDARY,
        write_receipt=receipt,
        write_audit=audit,
        path_states=(AppliedPathState(landed, before, after),),
    )
    emitted: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []

    assert emit_landed_recovery_timeline_ops(
        [rop],
        (evidence,),
        emitted,
        "2099/2",
        "Amendment",
        None,
        None,
        pathologies,
    )
    assert emitted == []
    assert [item.detail["reason_code"] for item in pathologies] == [
        "landed_recovery_rule_not_projectable"
    ]

    recovery_rop, recovery_evidence = _landed_section_insert_fixture(
        "12 b",
        op_id="recovered-section-12b",
    )
    assert recovery_evidence.write_receipt is not None
    assert recovery_evidence.write_audit is not None
    recovery_rule = RecoveryKind.SECTION_INSERT_SAME_LABEL_REPLACE.value
    recovery_evidence = dc_replace(
        recovery_evidence,
        write_receipt=dc_replace(
            recovery_evidence.write_receipt,
            recovery_rule_ids=(recovery_rule,),
            divergence_kind=DivergenceKind.EXPLAINED_BY_RULE,
        ),
        write_audit=dc_replace(
            recovery_evidence.write_audit,
            matched_rule_ids=(recovery_rule,),
            audit_status="qualified",
        ),
    )
    recovery_path = (("section", "12 b"),)
    event = MigrationEvent(
        event_id="hostile-recovery-event",
        kind="move",
        from_address=LegalAddress(path=recovery_path),
        to_address=LegalAddress(path=(("section", "99"),)),
    )
    event_rows: list[LegalOperation] = []
    event_pathologies: list[SourcePathology] = []
    recovery_after_node = recovery_evidence.path_states[0].after_node
    assert recovery_after_node is not None
    emit_apply_group_snapshot_if_allowed(
        ApplyGroupSnapshotRequest(
            state=ReplayState(ir=_body(recovery_after_node)),
            group=ApplyGroupState(
                prev_group_key=recovery_rop.resolved_group_key_view,
                group_rops=[recovery_rop],
                group_path_hint=recovery_path,
                member_evidence=[
                    dc_replace(
                        recovery_evidence,
                        migration_events=(event,),
                    )
                ],
            ),
            amendment_id="2099/2",
            source_title="Recovery with hostile event",
            amendment_issue_date=None,
            amendment_effective_date=None,
            migration_ledger=None,
        ),
        ApplyGroupSnapshotSinks(
            lo_ops_out=event_rows,
            source_pathologies_out=event_pathologies,
        ),
    )
    assert event_rows == []
    assert [
        item.detail["reason_code"] for item in event_pathologies
    ] == ["landed_recovery_unowned_migration_events"]

    forged_action = dc_replace(
        evidence,
        write_receipt=dc_replace(receipt, action="repeal"),
    )
    forged_rows: list[LegalOperation] = []
    forged_pathologies = []
    assert emit_landed_recovery_timeline_ops(
        [rop],
        (forged_action,),
        forged_rows,
        "2099/2",
        "Amendment",
        None,
        None,
        forged_pathologies,
    )
    assert forged_rows == []
    assert forged_pathologies[0].detail["reason_code"] == (
        "landed_recovery_receipt_action_mismatch"
    )

    contradictory = dc_replace(
        evidence,
        write_receipt=dc_replace(
            receipt,
            divergence_kind=DivergenceKind.EXACT_MATCH,
        ),
    )
    contradictory_pathologies: list[SourcePathology] = []
    assert emit_landed_recovery_timeline_ops(
        [rop],
        (contradictory,),
        [],
        "2099/2",
        "Amendment",
        None,
        None,
        contradictory_pathologies,
    )
    assert [p.detail["reason_code"] for p in contradictory_pathologies] == [
        "landed_recovery_landed_write_divergence_carrier_inconsistent"
    ]

    unnamed = dc_replace(
        evidence,
        write_receipt=dc_replace(receipt, recovery_rule_ids=()),
    )
    assert not emit_landed_recovery_timeline_ops(
        [rop],
        (unnamed,),
        [],
        "2099/2",
        "Amendment",
        None,
        None,
        [],
    )


def test_part_container_rebind_exports_only_exact_typed_subsection_payload() -> None:
    resolved = (("chapter", "5"), ("section", "8"), ("subsection", "3"))
    landed = (("part", "2"), *resolved)
    before = _subsection("3", _content("old third"))
    after = _subsection("3", _content("new third"))
    source = OperationSource(
        statute_id="2023/280",
        effective="2023-03-08",
        raw_text="muutetaan 5 luvun 8 §:n 2 momentti",
    )
    op = AmendmentOp(
        op_id="shifted-replace",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="8",
        target_chapter="5",
        target_paragraph=3,
        source_statute=source.statute_id,
        target_guessing_provenance_tags=(
            "rebase_duplicate_target_shifted_replace",
        ),
        scope_provenance_tags=("chapter_scope_from_explicit_chunk",),
    )
    op.lo = LegalOperation(
        op_id=op.op_id,
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=resolved),
        source=source,
        parse_witness=ParseWitness(rule_id="fi.section_ref"),
        witness_rule_id="fi.section_ref",
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=_section("8", after),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="8",
        target_chapter="5",
        target_address=LegalAddress(path=resolved),
        op_source=source,
    )
    rop = dc_replace(rop, amend_sub_ir=after)
    rule = "fi.timeline.part_container_scope_rebind.v1"
    receipt = WriteReceipt(
        op_id=op.op_id,
        helper="fi.apply.resolved_op_write",
        action="replace",
        bound_target_path=resolved,
        landed_primary_path=landed,
        replaced_paths=(landed,),
        recovery_rule_ids=(rule,),
        pre_hashes={receipt_address_string(landed): structural_subtree_hash(before)},
        post_hashes={receipt_address_string(landed): structural_subtree_hash(after)},
        divergence_kind=DivergenceKind.EXPLAINED_BY_RULE,
    )
    audit = ObservedWriteAudit(
        op_id=op.op_id,
        observed_changed_paths=(landed,),
        receipt_declared_paths=(landed,),
        undeclared_paths=(),
        unobserved_declared_paths=(),
        matched_rule_ids=(rule,),
        audit_status="qualified",
    )
    evidence = AppliedGroupMemberEvidence(
        rop=rop,
        disposition="APPLIED",
        boundary_account=_CLEAR_BOUNDARY,
        write_receipt=receipt,
        write_audit=audit,
        path_states=(AppliedPathState(landed, before, after),),
        exact_target_state=AppliedPathState(landed, before, after),
    )
    rows: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []

    assert emit_landed_recovery_timeline_ops(
        [rop],
        (evidence,),
        rows,
        source.statute_id,
        "Amendment",
        None,
        dt.date(2023, 3, 8),
        pathologies,
        path_hint=(("part", "2"), ("chapter", "5"), ("section", "8")),
    ) == frozenset({op.op_id})
    assert pathologies == []
    assert len(rows) == 1
    assert rows[0].target.path == landed
    assert rows[0].payload == after

    drifted = _subsection("3", _content("invented drift"))
    hostile_receipt = dc_replace(
        receipt,
        post_hashes={
            receipt_address_string(landed): structural_subtree_hash(drifted)
        },
    )
    hostile = dc_replace(
        evidence,
        write_receipt=hostile_receipt,
        path_states=(AppliedPathState(landed, before, drifted),),
        exact_target_state=AppliedPathState(landed, before, drifted),
    )
    hostile_pathologies: list[SourcePathology] = []
    assert emit_landed_recovery_timeline_ops(
        [rop],
        (hostile,),
        [],
        source.statute_id,
        "Amendment",
        None,
        dt.date(2023, 3, 8),
        hostile_pathologies,
        path_hint=(("part", "2"), ("chapter", "5"), ("section", "8")),
    ) == frozenset({op.op_id})
    assert [item.detail["reason_code"] for item in hostile_pathologies] == [
        "landed_recovery_part_rebind_exact_subsection_payload_mismatch"
    ]


def test_part_container_rebind_collapses_accounted_leaf_writes_to_exact_section() -> None:
    resolved = (("chapter", "11"), ("section", "88"))
    landed = (("part", "2"), *resolved)
    intro_path = (*landed, ("subsection", "1"), ("intro", ""))
    content_path = (*landed, ("subsection", "2"), ("content", ""))
    before_intro = IRNode(kind=IRNodeKind.INTRO, text="old intro")
    after_intro = IRNode(kind=IRNodeKind.INTRO, text="new intro")
    before_content = _content("old second")
    after_content = _content("new second")
    before = _section(
        "88",
        _subsection("1", before_intro),
        _subsection("2", before_content),
    )
    after = _section(
        "88",
        _subsection("1", after_intro),
        _subsection("2", after_content),
    )
    source = OperationSource(
        statute_id="2022/1188",
        effective="2023-01-01",
        raw_text="muutetaan 88 § seuraavasti",
    )
    op = AmendmentOp(
        op_id="whole-section-leaf-writes",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="88",
        target_chapter="11",
        source_statute=source.statute_id,
        scope_provenance_tags=("chapter_scope_from_explicit_chunk",),
    )
    op.lo = LegalOperation(
        op_id=op.op_id,
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=resolved),
        payload=after,
        source=source,
        parse_witness=ParseWitness(rule_id="fi.section_ref"),
        witness_rule_id="fi.section_ref",
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=after,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="88",
        target_chapter="11",
        target_address=LegalAddress(path=resolved),
        op_source=source,
    )
    rop = dc_replace(
        rop,
        payload_completeness=PayloadCompletenessWitness(
            kind="complete",
            reasons=("no_sparse_or_fragmentary_signals",),
            tail_policy="replace_if_target_scope_requires",
        ),
    )
    rule = "fi.timeline.part_container_scope_rebind.v1"
    receipt = WriteReceipt(
        op_id=op.op_id,
        helper="fi.apply.resolved_op_write",
        action="replace",
        bound_target_path=resolved,
        landed_primary_path=intro_path,
        replaced_paths=(intro_path, content_path),
        recovery_rule_ids=(rule,),
        pre_hashes={
            receipt_address_string(intro_path): structural_subtree_hash(before_intro),
            receipt_address_string(content_path): structural_subtree_hash(before_content),
        },
        post_hashes={
            receipt_address_string(intro_path): structural_subtree_hash(after_intro),
            receipt_address_string(content_path): structural_subtree_hash(after_content),
        },
        divergence_kind=DivergenceKind.EXPLAINED_BY_RULE,
    )
    audit = ObservedWriteAudit(
        op_id=op.op_id,
        observed_changed_paths=(intro_path, content_path),
        receipt_declared_paths=(intro_path, content_path),
        undeclared_paths=(),
        unobserved_declared_paths=(),
        matched_rule_ids=(rule,),
        audit_status="qualified",
    )
    evidence = AppliedGroupMemberEvidence(
        rop=rop,
        disposition="APPLIED",
        boundary_account=_CLEAR_BOUNDARY,
        write_receipt=receipt,
        write_audit=audit,
        path_states=(
            AppliedPathState(intro_path, before_intro, after_intro),
            AppliedPathState(content_path, before_content, after_content),
        ),
        exact_target_state=AppliedPathState(landed, before, after),
    )
    rows: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []

    assert emit_landed_recovery_timeline_ops(
        [rop],
        (evidence,),
        rows,
        source.statute_id,
        "Amendment",
        None,
        dt.date(2023, 1, 1),
        pathologies,
        path_hint=landed,
    ) == frozenset({op.op_id})
    assert pathologies == []
    assert [(row.target.path, row.payload) for row in rows] == [(landed, after)]

    hostile_payload = dc_replace(
        after,
        children=(*after.children[:-1], _subsection("2", _content("drift"))),
    )
    hostile_template = dc_replace(op.lo, payload=hostile_payload)
    hostile_op = dc_replace(op, lo=hostile_template)
    hostile_rop = dc_replace(rop, op=hostile_op, muutos_ir=hostile_payload)
    hostile_pathologies: list[SourcePathology] = []
    assert emit_landed_recovery_timeline_ops(
        [hostile_rop],
        (dc_replace(evidence, rop=hostile_rop),),
        [],
        source.statute_id,
        "Amendment",
        None,
        dt.date(2023, 1, 1),
        hostile_pathologies,
        path_hint=landed,
    ) == frozenset({op.op_id})
    assert [item.detail["reason_code"] for item in hostile_pathologies] == [
        "landed_recovery_part_rebind_exact_section_payload_mismatch"
    ]


def test_part_rebind_complete_section_accounts_heading_noop_without_duplicate_row() -> None:
    resolved = (("chapter", "3"), ("section", "12"))
    landed = (("part", "2"), *resolved)
    old = _section(
        "12",
        IRNode(kind=IRNodeKind.NUM, text="12 §"),
        IRNode(kind=IRNodeKind.HEADING, text="old heading"),
        _subsection("1", _content("old body")),
    )
    source_payload = _section(
        "12",
        IRNode(kind=IRNodeKind.NUM, text="12 §"),
        IRNode(kind=IRNodeKind.HEADING, text="new heading"),
        _subsection("1", _content("new body")),
    )
    landed_payload = source_payload
    before_tree = _body(
        IRNode(
            kind=IRNodeKind.PART,
            label="2",
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="3",
                    children=(old,),
                ),
            ),
        )
    )
    after_tree = _body(
        IRNode(
            kind=IRNodeKind.PART,
            label="2",
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="3",
                    children=(landed_payload,),
                ),
            ),
        )
    )
    source = OperationSource(
        statute_id="2099/712",
        effective="2099-07-01",
        raw_text="12 § ja sen edellä oleva väliotsikko muutetaan",
    )
    parent_op = AmendmentOp(
        op_id="complete-section-parent",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="12",
        target_chapter="3",
        scope_provenance_tags=("chapter_scope_from_explicit_chunk",),
        source_statute=source.statute_id,
    )
    parent_op.lo = LegalOperation(
        op_id=parent_op.op_id,
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=resolved),
        payload=None,
        source=source,
        parse_witness=ParseWitness(rule_id="fi.section_ref"),
        witness_rule_id="fi.section_ref",
    )
    completeness = PayloadCompletenessWitness(
        kind="complete",
        reasons=("no_sparse_or_fragmentary_signals",),
        tail_policy="replace_if_target_scope_requires",
    )
    parent_rop = ResolvedOp.from_amendment_op(
        parent_op,
        muutos_ir=source_payload,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="12",
        target_chapter="3",
        target_address=LegalAddress(path=resolved),
        op_source=source,
        payload_completeness=completeness,
    )
    rebind_rule = "fi.timeline.part_container_scope_rebind.v1"
    parent_receipt = WriteReceipt(
        op_id=parent_op.op_id,
        helper="fi.apply.resolved_op_write",
        action="replace",
        bound_target_path=resolved,
        landed_primary_path=landed,
        replaced_paths=(landed,),
        recovery_rule_ids=(rebind_rule,),
        pre_hashes={receipt_address_string(landed): structural_subtree_hash(old)},
        post_hashes={
            receipt_address_string(landed): structural_subtree_hash(landed_payload)
        },
        divergence_kind=DivergenceKind.EXPLAINED_BY_RULE,
    )
    parent_evidence = AppliedGroupMemberEvidence(
        rop=parent_rop,
        disposition="APPLIED",
        boundary_account=_CLEAR_BOUNDARY,
        write_receipt=parent_receipt,
        write_audit=ObservedWriteAudit(
            op_id=parent_op.op_id,
            observed_changed_paths=(landed,),
            receipt_declared_paths=(landed,),
            undeclared_paths=(),
            unobserved_declared_paths=(),
            matched_rule_ids=(rebind_rule,),
            audit_status="qualified",
        ),
        path_states=(AppliedPathState(landed, old, landed_payload),),
        exact_target_state=AppliedPathState(landed, old, landed_payload),
        apply_sequence=1,
        full_tree_before=before_tree,
        full_tree_after=after_tree,
    )

    heading_op = AmendmentOp(
        op_id="complete-section-heading-noop",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="12",
        target_chapter="3",
        target_special="otsikko",
        source_statute=source.statute_id,
    )
    heading_op.lo = LegalOperation(
        op_id=heading_op.op_id,
        sequence=2,
        action=StructuralAction.HEADING_REPLACE,
        target=LegalAddress(path=resolved, special=FacetKind.HEADING),
        payload=None,
        source=source,
        parse_witness=ParseWitness(rule_id="fi.valiotsikko_heading_ref"),
        witness_rule_id="fi.valiotsikko_heading_ref",
    )
    heading_rop = ResolvedOp.from_amendment_op(
        heading_op,
        muutos_ir=source_payload,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="12",
        target_chapter="3",
        target_address=LegalAddress(path=resolved, special=FacetKind.HEADING),
        op_source=source,
        payload_completeness=completeness,
    )
    heading_evidence = AppliedGroupMemberEvidence(
        rop=heading_rop,
        disposition="NO_APPLY_PASS",
        write_receipt=None,
        write_audit=None,
        boundary_account=_CLEAR_BOUNDARY,
        apply_sequence=2,
        full_tree_before=after_tree,
        full_tree_after=after_tree,
    )

    rows: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []
    owned = emit_landed_recovery_timeline_ops(
        [parent_rop, heading_rop],
        (parent_evidence, heading_evidence),
        rows,
        source.statute_id,
        "Amendment",
        None,
        dt.date(2099, 7, 1),
        pathologies,
        path_hint=landed,
    )
    assert owned == {parent_op.op_id, heading_op.op_id}
    assert len(rows) == 1
    assert rows[0].target.path == landed
    assert rows[0].payload == source_payload
    assert FI_COMPLETE_SECTION_FACET_NOOP_ACCOUNT_RULE_ID in rows[0].provenance_tags
    assert pathologies == []

    wrong_heading = dc_replace(
        heading_rop,
        muutos_ir=dc_replace(
            source_payload,
            children=(
                source_payload.children[0],
                IRNode(kind=IRNodeKind.HEADING, text="wrong heading"),
                source_payload.children[2],
            ),
        ),
    )
    wrong_evidence = dc_replace(heading_evidence, rop=wrong_heading)
    wrong_rows: list[LegalOperation] = []
    wrong_pathologies: list[SourcePathology] = []
    wrong_owned = emit_landed_recovery_timeline_ops(
        [parent_rop, wrong_heading],
        (parent_evidence, wrong_evidence),
        wrong_rows,
        source.statute_id,
        "Amendment",
        None,
        dt.date(2099, 7, 1),
        wrong_pathologies,
        path_hint=landed,
    )
    assert wrong_owned == {parent_op.op_id}
    assert len(wrong_rows) == 1
    assert wrong_pathologies == []


def test_exact_export_proves_fragmentary_section_tail_and_heading_noop() -> None:
    """A typed fragmentary shell owns its preserved subsection suffix.

    This is the shape emitted by the FI 2023/216 section family: the whole
    section member carries the changed leading subsection, while an explicit
    heading member is a later ``NO_APPLY_PASS`` after the parent has supplied
    that heading.  The exact timeline lane must emit one section row and
    account the facet without treating the live tail as an unowned merge.
    """

    target = (("chapter", "5"), ("section", "76"))
    old = _section(
        "76",
        IRNode(kind=IRNodeKind.NUM, text="76 §"),
        IRNode(kind=IRNodeKind.HEADING, text="old heading"),
        _subsection("1", _content("old leading body")),
        _subsection("2", _content("preserved tail")),
    )
    source_payload = _section(
        "76",
        IRNode(kind=IRNodeKind.NUM, text="76 §"),
        IRNode(kind=IRNodeKind.HEADING, text="new heading"),
        _subsection("1", _content("new leading body")),
    )
    landed = _section(
        "76",
        IRNode(kind=IRNodeKind.NUM, text="76 §"),
        IRNode(kind=IRNodeKind.HEADING, text="new heading"),
        _subsection("1", _content("new leading body")),
        _subsection("2", _content("preserved tail")),
    )
    before_tree = _body(
        IRNode(
            kind=IRNodeKind.CHAPTER,
            label="5",
            children=(old,),
        )
    )
    after_tree = _body(
        IRNode(
            kind=IRNodeKind.CHAPTER,
            label="5",
            children=(landed,),
        )
    )
    source = OperationSource(
        statute_id="2023/216",
        effective="2023-02-23",
        raw_text="76 § ja sen edellä oleva väliotsikko muutetaan",
    )
    completeness = PayloadCompletenessWitness(
        kind="fragmentary",
        reasons=("same_group_descendant_scoped_single_subsection_shell",),
        tail_policy="preserve_unstated_tail",
    )
    parent_op = AmendmentOp(
        op_id="fragmentary-section-parent",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="76",
        target_chapter="5",
        source_statute=source.statute_id,
    )
    parent_op.lo = LegalOperation(
        op_id=parent_op.op_id,
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=target),
        payload=None,
        source=source,
        parse_witness=ParseWitness(rule_id="fi.fragmentary_section_shell"),
        witness_rule_id="fi.fragmentary_section_shell",
    )
    parent_rop = ResolvedOp.from_amendment_op(
        parent_op,
        muutos_ir=source_payload,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="76",
        target_chapter="5",
        target_address=LegalAddress(path=target),
        op_source=source,
        payload_completeness=completeness,
    )
    parent_receipt = WriteReceipt(
        op_id=parent_op.op_id,
        helper="fi.apply.resolved_op_write",
        action="replace",
        bound_target_path=target,
        landed_primary_path=target,
        replaced_paths=(target,),
        pre_hashes={receipt_address_string(target): structural_subtree_hash(old)},
        post_hashes={receipt_address_string(target): structural_subtree_hash(landed)},
        divergence_kind=DivergenceKind.EXACT_MATCH,
    )
    parent_evidence = AppliedGroupMemberEvidence(
        rop=parent_rop,
        disposition="APPLIED",
        boundary_account=_CLEAR_BOUNDARY,
        write_receipt=parent_receipt,
        write_audit=ObservedWriteAudit(
            op_id=parent_op.op_id,
            observed_changed_paths=(target,),
            receipt_declared_paths=(target,),
            undeclared_paths=(),
            unobserved_declared_paths=(),
            matched_rule_ids=(),
            audit_status="clean",
        ),
        path_states=(AppliedPathState(target, old, landed),),
        exact_target_state=AppliedPathState(target, old, landed),
        apply_sequence=1,
        full_tree_before=before_tree,
        full_tree_after=after_tree,
    )

    heading_op = AmendmentOp(
        op_id="fragmentary-section-heading-noop",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="76",
        target_chapter="5",
        target_special="otsikko",
        source_statute=source.statute_id,
    )
    heading_op.lo = LegalOperation(
        op_id=heading_op.op_id,
        sequence=2,
        action=StructuralAction.HEADING_REPLACE,
        target=LegalAddress(path=target, special=FacetKind.HEADING),
        payload=None,
        source=source,
        parse_witness=ParseWitness(rule_id="fi.fragmentary_heading"),
        witness_rule_id="fi.fragmentary_heading",
    )
    heading_rop = ResolvedOp.from_amendment_op(
        heading_op,
        muutos_ir=source_payload,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="76",
        target_chapter="5",
        target_address=LegalAddress(path=target, special=FacetKind.HEADING),
        op_source=source,
        payload_completeness=completeness,
    )
    heading_evidence = AppliedGroupMemberEvidence(
        rop=heading_rop,
        disposition="NO_APPLY_PASS",
        write_receipt=None,
        write_audit=None,
        boundary_account=_CLEAR_BOUNDARY,
        apply_sequence=2,
        full_tree_before=after_tree,
        full_tree_after=after_tree,
    )

    rows: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []
    owned = emit_landed_exact_timeline_ops(
        [parent_rop, heading_rop],
        (parent_evidence, heading_evidence),
        rows,
        source.statute_id,
        "Amendment",
        None,
        dt.date(2023, 2, 23),
        pathologies,
    )
    assert owned == {parent_op.op_id, heading_op.op_id}
    assert len(rows) == 1
    assert rows[0].target.path == target
    assert rows[0].payload == landed
    assert FI_FRAGMENTARY_SECTION_SHELL_PROJECTION_RULE_ID in rows[0].provenance_tags
    assert FI_FRAGMENTARY_SECTION_FACET_NOOP_ACCOUNT_RULE_ID in rows[0].provenance_tags
    assert pathologies == []

    forged_after = _body(
        IRNode(
            kind=IRNodeKind.CHAPTER,
            label="5",
            children=(
                dc_replace(
                    landed,
                    children=(*landed.children[:-1], _subsection("2", _content("forged tail"))),
                ),
            ),
        )
    )
    forged_section = forged_after.children[0].children[0]
    forged_parent_evidence = dc_replace(
        parent_evidence,
        write_receipt=dc_replace(
            parent_receipt,
            post_hashes={
                receipt_address_string(target): structural_subtree_hash(
                    forged_section
                )
            },
        ),
        full_tree_after=forged_after,
        path_states=(AppliedPathState(target, old, forged_section),),
        exact_target_state=AppliedPathState(target, old, forged_section),
    )
    forged_rows: list[LegalOperation] = []
    forged_pathologies: list[SourcePathology] = []
    assert emit_landed_exact_timeline_ops(
        [parent_rop, heading_rop],
        (forged_parent_evidence, heading_evidence),
        forged_rows,
        source.statute_id,
        "Amendment",
        None,
        dt.date(2023, 2, 23),
        forged_pathologies,
    ) == {parent_op.op_id, heading_op.op_id}
    assert forged_rows == []
    assert [
        pathology.detail["reason_code"] for pathology in forged_pathologies
    ] == [
        "landed_exact_payload_not_canonical_source",
        "landed_exact_member_write_proof_missing",
    ]


def test_exact_export_proves_fragmentary_section_tombstone_tail() -> None:
    """A typed descendant repeal may leave a carried tombstone tail.

    The section shell owns only its leading subsection.  A preceding typed
    repeal has already converted the omitted trailing subsection into a
    placeholder, which the shell carries unchanged.  The proof may admit that
    tail only from the exact before/after snapshots; a newly fabricated
    placeholder is still rejected.
    """

    target = (("chapter", "6"), ("section", "52"))
    tombstone = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="2",
        attrs={"lawvm_repeal_placeholder": "1"},
    )
    source_payload = _section(
        "52",
        IRNode(kind=IRNodeKind.NUM, text="52 §"),
        IRNode(kind=IRNodeKind.HEADING, text="heading"),
        _subsection("1", _content("new leading body")),
    )
    landed = _section(
        "52",
        IRNode(kind=IRNodeKind.NUM, text="52 §"),
        IRNode(kind=IRNodeKind.HEADING, text="heading"),
        _subsection("1", _content("new leading body")),
        tombstone,
    )
    old = _section(
        "52",
        IRNode(kind=IRNodeKind.NUM, text="52 §"),
        IRNode(kind=IRNodeKind.HEADING, text="heading"),
        _subsection("1", _content("old leading body")),
        tombstone,
    )
    before_tree = _body(
        IRNode(kind=IRNodeKind.CHAPTER, label="6", children=(old,))
    )
    after_tree = _body(IRNode(kind=IRNodeKind.CHAPTER, label="6", children=(landed,)))
    source = OperationSource(
        statute_id="2019/169",
        effective="2019-12-21",
        raw_text="typed section shell",
    )
    completeness = PayloadCompletenessWitness(
        kind="fragmentary",
        reasons=("same_group_descendant_scoped_single_subsection_shell",),
        tail_policy="preserve_unstated_tail",
    )
    op = AmendmentOp(
        op_id="fragmentary-tombstone-parent",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="52",
        target_chapter="6",
        source_statute=source.statute_id,
    )
    op.lo = LegalOperation(
        op_id=op.op_id,
        sequence=10,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=target),
        payload=None,
        source=source,
        parse_witness=ParseWitness(rule_id="fi.fragmentary_section_shell"),
        witness_rule_id="fi.fragmentary_section_shell",
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=source_payload,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="52",
        target_chapter="6",
        target_address=LegalAddress(path=target),
        op_source=source,
        payload_completeness=completeness,
    )
    receipt = WriteReceipt(
        op_id=op.op_id,
        helper="fi.apply.resolved_op_write",
        action="replace",
        bound_target_path=target,
        landed_primary_path=target,
        replaced_paths=(target,),
        pre_hashes={receipt_address_string(target): structural_subtree_hash(old)},
        post_hashes={receipt_address_string(target): structural_subtree_hash(landed)},
        divergence_kind=DivergenceKind.EXACT_MATCH,
    )
    evidence = AppliedGroupMemberEvidence(
        rop=rop,
        disposition="APPLIED",
        boundary_account=_CLEAR_BOUNDARY,
        write_receipt=receipt,
        write_audit=ObservedWriteAudit(
            op_id=op.op_id,
            observed_changed_paths=(target,),
            receipt_declared_paths=(target,),
            undeclared_paths=(),
            unobserved_declared_paths=(),
            matched_rule_ids=(),
            audit_status="clean",
        ),
        path_states=(AppliedPathState(target, old, landed),),
        exact_target_state=AppliedPathState(target, old, landed),
        apply_sequence=10,
        full_tree_before=before_tree,
        full_tree_after=after_tree,
    )

    rows: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []
    owned = emit_landed_exact_timeline_ops(
        [rop],
        (evidence,),
        rows,
        source.statute_id,
        "Amendment",
        None,
        dt.date(2019, 12, 21),
        pathologies,
    )
    assert owned == {op.op_id}
    assert len(rows) == 1
    assert rows[0].payload == landed
    assert FI_FRAGMENTARY_SECTION_SHELL_PROJECTION_RULE_ID in rows[0].provenance_tags
    assert pathologies == []

    fabricated = dc_replace(
        landed,
        children=(
            *landed.children[:-1],
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="2",
                attrs={"lawvm_repeal_placeholder": "1"},
            ),
        ),
    )
    fabricated_before = dc_replace(
        old,
        children=(
            *old.children[:-1],
            _subsection("2", _content("not yet repealed")),
        ),
    )
    fabricated_tree = _body(
        IRNode(kind=IRNodeKind.CHAPTER, label="6", children=(fabricated,))
    )
    fabricated_before_tree = _body(
        IRNode(kind=IRNodeKind.CHAPTER, label="6", children=(fabricated_before,))
    )
    fabricated_evidence = dc_replace(
        evidence,
        full_tree_before=fabricated_before_tree,
        full_tree_after=fabricated_tree,
        path_states=(AppliedPathState(target, fabricated_before, fabricated),),
        exact_target_state=AppliedPathState(target, fabricated_before, fabricated),
        write_receipt=dc_replace(
            receipt,
            pre_hashes={receipt_address_string(target): structural_subtree_hash(fabricated_before)},
            post_hashes={receipt_address_string(target): structural_subtree_hash(fabricated)},
        ),
    )
    rejected_rows: list[LegalOperation] = []
    rejected_pathologies: list[SourcePathology] = []
    rejected_owned = emit_landed_exact_timeline_ops(
        [rop],
        (fabricated_evidence,),
        rejected_rows,
        source.statute_id,
        "Amendment",
        None,
        dt.date(2019, 12, 21),
        rejected_pathologies,
    )
    assert rejected_owned == {op.op_id}
    assert rejected_rows == []
    assert rejected_pathologies[0].detail["reason_code"] == (
        "landed_exact_payload_not_canonical_source"
    )


def test_exact_export_fragmentary_section_shell_requires_full_preserved_tail() -> None:
    """A fragmentary shell carries the whole prestate suffix after its source.

    Prestate subsections 1, 2, and 3 with a source replacement of subsection 1
    prove only ``new 1 + old 2 + old 3``.  Dropping the middle child, or
    dropping the preserved tail because the landed children equal the source,
    is not that section.  An empty suffix still proves when the landed
    section is the source and the source has a subsection.
    """

    target = (("chapter", "4"), ("section", "12"))
    source = OperationSource(
        statute_id="2099/fragmentary-tail",
        effective="2099-04-01",
        raw_text="12 § muutetaan osittain",
    )
    completeness = PayloadCompletenessWitness(
        kind="fragmentary",
        reasons=("same_group_descendant_scoped_single_subsection_shell",),
        tail_policy="preserve_unstated_tail",
    )
    source_payload = _section(
        "12",
        IRNode(kind=IRNodeKind.NUM, text="12 §"),
        IRNode(kind=IRNodeKind.HEADING, text="heading"),
        _subsection("1", _content("new 1")),
    )

    def section_with(*subsections: IRNode) -> IRNode:
        return _section(
            "12",
            IRNode(kind=IRNodeKind.NUM, text="12 §"),
            IRNode(kind=IRNodeKind.HEADING, text="heading"),
            *subsections,
        )

    def emit(
        before_section: IRNode,
        landed: IRNode,
    ) -> tuple[list[LegalOperation], list[SourcePathology], frozenset[str]]:
        before_tree = _body(
            IRNode(kind=IRNodeKind.CHAPTER, label="4", children=(before_section,))
        )
        after_tree = _body(
            IRNode(kind=IRNodeKind.CHAPTER, label="4", children=(landed,))
        )
        op = AmendmentOp(
            op_id="fragmentary-full-tail",
            op_type=OpType.REPLACE,
            target_unit_kind="section",
            target_section="12",
            target_chapter="4",
            source_statute=source.statute_id,
        )
        op.lo = LegalOperation(
            op_id=op.op_id,
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=target),
            payload=None,
            source=source,
            parse_witness=ParseWitness(rule_id="fi.fragmentary_section_shell"),
            witness_rule_id="fi.fragmentary_section_shell",
        )
        rop = ResolvedOp.from_amendment_op(
            op,
            muutos_ir=source_payload,
            cross_ir=None,
            target_unit_kind="section",
            target_norm="12",
            target_chapter="4",
            target_address=LegalAddress(path=target),
            op_source=source,
            payload_completeness=completeness,
        )
        receipt = WriteReceipt(
            op_id=op.op_id,
            helper="fi.apply.resolved_op_write",
            action="replace",
            bound_target_path=target,
            landed_primary_path=target,
            replaced_paths=(target,),
            pre_hashes={
                receipt_address_string(target): structural_subtree_hash(before_section)
            },
            post_hashes={
                receipt_address_string(target): structural_subtree_hash(landed)
            },
            divergence_kind=DivergenceKind.EXACT_MATCH,
        )
        evidence = AppliedGroupMemberEvidence(
            rop=rop,
            disposition="APPLIED",
            boundary_account=_CLEAR_BOUNDARY,
            write_receipt=receipt,
            write_audit=ObservedWriteAudit(
                op_id=op.op_id,
                observed_changed_paths=(target,),
                receipt_declared_paths=(target,),
                undeclared_paths=(),
                unobserved_declared_paths=(),
                matched_rule_ids=(),
                audit_status="clean",
            ),
            path_states=(AppliedPathState(target, before_section, landed),),
            exact_target_state=AppliedPathState(target, before_section, landed),
            apply_sequence=1,
            full_tree_before=before_tree,
            full_tree_after=after_tree,
        )
        rows: list[LegalOperation] = []
        pathologies: list[SourcePathology] = []
        owned = emit_landed_exact_timeline_ops(
            [rop],
            (evidence,),
            rows,
            source.statute_id,
            "Amendment",
            None,
            dt.date(2099, 4, 1),
            pathologies,
        )
        return rows, pathologies, owned

    before = section_with(
        _subsection("1", _content("old 1")),
        _subsection("2", _content("old 2")),
        _subsection("3", _content("old 3")),
    )
    full_tail = section_with(
        _subsection("1", _content("new 1")),
        _subsection("2", _content("old 2")),
        _subsection("3", _content("old 3")),
    )
    expected_full_tail = section_with(
        _subsection("1", _content("new 1")),
        _subsection("2", _content("old 2")),
        _subsection("3", _content("old 3")),
    )
    rows, pathologies, owned = emit(before, full_tail)
    assert owned == {"fragmentary-full-tail"}
    assert pathologies == []
    assert len(rows) == 1
    assert rows[0].target.path == target
    assert rows[0].payload == expected_full_tail
    assert rows[0].payload != source_payload
    assert FI_FRAGMENTARY_SECTION_SHELL_PROJECTION_RULE_ID in rows[0].provenance_tags

    empty_before = section_with(_subsection("1", _content("old 1")))
    empty_landed = section_with(_subsection("1", _content("new 1")))
    expected_empty = section_with(_subsection("1", _content("new 1")))
    rows, pathologies, owned = emit(empty_before, empty_landed)
    assert owned == {"fragmentary-full-tail"}
    assert pathologies == []
    assert len(rows) == 1
    assert rows[0].payload == expected_empty
    assert FI_FRAGMENTARY_SECTION_SHELL_PROJECTION_RULE_ID in rows[0].provenance_tags

    rejected = (
        section_with(
            _subsection("1", _content("new 1")),
            _subsection("3", _content("old 3")),
        ),
        section_with(_subsection("1", _content("new 1"))),
        section_with(
            _subsection("1", _content("new 1")),
            _subsection("3", _content("old 3")),
            _subsection("2", _content("old 2")),
        ),
        section_with(
            _subsection("1", _content("new 1")),
            _subsection("2", _content("changed 2")),
            _subsection("3", _content("old 3")),
        ),
        section_with(
            _subsection("1", _content("new 1")),
            _subsection("2", _content("old 2")),
            _subsection("3", _content("invented 3")),
        ),
    )
    for landed in rejected:
        rows, pathologies, owned = emit(before, landed)
        assert owned == {"fragmentary-full-tail"}
        assert rows == []
        assert [
            pathology.detail["reason_code"] for pathology in pathologies
        ] == ["landed_exact_payload_not_canonical_source"]


def test_fragmentary_shell_keeps_subsection_omitted_by_a_new_heading() -> None:
    """A new heading does not consume the next prestate subsection.

    Prestate is NUM, old subsection 1, old subsection 2.  The source is
    NUM, a new HEADING, and new subsection 1.  Equal child counts would
    keep an empty suffix and drop subsection 2.  The frame is the prestate
    occurrences outside the source identities.  The emitted payload keeps
    old subsection 2.  This test does not select snapshot ownership.
    """

    target = (("chapter", "4"), ("section", "12"))
    source = OperationSource(
        statute_id="2099/fragmentary-heading",
        effective="2099-04-01",
        raw_text="12 § muutetaan osittain",
    )
    completeness = PayloadCompletenessWitness(
        kind="fragmentary",
        reasons=("same_group_descendant_scoped_single_subsection_shell",),
        tail_policy="preserve_unstated_tail",
    )
    source_payload = _section(
        "12",
        IRNode(kind=IRNodeKind.NUM, text="12 §"),
        IRNode(kind=IRNodeKind.HEADING, text="new heading"),
        _subsection("1", _content("new 1")),
    )
    before = _section(
        "12",
        IRNode(kind=IRNodeKind.NUM, text="12 §"),
        _subsection("1", _content("old 1")),
        _subsection("2", _content("old 2")),
    )
    kept = _section(
        "12",
        IRNode(kind=IRNodeKind.NUM, text="12 §"),
        IRNode(kind=IRNodeKind.HEADING, text="new heading"),
        _subsection("1", _content("new 1")),
        _subsection("2", _content("old 2")),
    )
    dropped = _section(
        "12",
        IRNode(kind=IRNodeKind.NUM, text="12 §"),
        IRNode(kind=IRNodeKind.HEADING, text="new heading"),
        _subsection("1", _content("new 1")),
    )

    def emit(landed: IRNode) -> tuple[list[LegalOperation], list[SourcePathology], frozenset[str]]:
        before_tree = _body(
            IRNode(kind=IRNodeKind.CHAPTER, label="4", children=(before,))
        )
        after_tree = _body(
            IRNode(kind=IRNodeKind.CHAPTER, label="4", children=(landed,))
        )
        op = AmendmentOp(
            op_id="fragmentary-heading-frame",
            op_type=OpType.REPLACE,
            target_unit_kind="section",
            target_section="12",
            target_chapter="4",
            source_statute=source.statute_id,
        )
        op.lo = LegalOperation(
            op_id=op.op_id,
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=target),
            payload=None,
            source=source,
            parse_witness=ParseWitness(rule_id="fi.fragmentary_section_shell"),
            witness_rule_id="fi.fragmentary_section_shell",
        )
        rop = ResolvedOp.from_amendment_op(
            op,
            muutos_ir=source_payload,
            cross_ir=None,
            target_unit_kind="section",
            target_norm="12",
            target_chapter="4",
            target_address=LegalAddress(path=target),
            op_source=source,
            payload_completeness=completeness,
        )
        receipt = WriteReceipt(
            op_id=op.op_id,
            helper="fi.apply.resolved_op_write",
            action="replace",
            bound_target_path=target,
            landed_primary_path=target,
            replaced_paths=(target,),
            pre_hashes={
                receipt_address_string(target): structural_subtree_hash(before)
            },
            post_hashes={
                receipt_address_string(target): structural_subtree_hash(landed)
            },
            divergence_kind=DivergenceKind.EXACT_MATCH,
        )
        evidence = AppliedGroupMemberEvidence(
            rop=rop,
            disposition="APPLIED",
            boundary_account=_CLEAR_BOUNDARY,
            write_receipt=receipt,
            write_audit=ObservedWriteAudit(
                op_id=op.op_id,
                observed_changed_paths=(target,),
                receipt_declared_paths=(target,),
                undeclared_paths=(),
                unobserved_declared_paths=(),
                matched_rule_ids=(),
                audit_status="clean",
            ),
            path_states=(AppliedPathState(target, before, landed),),
            exact_target_state=AppliedPathState(target, before, landed),
            apply_sequence=1,
            full_tree_before=before_tree,
            full_tree_after=after_tree,
        )
        rows: list[LegalOperation] = []
        pathologies: list[SourcePathology] = []
        owned = emit_landed_exact_timeline_ops(
            [rop],
            (evidence,),
            rows,
            source.statute_id,
            "Amendment",
            None,
            dt.date(2099, 4, 1),
            pathologies,
        )
        return rows, pathologies, owned

    rows, pathologies, owned = emit(kept)
    assert owned == {"fragmentary-heading-frame"}
    assert pathologies == []
    assert len(rows) == 1
    assert rows[0].payload == kept
    assert rows[0].payload is not None
    assert rows[0].payload != source_payload
    assert "old 2" in irnode_to_text(rows[0].payload)
    assert "new 1" in irnode_to_text(rows[0].payload)
    assert FI_FRAGMENTARY_SECTION_SHELL_PROJECTION_RULE_ID in rows[0].provenance_tags

    dropped_rows, dropped_pathologies, dropped_owned = emit(dropped)
    assert dropped_owned == {"fragmentary-heading-frame"}
    assert dropped_rows == []
    assert [
        pathology.detail["reason_code"] for pathology in dropped_pathologies
    ] == ["landed_exact_payload_not_canonical_source"]


def test_fragmentary_shell_keeps_an_earlier_unwritten_subsection_in_place() -> None:
    """An unwritten earlier subsection stays before the written sibling.

    Prestate is NUM, subsections 1, 2, and 3.  The source writes subsection
    2 and adds a heading.  Apply's tail merge lands old 1, new 2, old 3.
    Gluing the preserved children after the source block would move old 1
    behind new 2.  That reordered landing is not the shell projection.
    """

    target = (("chapter", "4"), ("section", "12"))
    source = OperationSource(
        statute_id="2099/fragmentary-order",
        effective="2099-04-01",
        raw_text="12 §:n 2 momentti muutetaan",
    )
    completeness = PayloadCompletenessWitness(
        kind="fragmentary",
        reasons=("same_group_descendant_scoped_single_subsection_shell",),
        tail_policy="preserve_unstated_tail",
    )
    source_payload = _section(
        "12",
        IRNode(kind=IRNodeKind.NUM, text="12 §"),
        IRNode(kind=IRNodeKind.HEADING, text="new"),
        _subsection("2", _content("new 2")),
    )
    before = _section(
        "12",
        IRNode(kind=IRNodeKind.NUM, text="12 §"),
        _subsection("1", _content("old 1")),
        _subsection("2", _content("old 2")),
        _subsection("3", _content("old 3")),
    )
    in_place = _section(
        "12",
        IRNode(kind=IRNodeKind.NUM, text="12 §"),
        IRNode(kind=IRNodeKind.HEADING, text="new"),
        _subsection("1", _content("old 1")),
        _subsection("2", _content("new 2")),
        _subsection("3", _content("old 3")),
    )
    reordered = _section(
        "12",
        IRNode(kind=IRNodeKind.NUM, text="12 §"),
        IRNode(kind=IRNodeKind.HEADING, text="new"),
        _subsection("2", _content("new 2")),
        _subsection("1", _content("old 1")),
        _subsection("3", _content("old 3")),
    )
    tombstone = dc_replace(
        _subsection("1", _content("old 1")),
        attrs={"lawvm_repeal_placeholder": "1"},
    )
    before_tombstone = _section(
        "12",
        IRNode(kind=IRNodeKind.NUM, text="12 §"),
        tombstone,
        _subsection("2", _content("old 2")),
        _subsection("3", _content("old 3")),
    )
    in_place_tombstone = _section(
        "12",
        IRNode(kind=IRNodeKind.NUM, text="12 §"),
        IRNode(kind=IRNodeKind.HEADING, text="new"),
        tombstone,
        _subsection("2", _content("new 2")),
        _subsection("3", _content("old 3")),
    )
    moved_tombstone = _section(
        "12",
        IRNode(kind=IRNodeKind.NUM, text="12 §"),
        IRNode(kind=IRNodeKind.HEADING, text="new"),
        _subsection("2", _content("new 2")),
        tombstone,
        _subsection("3", _content("old 3")),
    )

    def emit(
        landed: IRNode,
        *,
        prestate: IRNode = before,
    ) -> tuple[list[LegalOperation], list[SourcePathology], frozenset[str]]:
        before_tree = _body(
            IRNode(kind=IRNodeKind.CHAPTER, label="4", children=(prestate,))
        )
        after_tree = _body(
            IRNode(kind=IRNodeKind.CHAPTER, label="4", children=(landed,))
        )
        op = AmendmentOp(
            op_id="fragmentary-order-frame",
            op_type=OpType.REPLACE,
            target_unit_kind="section",
            target_section="12",
            target_chapter="4",
            source_statute=source.statute_id,
        )
        op.lo = LegalOperation(
            op_id=op.op_id,
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=target),
            payload=None,
            source=source,
            parse_witness=ParseWitness(rule_id="fi.fragmentary_section_shell"),
            witness_rule_id="fi.fragmentary_section_shell",
        )
        rop = ResolvedOp.from_amendment_op(
            op,
            muutos_ir=source_payload,
            cross_ir=None,
            target_unit_kind="section",
            target_norm="12",
            target_chapter="4",
            target_address=LegalAddress(path=target),
            op_source=source,
            payload_completeness=completeness,
        )
        receipt = WriteReceipt(
            op_id=op.op_id,
            helper="fi.apply.resolved_op_write",
            action="replace",
            bound_target_path=target,
            landed_primary_path=target,
            replaced_paths=(target,),
            pre_hashes={
                receipt_address_string(target): structural_subtree_hash(prestate)
            },
            post_hashes={
                receipt_address_string(target): structural_subtree_hash(landed)
            },
            divergence_kind=DivergenceKind.EXACT_MATCH,
        )
        evidence = AppliedGroupMemberEvidence(
            rop=rop,
            disposition="APPLIED",
            boundary_account=_CLEAR_BOUNDARY,
            write_receipt=receipt,
            write_audit=ObservedWriteAudit(
                op_id=op.op_id,
                observed_changed_paths=(target,),
                receipt_declared_paths=(target,),
                undeclared_paths=(),
                unobserved_declared_paths=(),
                matched_rule_ids=(),
                audit_status="clean",
            ),
            path_states=(AppliedPathState(target, prestate, landed),),
            exact_target_state=AppliedPathState(target, prestate, landed),
            apply_sequence=1,
            full_tree_before=before_tree,
            full_tree_after=after_tree,
        )
        rows: list[LegalOperation] = []
        pathologies: list[SourcePathology] = []
        owned = emit_landed_exact_timeline_ops(
            [rop],
            (evidence,),
            rows,
            source.statute_id,
            "Amendment",
            None,
            dt.date(2099, 4, 1),
            pathologies,
        )
        return rows, pathologies, owned

    rows, pathologies, owned = emit(in_place)
    assert owned == {"fragmentary-order-frame"}
    assert pathologies == []
    assert len(rows) == 1
    assert rows[0].payload == in_place
    assert FI_FRAGMENTARY_SECTION_SHELL_PROJECTION_RULE_ID in rows[0].provenance_tags

    moved_rows, moved_pathologies, moved_owned = emit(reordered)
    assert moved_owned == {"fragmentary-order-frame"}
    assert moved_rows == []
    assert [
        pathology.detail["reason_code"] for pathology in moved_pathologies
    ] == ["landed_exact_payload_not_canonical_source"]

    tombstone_rows, tombstone_pathologies, tombstone_owned = emit(
        in_place_tombstone,
        prestate=before_tombstone,
    )
    assert tombstone_owned == {"fragmentary-order-frame"}
    assert tombstone_pathologies == []
    assert len(tombstone_rows) == 1
    assert tombstone_rows[0].payload == in_place_tombstone

    moved_tombstone_rows, moved_tombstone_pathologies, _moved_tombstone_owned = emit(
        moved_tombstone,
        prestate=before_tombstone,
    )
    assert moved_tombstone_rows == []
    assert [
        pathology.detail["reason_code"] for pathology in moved_tombstone_pathologies
    ] == ["landed_exact_payload_not_canonical_source"]


def test_fragmentary_shell_does_not_keep_a_tail_apply_drops() -> None:
    """A source that is not a shorter subsection list does not carry a tail.

    Apply returns that source unchanged, including when the source
    subsection is a new label.  The export must prove that landing and
    must not prove a payload that keeps the omitted subsection.
    """

    target = (("chapter", "4"), ("section", "12"))
    source = OperationSource(
        statute_id="2099/fragmentary-drop",
        effective="2099-04-01",
        raw_text="12 §:n 1 momentti",
    )
    completeness = PayloadCompletenessWitness(
        kind="fragmentary",
        reasons=("same_group_descendant_scoped_single_subsection_shell",),
        tail_policy="preserve_unstated_tail",
    )
    source_payload = _section(
        "12",
        IRNode(kind=IRNodeKind.NUM, text="12 §"),
        IRNode(kind=IRNodeKind.HEADING, text="same"),
        _subsection("1", _content("new 1")),
    )
    before = _section(
        "12",
        IRNode(kind=IRNodeKind.NUM, text="12 §"),
        IRNode(kind=IRNodeKind.HEADING, text="same"),
        _subsection("2", _content("old 2")),
    )
    dropped = source_payload
    retained = _section(
        "12",
        IRNode(kind=IRNodeKind.NUM, text="12 §"),
        IRNode(kind=IRNodeKind.HEADING, text="same"),
        _subsection("2", _content("old 2")),
        _subsection("1", _content("new 1")),
    )

    def emit(landed: IRNode) -> tuple[list[LegalOperation], list[SourcePathology], frozenset[str]]:
        before_tree = _body(
            IRNode(kind=IRNodeKind.CHAPTER, label="4", children=(before,))
        )
        after_tree = _body(
            IRNode(kind=IRNodeKind.CHAPTER, label="4", children=(landed,))
        )
        op = AmendmentOp(
            op_id="fragmentary-drop-frame",
            op_type=OpType.REPLACE,
            target_unit_kind="section",
            target_section="12",
            target_chapter="4",
            source_statute=source.statute_id,
        )
        op.lo = LegalOperation(
            op_id=op.op_id,
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=target),
            payload=None,
            source=source,
            parse_witness=ParseWitness(rule_id="fi.fragmentary_section_shell"),
            witness_rule_id="fi.fragmentary_section_shell",
        )
        rop = ResolvedOp.from_amendment_op(
            op,
            muutos_ir=source_payload,
            cross_ir=None,
            target_unit_kind="section",
            target_norm="12",
            target_chapter="4",
            target_address=LegalAddress(path=target),
            op_source=source,
            payload_completeness=completeness,
        )
        receipt = WriteReceipt(
            op_id=op.op_id,
            helper="fi.apply.resolved_op_write",
            action="replace",
            bound_target_path=target,
            landed_primary_path=target,
            replaced_paths=(target,),
            pre_hashes={
                receipt_address_string(target): structural_subtree_hash(before)
            },
            post_hashes={
                receipt_address_string(target): structural_subtree_hash(landed)
            },
            divergence_kind=DivergenceKind.EXACT_MATCH,
        )
        evidence = AppliedGroupMemberEvidence(
            rop=rop,
            disposition="APPLIED",
            boundary_account=_CLEAR_BOUNDARY,
            write_receipt=receipt,
            write_audit=ObservedWriteAudit(
                op_id=op.op_id,
                observed_changed_paths=(target,),
                receipt_declared_paths=(target,),
                undeclared_paths=(),
                unobserved_declared_paths=(),
                matched_rule_ids=(),
                audit_status="clean",
            ),
            path_states=(AppliedPathState(target, before, landed),),
            exact_target_state=AppliedPathState(target, before, landed),
            apply_sequence=1,
            full_tree_before=before_tree,
            full_tree_after=after_tree,
        )
        rows: list[LegalOperation] = []
        pathologies: list[SourcePathology] = []
        owned = emit_landed_exact_timeline_ops(
            [rop],
            (evidence,),
            rows,
            source.statute_id,
            "Amendment",
            None,
            dt.date(2099, 4, 1),
            pathologies,
        )
        return rows, pathologies, owned

    rows, pathologies, owned = emit(dropped)
    assert owned == {"fragmentary-drop-frame"}
    assert pathologies == []
    assert len(rows) == 1
    assert rows[0].payload == dropped
    assert rows[0].payload is not None
    assert "old 2" not in irnode_to_text(rows[0].payload)
    assert FI_FRAGMENTARY_SECTION_SHELL_PROJECTION_RULE_ID in rows[0].provenance_tags

    kept_rows, kept_pathologies, kept_owned = emit(retained)
    assert kept_owned == {"fragmentary-drop-frame"}
    assert kept_rows == []
    assert [
        pathology.detail["reason_code"] for pathology in kept_pathologies
    ] == ["landed_exact_payload_not_canonical_source"]


def test_landed_recovery_export_preserves_exact_repeal_action() -> None:
    target = (("chapter", "3"), ("section", "27a"))
    before = _section("27a", _subsection("1", _content("old text")))
    source = OperationSource(
        statute_id="2005/937",
        effective="2006-01-01",
        raw_text="kumotaan 27 a §",
    )
    op = AmendmentOp(
        op_id="vts-repeal-27a",
        op_type=OpType.REPEAL,
        target_unit_kind="section",
        target_section="27a",
        source_statute="2005/937",
    )
    op.lo = LegalOperation(
        op_id=op.op_id,
        sequence=0,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=(("section", "27a"),)),
        source=source,
        parse_witness=ParseWitness(rule_id="fi.test.vts_repeal"),
        witness_rule_id="fi.test.vts_repeal",
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="27a",
        target_chapter=None,
        target_address=LegalAddress(path=(("section", "27a"),)),
        op_source=source,
    )
    rule = SectionPathResolutionReason.LIVE_UNIQUE_GLOBAL_FALLBACK.value
    receipt = WriteReceipt(
        op_id=op.op_id,
        helper="test_landed_recovery_repeal",
        action="repeal",
        bound_target_path=target,
        landed_primary_path=target,
        consumed_paths=(target,),
        recovery_rule_ids=(rule,),
        pre_hashes={
            receipt_address_string(target): structural_subtree_hash(before)
        },
        post_hashes={receipt_address_string(target): ""},
        divergence_kind=DivergenceKind.EXACT_MATCH,
    )
    audit = ObservedWriteAudit(
        op_id=op.op_id,
        observed_changed_paths=(target,),
        receipt_declared_paths=(target,),
        undeclared_paths=(),
        unobserved_declared_paths=(),
        audit_status="clean",
    )
    evidence = AppliedGroupMemberEvidence(
        rop=rop,
        disposition="APPLIED",
        boundary_account=_CLEAR_BOUNDARY,
        write_receipt=receipt,
        write_audit=audit,
        path_states=(AppliedPathState(target, before, None),),
    )
    emitted: list[LegalOperation] = []

    assert emit_landed_recovery_timeline_ops(
        [rop],
        (evidence,),
        emitted,
        "2005/937",
        "Amendment",
        None,
        dt.date(2006, 1, 1),
        [],
    ) == frozenset({op.op_id})
    assert len(emitted) == 1
    assert emitted[0].action is StructuralAction.REPEAL
    assert emitted[0].target.path == target
    assert emitted[0].payload is None
    assert emitted[0].witness_rule_id == rule

    invalid_evidence = dc_replace(
        evidence,
        path_states=(AppliedPathState(target, before, before),),
    )
    invalid_rows: list[LegalOperation] = []
    pathologies = []
    assert emit_landed_recovery_timeline_ops(
        [rop],
        (invalid_evidence,),
        invalid_rows,
        "2005/937",
        "Amendment",
        None,
        dt.date(2006, 1, 1),
        pathologies,
    )
    assert invalid_rows == []
    assert pathologies[0].detail["reason_code"] == (
        "landed_recovery_landed_write_post_hash_mismatch"
    )


def test_scope_fallback_item_export_uses_canonical_leaf_payload() -> None:
    """A scoped fallback proves the authored item, not its subsection shell."""

    target = (
        ("section", "35"),
        ("subsection", "1"),
        ("paragraph", "12"),
    )
    before = _item("12", "old")
    after = _item("12", "new")
    source = OperationSource(
        statute_id="2099/35",
        effective="2099-01-01",
        raw_text="35 §:n 1 momentin 12 kohta muutetaan",
    )
    op = AmendmentOp(
        op_id="scope-fallback-item",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="35",
        target_chapter="7",
        target_paragraph=1,
        target_item="12",
        scope_confidence=ScopeConfidence(
            tag="chapter_scope_carry_forward",
            source=ScopeResolutionSource.CARRY_FORWARD,
            confidence=ScopeResolutionConfidence.INFERRED,
            resolved_chapter="7",
        ),
        source_statute=source.statute_id,
    )
    op.lo = LegalOperation(
        op_id=op.op_id,
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(
                ("chapter", "7"),
                ("section", "35"),
                ("subsection", "1"),
                ("item", "12"),
            )
        ),
        source=source,
        parse_witness=ParseWitness(rule_id="fi.section_ref"),
        witness_rule_id="fi.section_ref",
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=_section("35", _subsection("1", after)),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="35",
        target_chapter="7",
        target_address=op.lo.target,
        op_source=source,
    )
    rop = dc_replace(rop, amend_sub_ir=_subsection("1", after))
    fallback_rule = SectionPathResolutionReason.LIVE_UNIQUE_GLOBAL_FALLBACK.value
    receipt = WriteReceipt(
        op_id=op.op_id,
        helper="fi.apply.resolved_op_write",
        action="replace",
        bound_target_path=target,
        landed_primary_path=target,
        replaced_paths=(target,),
        recovery_rule_ids=(fallback_rule,),
        pre_hashes={receipt_address_string(target): structural_subtree_hash(before)},
        post_hashes={receipt_address_string(target): structural_subtree_hash(after)},
        divergence_kind=DivergenceKind.EXACT_MATCH,
    )
    evidence = AppliedGroupMemberEvidence(
        rop=rop,
        disposition="APPLIED",
        boundary_account=_CLEAR_BOUNDARY,
        write_receipt=receipt,
        write_audit=ObservedWriteAudit(
            op_id=op.op_id,
            observed_changed_paths=(target,),
            receipt_declared_paths=(target,),
            undeclared_paths=(),
            unobserved_declared_paths=(),
            audit_status="clean",
        ),
        path_states=(AppliedPathState(target, before, after),),
        exact_target_state=AppliedPathState(target, before, after),
    )

    assert _exact_export_evidence_failure_reason(
        rop,
        target_path=target,
        matching_evidence=(evidence,),
        source=source,
        amendment_id=source.statute_id,
        path_hint=(("section", "35"),),
    ) is None

    forged = _item("12", "forged")
    hostile = dc_replace(
        evidence,
        write_receipt=dc_replace(
            receipt,
            post_hashes={
                receipt_address_string(target): structural_subtree_hash(forged)
            },
        ),
        exact_target_state=AppliedPathState(target, before, forged),
        path_states=(AppliedPathState(target, before, forged),),
    )
    assert _exact_export_evidence_failure_reason(
        rop,
        target_path=target,
        matching_evidence=(hostile,),
        source=source,
        amendment_id=source.statute_id,
        path_hint=(("section", "35"),),
    ) == "exact_scope_fallback_payload_not_canonical"


def test_landed_recovery_exports_unique_substantive_target_past_tombstone() -> None:
    target = (("chapter", "2a"), ("section", "8"))
    resolved = (("section", "8"),)
    rule = (
        SectionPathResolutionReason
        .LIVE_UNIQUE_SUBSTANTIVE_OVER_PLACEHOLDER
        .value
    )
    placeholder = IRNode(
        kind=IRNodeKind.SECTION,
        label="8",
        attrs={"lawvm_repeal_placeholder": "1"},
    )
    before_payload = _section(
        "8",
        _content("prior substantive text"),
    )
    payload = _section("8", _content("replacement substantive text"))
    before = _body(
        IRNode(
            kind=IRNodeKind.CHAPTER,
            label="2",
            children=(placeholder,),
        ),
        IRNode(
            kind=IRNodeKind.CHAPTER,
            label="2a",
            children=(before_payload,),
        ),
    )
    after = dc_replace(
        before,
        children=(
            before.children[0],
            dc_replace(before.children[1], children=(payload,)),
        ),
    )
    source = OperationSource(
        statute_id="2018/1313",
        effective="2019-04-01",
        raw_text="muutetaan asetuksen 8 § seuraavasti",
    )
    op = AmendmentOp(
        op_id="replace-8",
        op_type=OpType.REPLACE,
        target_section="8",
        target_unit_kind="section",
        source_statute=source.statute_id,
    )
    op.lo = LegalOperation(
        op_id=op.op_id,
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=resolved),
        payload=payload,
        source=source,
        parse_witness=ParseWitness(rule_id="fi.test.section_ref"),
        witness_rule_id="fi.test.section_ref",
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=payload,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="8",
        target_chapter=None,
        target_address=LegalAddress(path=resolved),
        payload_completeness=PayloadCompletenessWitness(
            kind="complete",
            reasons=("no_sparse_or_fragmentary_signals",),
            tail_policy="replace_if_target_scope_requires",
        ),
        op_source=source,
    )
    receipt = WriteReceipt(
        op_id=op.op_id,
        helper="fi.apply.resolved_op_write",
        action="replace",
        bound_target_path=target,
        landed_primary_path=target,
        replaced_paths=(target,),
        recovery_rule_ids=(rule,),
        pre_hashes={
            receipt_address_string(target):
            structural_subtree_hash(before_payload)
        },
        post_hashes={
            receipt_address_string(target): structural_subtree_hash(payload)
        },
        divergence_kind=DivergenceKind.EXACT_MATCH,
    )
    audit = ObservedWriteAudit(
        op_id=op.op_id,
        observed_changed_paths=(target,),
        receipt_declared_paths=(target,),
        undeclared_paths=(),
        unobserved_declared_paths=(),
        audit_status="clean",
    )
    evidence = AppliedGroupMemberEvidence(
        rop=rop,
        disposition="APPLIED",
        boundary_account=_CLEAR_BOUNDARY,
        write_receipt=receipt,
        write_audit=audit,
        path_states=(AppliedPathState(target, before_payload, payload),),
        exact_target_state=AppliedPathState(
            target,
            before_payload,
            payload,
        ),
        full_tree_before=before,
        full_tree_after=after,
    )
    rows: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []

    assert emit_landed_recovery_timeline_ops(
        [rop],
        (evidence,),
        rows,
        source.statute_id,
        "Amendment",
        None,
        dt.date(2019, 4, 1),
        pathologies,
    )

    assert pathologies == []
    assert len(rows) == 1
    assert rows[0].target == LegalAddress(path=target)
    assert rows[0].payload == payload
    assert rows[0].witness_rule_id == rule

    hostile_before = dc_replace(
        before,
        children=(
            dc_replace(
                before.children[0],
                children=(_section("8", _content("second substantive")),),
            ),
            before.children[1],
        ),
    )
    hostile_after = dc_replace(
        after,
        children=(
            hostile_before.children[0],
            after.children[1],
        ),
    )
    hostile_pathologies: list[SourcePathology] = []
    hostile = dc_replace(
        evidence,
        full_tree_before=hostile_before,
        full_tree_after=hostile_after,
    )
    assert emit_landed_recovery_timeline_ops(
        [rop],
        (hostile,),
        [],
        source.statute_id,
        "Amendment",
        None,
        dt.date(2019, 4, 1),
        hostile_pathologies,
    )
    assert [p.detail["reason_code"] for p in hostile_pathologies] == [
        "landed_recovery_placeholder_shadow_substantive_owner_not_unique"
    ]

    mismatched_tree_pathologies: list[SourcePathology] = []
    assert emit_landed_recovery_timeline_ops(
        [rop],
        (dc_replace(evidence, full_tree_after=before),),
        [],
        source.statute_id,
        "Amendment",
        None,
        dt.date(2019, 4, 1),
        mismatched_tree_pathologies,
    )
    assert [p.detail["reason_code"] for p in mismatched_tree_pathologies] == [
        "landed_recovery_placeholder_shadow_full_tree_path_state_mismatch"
    ]

    for invalid_attrs in (
        {
            "lawvm_tail_policy": "replace_if_target_scope_requires",
            "lawvm_payload_completeness_kind": "sparse",
        },
        {
            "lawvm_tail_policy": "append",
            "lawvm_payload_completeness_kind": "complete",
        },
    ):
        invalid_payload = dc_replace(payload, attrs=invalid_attrs)
        invalid_after = dc_replace(
            after,
            children=(
                after.children[0],
                dc_replace(
                    after.children[1],
                    children=(invalid_payload,),
                ),
            ),
        )
        assert op.lo is not None
        invalid_op = dc_replace(
            op,
            lo=dc_replace(op.lo, payload=invalid_payload),
        )
        invalid_rop = dc_replace(
            rop,
            op=invalid_op,
            muutos_ir=invalid_payload,
        )
        invalid_receipt = dc_replace(
            receipt,
            post_hashes={
                receipt_address_string(target):
                structural_subtree_hash(invalid_payload)
            },
        )
        invalid_evidence = dc_replace(
            evidence,
            rop=invalid_rop,
            write_receipt=invalid_receipt,
            path_states=(
                AppliedPathState(
                    target,
                    before_payload,
                    invalid_payload,
                ),
            ),
            exact_target_state=AppliedPathState(
                target,
                before_payload,
                invalid_payload,
            ),
            full_tree_after=invalid_after,
        )
        invalid_pathologies: list[SourcePathology] = []
        assert emit_landed_recovery_timeline_ops(
            [invalid_rop],
            (invalid_evidence,),
            [],
            source.statute_id,
            "Amendment",
            None,
            dt.date(2019, 4, 1),
            invalid_pathologies,
        )
        assert [p.detail["reason_code"] for p in invalid_pathologies] == [
            "landed_recovery_semantic_attrs_unproved"
        ]


def test_landed_recovery_exports_only_exact_complete_payload_marker_delta() -> None:
    target = (("chapter", "6"), ("section", "43a"))
    rule = RecoveryKind.SECTION_INSERT_CHAPTER_MERGE_ABSORB.value
    source = OperationSource(
        statute_id="2023/1191",
        effective="2024-01-01",
        raw_text="lisätään 6 lukuun väliaikaisesti uusi 43 a §",
    )
    before = _section("43a", _content("expired predecessor"))
    witness = PayloadCompletenessWitness(
        kind="complete",
        reasons=("no_sparse_or_fragmentary_signals",),
        tail_policy="replace_if_target_scope_requires",
    )
    exact_markers = {
        "lawvm_tail_policy": witness.tail_policy,
        "lawvm_payload_completeness_kind": witness.kind,
    }

    def emit(
        canonical_payload: IRNode,
        landed_payload: IRNode,
        *,
        source_payload: IRNode | None = None,
    ) -> tuple[list[LegalOperation], list[SourcePathology]]:
        op = AmendmentOp(
            op_id="insert-43a",
            op_type=OpType.INSERT,
            target_section="43a",
            target_unit_kind="section",
            target_chapter="6",
            source_statute=source.statute_id,
        )
        op.lo = LegalOperation(
            op_id=op.op_id,
            sequence=1,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=target),
            payload=canonical_payload,
            source=source,
            parse_witness=ParseWitness(rule_id="fi.test.section_insert"),
            witness_rule_id="fi.test.section_insert",
        )
        rop = ResolvedOp.from_amendment_op(
            op,
            muutos_ir=(
                canonical_payload
                if source_payload is None
                else source_payload
            ),
            cross_ir=None,
            target_unit_kind="section",
            target_norm="43a",
            target_chapter="6",
            target_address=LegalAddress(path=target),
            payload_completeness=witness,
            op_source=source,
        )
        receipt = WriteReceipt(
            op_id=op.op_id,
            helper="fi.apply.resolved_op_write",
            action="insert",
            bound_target_path=target,
            landed_primary_path=target,
            replaced_paths=(target,),
            recovery_rule_ids=(rule,),
            pre_hashes={
                receipt_address_string(target):
                structural_subtree_hash(before)
            },
            post_hashes={
                receipt_address_string(target):
                structural_subtree_hash(landed_payload)
            },
            divergence_kind=DivergenceKind.EXACT_MATCH,
        )
        evidence = AppliedGroupMemberEvidence(
            rop=rop,
            disposition="APPLIED",
            boundary_account=_CLEAR_BOUNDARY,
            write_receipt=receipt,
            write_audit=ObservedWriteAudit(
                op_id=op.op_id,
                observed_changed_paths=(target,),
                receipt_declared_paths=(target,),
                undeclared_paths=(),
                unobserved_declared_paths=(),
                audit_status="clean",
            ),
            path_states=(
                AppliedPathState(target, before, landed_payload),
            ),
            exact_target_state=AppliedPathState(
                target,
                before,
                landed_payload,
            ),
        )
        rows: list[LegalOperation] = []
        pathologies: list[SourcePathology] = []
        assert emit_landed_recovery_timeline_ops(
            [rop],
            (evidence,),
            rows,
            source.statute_id,
            "Amendment",
            None,
            dt.date(2024, 1, 1),
            pathologies,
        ) == frozenset({op.op_id})
        return rows, pathologies

    canonical = _section("43a", _content("new temporary text"))
    leftover_landed = dc_replace(canonical, attrs=exact_markers)
    leftover_rows, leftover_pathologies = emit(canonical, leftover_landed)
    assert leftover_rows == []
    assert [p.detail["reason_code"] for p in leftover_pathologies] == [
        "landed_recovery_semantic_attrs_unproved"
    ]

    stripped_rows, stripped_pathologies = emit(
        dc_replace(canonical, attrs=exact_markers),
        canonical,
    )
    assert stripped_pathologies == []
    assert len(stripped_rows) == 1
    assert stripped_rows[0].target == LegalAddress(path=target)
    assert stripped_rows[0].payload == canonical
    stripped_payload = stripped_rows[0].payload
    assert stripped_payload is not None
    assert "lawvm_tail_policy" not in stripped_payload.attrs
    assert stripped_rows[0].witness_rule_id == rule

    normalization_marker = ("ELAB.LEADING_SUBSECTION_HEADING_PAYLOAD",)
    normalized_canonical = _section(
        "43a",
        IRNode(
            kind=IRNodeKind.HEADING,
            text="Veroilmoituksen määräaika",
            attrs={"lawvm_payload_normalization_rule": normalization_marker},
        ),
        _content("normalized section body"),
    )
    normalized_rows, normalized_pathologies = emit(
        normalized_canonical,
        normalized_canonical,
    )
    assert normalized_pathologies == []
    assert len(normalized_rows) == 1
    assert normalized_rows[0].payload == normalized_canonical
    assert normalized_rows[0].witness_rule_id == rule

    source_normalized_canonical = _section(
        "43a",
        IRNode(
            kind=IRNodeKind.SUBSECTION,
            label="1",
            attrs={
                "lawvm_source_normalization_rule": (
                    HEADING_BODY_SUBSECTION_SPLIT_RULE_ATTR
                )
            },
            children=(_content("source-normalized section body"),),
        ),
    )
    source_normalized_rows, source_normalized_pathologies = emit(
        dc_replace(source_normalized_canonical, attrs=exact_markers),
        source_normalized_canonical,
    )
    assert source_normalized_pathologies == []
    assert len(source_normalized_rows) == 1
    assert source_normalized_rows[0].payload == source_normalized_canonical
    assert source_normalized_rows[0].witness_rule_id == rule

    formula_continuation_source = _section(
        "43a",
        IRNode(
            kind=IRNodeKind.SUBSECTION,
            label="1",
            attrs={
                "lawvm_source_normalization_rule": (
                    "fi_formula_continuation_subsection_fold_v1"
                ),
                "lawvm_formula_continuation_source_labels": ("2", "3"),
            },
            children=(_content("Formula host with folded continuation."),),
        ),
        IRNode(
            kind=IRNodeKind.SUBSECTION,
            label="2",
            attrs={
                "lawvm_source_normalization_rule": (
                    "fi_formula_continuation_subsection_fold_v1"
                )
            },
            children=(_content("Formula terminal."),),
        ),
    )
    formula_rows, formula_pathologies = emit(
        dc_replace(formula_continuation_source, attrs=exact_markers),
        formula_continuation_source,
        source_payload=formula_continuation_source,
    )
    assert formula_pathologies == []
    assert len(formula_rows) == 1
    assert formula_rows[0].payload == formula_continuation_source

    normalized_source = _section(
        "43a",
        IRNode(
            kind=IRNodeKind.SUBSECTION,
            label="1",
            children=(
                IRNode(kind=IRNodeKind.INTRO, text="Hakemukseen liitetään:"),
                IRNode(
                    kind=IRNodeKind.PARAGRAPH,
                    label="1",
                    children=(_content("ensimmäinen selvitys."),),
                ),
            ),
        ),
        IRNode(
            kind=IRNodeKind.SUBSECTION,
            label="2",
            attrs={
                "lawvm_source_normalization_rule": (
                    INTRO_LIST_TAIL_MOMENT_SPLIT_RULE_ATTR
                )
            },
            children=(_content("Toinen momentti."),),
        ),
        IRNode(
            kind=IRNodeKind.SUBSECTION,
            label="3",
            attrs={
                "lawvm_source_normalization_rule": (
                    INTRO_LIST_TAIL_MOMENT_SPLIT_RULE_ATTR
                )
            },
            children=(_content("Kolmas momentti."),),
        ),
    )
    source_rows, source_pathologies = emit(
        dc_replace(normalized_source, attrs=exact_markers),
        normalized_source,
        source_payload=normalized_source,
    )
    assert source_pathologies == []
    assert len(source_rows) == 1
    assert source_rows[0].payload == normalized_source

    unknown_marker_source = dc_replace(
        normalized_source,
        children=(
            normalized_source.children[0],
            dc_replace(
                normalized_source.children[1],
                attrs={"lawvm_source_normalization_rule": "fi_unknown_rule_v1"},
            ),
            normalized_source.children[2],
        ),
    )
    unknown_marker = dc_replace(unknown_marker_source, attrs=exact_markers)
    unknown_rows, unknown_pathologies = emit(
        unknown_marker,
        unknown_marker_source,
        source_payload=unknown_marker_source,
    )
    assert unknown_rows == []
    assert [pathology.detail["reason_code"] for pathology in unknown_pathologies] == [
        "landed_recovery_semantic_attrs_unproved"
    ]

    hostile_pairs = (
        (
            canonical,
            dc_replace(
                canonical,
                attrs={"lawvm_tail_policy": witness.tail_policy},
            ),
        ),
        (
            canonical,
            dc_replace(
                canonical,
                attrs={
                    **exact_markers,
                    "lawvm_repeal_placeholder": "1",
                },
            ),
        ),
        (
            dc_replace(
                canonical,
                children=(
                    dc_replace(
                        canonical.children[0],
                        attrs={"lawvm_repeal_placeholder": "1"},
                    ),
                ),
            ),
            dc_replace(
                leftover_landed,
                children=(
                    dc_replace(
                        canonical.children[0],
                        attrs={"lawvm_repeal_placeholder": "1"},
                    ),
                ),
            ),
        ),
        (
            canonical,
            dc_replace(
                leftover_landed,
                children=(_content("drifted temporary text"),),
            ),
        ),
    )
    for hostile_canonical, hostile_landed in hostile_pairs:
        hostile_rows, hostile_pathologies = emit(
            hostile_canonical,
            hostile_landed,
        )
        assert hostile_rows == []
        assert [p.detail["reason_code"] for p in hostile_pathologies] == [
            "landed_recovery_semantic_attrs_unproved"
        ]


def _renumber_fixture(
    source_path: tuple[tuple[str, str], ...],
    destination_path: tuple[tuple[str, str], ...],
) -> ResolvedOp:
    source = OperationSource(
        statute_id="2099/3",
        effective="2099-03-01",
        raw_text="5 momentti siirtyy 6 momentiksi",
    )
    op = AmendmentOp(
        op_id="renumber-5-to-6",
        op_type=OpType.RENUMBER,
        target_unit_kind="section",
        target_section="11",
        target_paragraph=5,
        source_statute="2099/3",
    )
    op.lo = LegalOperation(
        op_id=op.op_id,
        sequence=0,
        action=StructuralAction.RENUMBER,
        target=LegalAddress(path=source_path),
        destination=LegalAddress(path=destination_path),
        source=source,
        parse_witness=ParseWitness(rule_id="fi.test.renumber"),
        witness_rule_id="fi.test.renumber",
    )
    return ResolvedOp.from_amendment_op(
        op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="11",
        target_chapter="15",
        target_address=LegalAddress(path=source_path),
        destination_address=LegalAddress(path=destination_path),
        op_source=source,
    )


def _clean_renumber_write_evidence(
    rop: ResolvedOp,
    event: MigrationEvent,
    *,
    apply_sequence: int = 7,
) -> AppliedGroupMemberEvidence:
    source_path = tuple(event.from_address.path)
    destination_path = tuple(event.to_address.path)
    source_node = _subsection(
        source_path[-1][1],
        _content("migrated value"),
    )
    destination_node = _subsection(
        destination_path[-1][1],
        _content("migrated value"),
    )
    rule_id = "fi.test.exact_renumber"
    receipt = WriteReceipt(
        op_id=rop.op_id or "",
        helper="test_exact_renumber",
        action="renumber",
        bound_target_path=source_path,
        landed_primary_path=destination_path,
        renumbered_paths=((source_path, destination_path),),
        migration_rule_ids=(rule_id,),
        pre_hashes={
            receipt_address_string(source_path):
                structural_subtree_hash(source_node),
            receipt_address_string(destination_path):
                structural_subtree_hash(None),
        },
        post_hashes={
            receipt_address_string(source_path):
                structural_subtree_hash(None),
            receipt_address_string(destination_path):
                structural_subtree_hash(destination_node),
        },
        divergence_kind=DivergenceKind.EXPLAINED_BY_RULE,
    )
    audit = ObservedWriteAudit(
        op_id=receipt.op_id,
        observed_changed_paths=(source_path, destination_path),
        receipt_declared_paths=(source_path, destination_path),
        undeclared_paths=(),
        unobserved_declared_paths=(),
        matched_rule_ids=(rule_id,),
        audit_status="qualified",
    )
    return AppliedGroupMemberEvidence(
        rop=rop,
        disposition="APPLIED",
        boundary_account=_CLEAR_BOUNDARY,
        write_receipt=receipt,
        write_audit=audit,
        path_states=(
            AppliedPathState(source_path, source_node, None),
            AppliedPathState(
                destination_path,
                None,
                destination_node,
            ),
        ),
        migration_events=(event,),
        apply_sequence=apply_sequence,
    )


def _absent_source_renumber_evidence(
    rop: ResolvedOp,
    event: MigrationEvent,
) -> AppliedGroupMemberEvidence:
    source_path = tuple(event.from_address.path)
    destination_path = tuple(event.to_address.path)
    destination_node = _subsection(
        destination_path[-1][1],
        _content("source-provided destination value"),
    )
    recovery_rule = (
        FI_RENUMBER_DESTINATION_PAYLOAD_ABSENT_SOURCE_RULE_ID
    )
    migration_rule = "subsection_relabel_renumber"
    receipt = WriteReceipt(
        op_id=rop.op_id or "",
        helper="test_absent_source_renumber",
        action="renumber",
        bound_target_path=source_path,
        landed_primary_path=destination_path,
        created_paths=(destination_path,),
        renumbered_paths=((source_path, destination_path),),
        recovery_rule_ids=(recovery_rule,),
        migration_rule_ids=(migration_rule,),
        pre_hashes={
            receipt_address_string(source_path): "",
            receipt_address_string(destination_path): "",
        },
        post_hashes={
            receipt_address_string(source_path): "",
            receipt_address_string(destination_path):
                structural_subtree_hash(destination_node),
        },
        divergence_kind=DivergenceKind.EXPLAINED_BY_RULE,
    )
    audit = ObservedWriteAudit(
        op_id=receipt.op_id,
        observed_changed_paths=(source_path[:-1],),
        receipt_declared_paths=receipt.declared_footprint(),
        undeclared_paths=(),
        unobserved_declared_paths=(),
        matched_rule_ids=(recovery_rule, migration_rule),
        audit_status="qualified",
    )
    return AppliedGroupMemberEvidence(
        rop=rop,
        disposition="APPLIED",
        boundary_account=_CLEAR_BOUNDARY,
        write_receipt=receipt,
        write_audit=audit,
        path_states=(
            AppliedPathState(destination_path, None, destination_node),
            AppliedPathState(source_path, None, None),
        ),
        migration_events=(event,),
        apply_sequence=7,
    )


def test_absent_source_renumber_projects_destination_insert_only() -> None:
    source_path = (("section", "12"), ("subsection", "3"))
    destination_path = (("section", "12"), ("subsection", "4"))
    rop = _renumber_fixture(source_path, destination_path)
    recovery_rule = (
        FI_RENUMBER_DESTINATION_PAYLOAD_ABSENT_SOURCE_RULE_ID
    )
    ledger = MigrationLedger()
    recorded = ledger.record_renumber(
        LegalAddress(path=source_path),
        LegalAddress(path=destination_path),
        effective="2099-03-01",
        source_statute="2099/3",
    )
    event = dc_replace(recorded, witness=recovery_rule)
    ledger = MigrationLedger((event,))
    evidence = _absent_source_renumber_evidence(rop, event)
    rows: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []

    assert emit_landed_migration_timeline_ops(
        [rop],
        (evidence,),
        rows,
        "2099/3",
        "Amendment",
        None,
        None,
        path_hint=source_path[:-1],
        migration_ledger=ledger,
        source_pathologies_out=pathologies,
    ) == frozenset({rop.op_id or ""})
    assert len(rows) == 1
    assert rows[0].action is StructuralAction.INSERT
    assert rows[0].target == LegalAddress(path=destination_path)
    assert rows[0].destination is None
    assert rows[0].payload == evidence.path_states[0].after_node
    assert rows[0].witness_rule_id == recovery_rule
    assert pathologies == []

    recovery_rows: list[LegalOperation] = []
    recovery_pathologies: list[SourcePathology] = []
    assert emit_landed_recovery_timeline_ops(
        [rop],
        (evidence,),
        recovery_rows,
        "2099/3",
        "Amendment",
        None,
        None,
        recovery_pathologies,
        path_hint=source_path[:-1],
    ) == frozenset()
    assert recovery_rows == []
    assert recovery_pathologies == []

    occupied = dc_replace(
        evidence,
        path_states=(
            dc_replace(
                evidence.path_states[0],
                before_node=_subsection(
                    destination_path[-1][1],
                    _content("occupied destination"),
                ),
            ),
            evidence.path_states[1],
        ),
    )
    proved_receipt = evidence.write_receipt
    assert proved_receipt is not None
    unproved_receipt = dc_replace(
        proved_receipt,
        recovery_rule_ids=("fi.test.unproved_absent_source",),
    )
    unproved = dc_replace(
        evidence,
        write_receipt=unproved_receipt,
    )
    for hostile, expected_reason in (
        (occupied, "landed_migration_landed_write_pre_hash_mismatch"),
        (unproved, "landed_migration_rule_account_invalid"),
    ):
        hostile_rows: list[LegalOperation] = []
        hostile_pathologies: list[SourcePathology] = []
        emit_landed_migration_timeline_ops(
            [rop],
            (hostile,),
            hostile_rows,
            "2099/3",
            "Amendment",
            None,
            None,
            path_hint=source_path[:-1],
            migration_ledger=ledger,
            source_pathologies_out=hostile_pathologies,
        )
        assert hostile_rows == []
        assert [
            pathology.detail["reason_code"]
            for pathology in hostile_pathologies
        ] == [expected_reason]


def test_landed_migration_export_requires_one_exact_typed_event() -> None:
    source_path = (
        ("part", "4"),
        ("chapter", "15"),
        ("section", "11"),
        ("subsection", "5"),
    )
    destination_path = (*source_path[:-1], ("subsection", "6"))
    rop = _renumber_fixture(source_path, destination_path)
    assert rop.op.lo is not None
    ledger = MigrationLedger()
    event = ledger.record_renumber(
        LegalAddress(path=source_path),
        LegalAddress(path=destination_path),
        effective="2099-03-01",
        source_statute="2099/3",
    )
    apply_evidence = (_clean_renumber_write_evidence(rop, event),)
    emitted = [
        LegalOperation(
            op_id="existing",
            sequence=100,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "1"),)),
        )
    ]
    pathologies = []

    assert emit_landed_migration_timeline_ops(
        [rop],
        apply_evidence,
        emitted,
        "2099/3",
        "Amendment",
        None,
        None,
        path_hint=source_path[:-1],
        migration_ledger=ledger,
        source_pathologies_out=pathologies,
    ) == frozenset({"renumber-5-to-6"})
    assert emitted[-1].sequence == 7
    assert emitted[-1].target.path == source_path
    assert emitted[-1].destination == LegalAddress(path=destination_path)
    assert emitted[-1].execution_authorization is None
    assert pathologies == []

    landed_receipt = apply_evidence[0].write_receipt
    landed_audit = apply_evidence[0].write_audit
    assert landed_receipt is not None
    assert landed_audit is not None
    qualified_parent_audit = dc_replace(
        landed_audit,
        observed_changed_paths=(source_path[:-1],),
        receipt_declared_paths=landed_receipt.declared_footprint(),
        undeclared_paths=(),
        unobserved_declared_paths=(),
        audit_status="qualified",
        matched_rule_ids=landed_receipt.migration_rule_ids,
    )
    qualified_rows: list[LegalOperation] = []
    qualified_pathologies: list[SourcePathology] = []
    assert emit_landed_migration_timeline_ops(
        [rop],
        (dc_replace(apply_evidence[0], write_audit=qualified_parent_audit),),
        qualified_rows,
        "2099/3",
        "Amendment",
        None,
        None,
        path_hint=source_path[:-1],
        migration_ledger=ledger,
        source_pathologies_out=qualified_pathologies,
    ) == frozenset({"renumber-5-to-6"})
    assert len(qualified_rows) == 1
    assert qualified_pathologies == []

    contradictory_destination = (
        ("part", "4"),
        ("chapter", "99"),
        ("section", "11"),
        ("subsection", "6"),
    )
    contradictory_rop = _renumber_fixture(
        source_path,
        contradictory_destination,
    )
    contradictory_rows: list[LegalOperation] = []
    contradictory_pathologies: list[SourcePathology] = []
    assert emit_landed_migration_timeline_ops(
        [contradictory_rop],
        (_clean_renumber_write_evidence(contradictory_rop, event),),
        contradictory_rows,
        "2099/3",
        "Amendment",
        None,
        None,
        path_hint=source_path[:-1],
        migration_ledger=ledger,
        source_pathologies_out=contradictory_pathologies,
    ) == frozenset({"renumber-5-to-6"})
    assert contradictory_rows == []
    assert [
        pathology.detail["reason_code"]
        for pathology in contradictory_pathologies
    ] == ["landed_migration_destination_scope_mismatch"]

    rooted_event = dc_replace(
        event,
        from_address=LegalAddress(
            path=source_path,
            root="supplements",
        ),
    )
    rooted_rows: list[LegalOperation] = []
    rooted_pathologies: list[SourcePathology] = []
    assert emit_landed_migration_timeline_ops(
        [rop],
        (_clean_renumber_write_evidence(rop, rooted_event),),
        rooted_rows,
        "2099/3",
        "Amendment",
        None,
        None,
        path_hint=source_path[:-1],
        migration_ledger=MigrationLedger((rooted_event,)),
        source_pathologies_out=rooted_pathologies,
    ) == frozenset({"renumber-5-to-6"})
    assert rooted_rows == []
    assert [
        pathology.detail["reason_code"]
        for pathology in rooted_pathologies
    ] == ["landed_migration_event_address_identity_unsupported"]

    forged_path = (("section", "999"),)
    forged_receipt = dc_replace(
        landed_receipt,
        op_id="forged-other-op",
        action="replace",
        bound_target_path=forged_path,
        landed_primary_path=forged_path,
        renumbered_paths=(),
        migration_rule_ids=(),
        replaced_paths=(forged_path,),
        pre_hashes={
            receipt_address_string(forged_path):
                structural_subtree_hash(_section("999"))
        },
        post_hashes={
            receipt_address_string(forged_path):
                structural_subtree_hash(_section("999"))
        },
        divergence_kind=DivergenceKind.EXACT_MATCH,
    )
    forged_audit = ObservedWriteAudit(
        op_id="forged-other-op",
        observed_changed_paths=(forged_path,),
        receipt_declared_paths=(forged_path,),
        undeclared_paths=(),
        unobserved_declared_paths=(),
        audit_status="clean",
    )
    forged_rows: list[LegalOperation] = []
    forged_pathologies: list[SourcePathology] = []
    emit_landed_migration_timeline_ops(
        [rop],
        (
            dc_replace(
                apply_evidence[0],
                write_receipt=forged_receipt,
                write_audit=forged_audit,
                path_states=(
                    AppliedPathState(
                        forged_path,
                        _section("999"),
                        _section("999"),
                    ),
                ),
            ),
        ),
        forged_rows,
        "2099/3",
        "Amendment",
        None,
        None,
        path_hint=source_path[:-1],
        migration_ledger=ledger,
        source_pathologies_out=forged_pathologies,
    )
    assert forged_rows == []
    assert [item.detail["reason_code"] for item in forged_pathologies] == [
        "landed_migration_write_identity_mismatch"
    ]

    event_only_rows: list[LegalOperation] = []
    event_only_pathologies: list[SourcePathology] = []
    emit_landed_migration_timeline_ops(
        [rop],
        (
            dc_replace(
                apply_evidence[0],
                write_receipt=None,
                write_audit=None,
                path_states=(),
                exact_target_state=None,
            ),
        ),
        event_only_rows,
        "2099/3",
        "Amendment",
        None,
        None,
        path_hint=source_path[:-1],
        migration_ledger=ledger,
        source_pathologies_out=event_only_pathologies,
    )
    assert event_only_rows == []
    assert [
        item.detail["reason_code"]
        for item in event_only_pathologies
    ] == ["landed_migration_write_proof_missing"]

    for hostile_evidence, expected_reason in (
        (
            dc_replace(
                apply_evidence[0],
                write_receipt=forged_receipt,
                write_audit=forged_audit,
                path_states=(
                    AppliedPathState(
                        forged_path,
                        _section("999"),
                        _section("999"),
                    ),
                ),
            ),
            "landed_migration_write_identity_mismatch",
        ),
        (
            dc_replace(
                apply_evidence[0],
                write_receipt=None,
                write_audit=None,
                path_states=(),
                exact_target_state=None,
            ),
            "landed_migration_write_proof_missing",
        ),
    ):
        group = ApplyGroupState(
            prev_group_key=rop.resolved_group_key_view,
            group_rops=[rop],
            group_path_hint=source_path[:-1],
            member_evidence=[hostile_evidence],
        )
        assert classify_timeline_export_plan(
            group.group_rops,
            target_unit_kind=rop.resolved_group_key_view.unit_kind,
        ).mode is TimelineExportMode.RECEIPT_DIRECTED_OPS
        production_rows: list[LegalOperation] = []
        production_pathologies: list[SourcePathology] = []
        emit_apply_group_snapshot_if_allowed(
            ApplyGroupSnapshotRequest(
                state=ReplayState(ir=_body()),
                group=group,
                amendment_id="2099/3",
                source_title="Amendment",
                amendment_issue_date=None,
                amendment_effective_date=None,
                migration_ledger=ledger,
            ),
            ApplyGroupSnapshotSinks(
                lo_ops_out=production_rows,
                source_pathologies_out=production_pathologies,
            ),
        )
        assert production_rows == []
        assert expected_reason in {
            str(pathology.detail["reason_code"])
            for pathology in production_pathologies
        }

    hostile_template = dc_replace(
        rop.op.lo,
        move_destination=LegalAddress(path=(("section", "decoy"),)),
    )
    hostile_rop = dc_replace(
        rop,
        op=dc_replace(rop.op, lo=hostile_template),
    )
    hostile_rows: list[LegalOperation] = []
    hostile_pathologies: list[SourcePathology] = []
    emit_landed_migration_timeline_ops(
        [hostile_rop],
        (
            dc_replace(
                apply_evidence[0],
                rop=hostile_rop,
            ),
        ),
        hostile_rows,
        "2099/3",
        "Amendment",
        None,
        None,
        path_hint=source_path[:-1],
        migration_ledger=ledger,
        source_pathologies_out=hostile_pathologies,
    )
    assert hostile_rows == []
    assert [item.detail["reason_code"] for item in hostile_pathologies] == [
        "landed_migration_canonical_operation_unowned_semantic_rider"
    ]

    missing_rows: list[LegalOperation] = []
    missing_pathologies = []
    assert emit_landed_migration_timeline_ops(
        [rop],
        (dc_replace(apply_evidence[0], migration_events=()),),
        missing_rows,
        "2099/3",
        "Amendment",
        None,
        None,
        path_hint=source_path[:-1],
        migration_ledger=MigrationLedger(),
        source_pathologies_out=missing_pathologies,
    )
    assert missing_rows == []
    assert missing_pathologies[0].detail["reason_code"] == (
        "landed_migration_event_slice_not_single"
    )

    extra_event = ledger.record_renumber(
        LegalAddress(path=(("section", "99"),)),
        LegalAddress(path=(("section", "100"),)),
        effective="2099-03-01",
        source_statute="2099/3",
    )
    extra_rows: list[LegalOperation] = []
    extra_pathologies: list[SourcePathology] = []
    emit_landed_migration_timeline_ops(
        [rop],
        (
            dc_replace(
                apply_evidence[0],
                migration_events=(event, extra_event),
            ),
        ),
        extra_rows,
        "2099/3",
        "Amendment",
        None,
        None,
        path_hint=source_path[:-1],
        migration_ledger=ledger,
        source_pathologies_out=extra_pathologies,
    )
    assert extra_rows == []
    assert [item.detail["reason_code"] for item in extra_pathologies] == [
        "landed_migration_event_slice_not_single"
    ]

    violation_rows: list[LegalOperation] = []
    violation_pathologies: list[SourcePathology] = []
    emit_landed_migration_timeline_ops(
        [rop],
        (
            dc_replace(
                apply_evidence[0],
                boundary_account=_VIOLATION_BOUNDARY,
            ),
        ),
        violation_rows,
        "2099/3",
        "Amendment",
        None,
        None,
        path_hint=source_path[:-1],
        migration_ledger=ledger,
        source_pathologies_out=violation_pathologies,
    )
    assert violation_rows == []
    assert [item.detail["reason_code"] for item in violation_pathologies] == [
        "landed_migration_landed_mutation_boundary_violation"
    ]

    wrong_effective_ledger = MigrationLedger()
    wrong_effective_event = wrong_effective_ledger.record_renumber(
        LegalAddress(path=source_path),
        LegalAddress(path=destination_path),
        effective="2099-03-02",
        source_statute="2099/3",
    )
    wrong_effective_rows: list[LegalOperation] = []
    wrong_effective_pathologies: list[SourcePathology] = []
    emit_landed_migration_timeline_ops(
        [rop],
        (
            dc_replace(
                apply_evidence[0],
                migration_events=(wrong_effective_event,),
            ),
        ),
        wrong_effective_rows,
        "2099/3",
        "Amendment",
        None,
        None,
        path_hint=source_path[:-1],
        migration_ledger=wrong_effective_ledger,
        source_pathologies_out=wrong_effective_pathologies,
    )
    assert wrong_effective_rows == []
    assert [
        row.detail["reason_code"] for row in wrong_effective_pathologies
    ] == ["landed_migration_event_missing"]

    resolved_source = rop.resolved_op_source
    assert resolved_source is not None
    blank_source = dc_replace(resolved_source, effective="")
    assert rop.op.lo is not None
    blank_template = dc_replace(rop.op.lo, source=blank_source)
    blank_rop = dc_replace(
        rop,
        op=dc_replace(rop.op, lo=blank_template),
        _op_source_override=blank_source,
    )
    blank_rows: list[LegalOperation] = []
    blank_pathologies: list[SourcePathology] = []
    emit_landed_migration_timeline_ops(
        [blank_rop],
        (dc_replace(apply_evidence[0], rop=blank_rop),),
        blank_rows,
        "2099/3",
        "Amendment",
        None,
        None,
        path_hint=source_path[:-1],
        migration_ledger=ledger,
        source_pathologies_out=blank_pathologies,
    )
    assert blank_rows == []
    assert [
        row.detail["reason_code"] for row in blank_pathologies
    ] == ["landed_migration_event_missing"]

    failed_rows: list[LegalOperation] = []
    failed_pathologies: list[SourcePathology] = []
    emit_landed_migration_timeline_ops(
        [rop],
        (
            dc_replace(
                apply_evidence[0],
                disposition="APPLY_FAILED",
                boundary_account=_CLEAR_BOUNDARY,
            ),
        ),
        failed_rows,
        "2099/3",
        "Amendment",
        None,
        None,
        path_hint=source_path[:-1],
        migration_ledger=ledger,
        source_pathologies_out=failed_pathologies,
    )
    assert failed_rows == []
    assert [
        row.detail["reason_code"] for row in failed_pathologies
    ] == ["landed_migration_apply_not_applied"]

    wrong_destination_ledger = MigrationLedger()
    wrong_event = wrong_destination_ledger.record_renumber(
        LegalAddress(path=source_path),
        LegalAddress(
            path=(*source_path[:-1], ("subsection", "7"))
        ),
        effective="2099-03-01",
        source_statute="2099/3",
    )
    wrong_rows: list[LegalOperation] = []
    wrong_pathologies: list[SourcePathology] = []
    emit_landed_migration_timeline_ops(
        [rop],
        (
            dc_replace(
                apply_evidence[0],
                migration_events=(wrong_event,),
            ),
        ),
        wrong_rows,
        "2099/3",
        "Amendment",
        None,
        None,
        path_hint=source_path[:-1],
        migration_ledger=wrong_destination_ledger,
        source_pathologies_out=wrong_pathologies,
    )
    assert wrong_rows == []
    assert [
        row.detail["reason_code"] for row in wrong_pathologies
    ] == ["landed_migration_destination_mismatch"]


def test_landed_migration_rejects_cross_part_endpoint_qualification() -> None:
    canonical_source = (
        ("chapter", "15"),
        ("section", "11"),
        ("subsection", "5"),
    )
    canonical_destination = (
        *canonical_source[:-1],
        ("subsection", "6"),
    )
    physical_source = (("part", "4"), *canonical_source)
    physical_destination = (("part", "5"), *canonical_destination)
    rop = _renumber_fixture(canonical_source, canonical_destination)
    ledger = MigrationLedger()
    event = ledger.record_renumber(
        LegalAddress(path=physical_source),
        LegalAddress(path=physical_destination),
        effective="2099-03-01",
        source_statute="2099/3",
    )
    rows: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []

    emit_landed_migration_timeline_ops(
        [rop],
        (_clean_renumber_write_evidence(rop, event),),
        rows,
        "2099/3",
        "Amendment",
        None,
        None,
        path_hint=canonical_source[:-1],
        migration_ledger=ledger,
        source_pathologies_out=pathologies,
    )

    assert rows == []
    assert [item.detail["reason_code"] for item in pathologies] == [
        "landed_migration_endpoint_scope_mismatch"
    ]


def test_migration_global_preseed_cannot_substitute_for_per_op_event() -> None:
    source_path = (("section", "11"), ("subsection", "5"))
    destination_path = (("section", "11"), ("subsection", "6"))
    rop = _renumber_fixture(source_path, destination_path)
    ledger = MigrationLedger()
    ledger.record_renumber(
        LegalAddress(path=source_path),
        LegalAddress(path=destination_path),
        effective="2099-03-01",
        source_statute="2099/3",
    )
    evidence = AppliedGroupMemberEvidence(
        rop=rop,
        disposition="APPLIED",
        boundary_account=_CLEAR_BOUNDARY,
        write_receipt=None,
        write_audit=None,
        migration_events=(),
        apply_sequence=1,
    )
    rows: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []

    emit_apply_group_snapshot_if_allowed(
        ApplyGroupSnapshotRequest(
            state=ReplayState(ir=_body()),
            group=ApplyGroupState(
                prev_group_key=rop.resolved_group_key_view,
                group_rops=[rop],
                group_path_hint=(("section", "11"),),
                member_evidence=[evidence],
            ),
            amendment_id="2099/3",
            source_title="Renumber",
            amendment_issue_date=None,
            amendment_effective_date=dt.date(2099, 3, 1),
            migration_ledger=ledger,
        ),
        ApplyGroupSnapshotSinks(
            lo_ops_out=rows,
            source_pathologies_out=pathologies,
        ),
    )

    assert rows == []
    assert [item.detail["reason_code"] for item in pathologies] == [
        "landed_migration_event_slice_not_single"
    ]


def test_migration_destination_identity_pathology_preserves_full_address() -> None:
    source_path = (("section", "11"), ("subsection", "5"))
    destination_path = (("section", "11"), ("subsection", "6"))
    rop = _renumber_fixture(source_path, destination_path)
    hostile_destination = LegalAddress(
        path=destination_path,
        special=FacetKind.HEADING,
        ordinals=((1, 2),),
        root="supplements",
    )
    hostile_rop = dc_replace(
        rop,
        _destination_address_override=hostile_destination,
    )
    evidence = AppliedGroupMemberEvidence(
        rop=hostile_rop,
        disposition="APPLIED",
        boundary_account=_CLEAR_BOUNDARY,
        write_receipt=None,
        write_audit=None,
    )
    rows: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []

    emit_apply_group_snapshot_if_allowed(
        ApplyGroupSnapshotRequest(
            state=ReplayState(ir=_body()),
            group=ApplyGroupState(
                prev_group_key=hostile_rop.resolved_group_key_view,
                group_rops=[hostile_rop],
                group_path_hint=(("section", "11"),),
                member_evidence=[evidence],
            ),
            amendment_id="2099/3",
            source_title="Renumber",
            amendment_issue_date=None,
            amendment_effective_date=dt.date(2099, 3, 1),
            migration_ledger=MigrationLedger(),
        ),
        ApplyGroupSnapshotSinks(
            lo_ops_out=rows,
            source_pathologies_out=pathologies,
        ),
    )

    assert rows == []
    assert [item.detail["reason_code"] for item in pathologies] == [
        "timeline_export_address_identity_unsupported"
    ]
    detail = pathologies[0].detail["destination_address"]
    assert detail is not None
    assert detail["path"] == destination_path
    assert detail["special"] == FacetKind.HEADING.value
    assert detail["ordinals"] == ((1, 2),)
    assert detail["root"] == "supplements"


def test_mixed_recovery_lane_totalizes_missing_peer() -> None:
    recovered_rop, recovered = _landed_section_insert_fixture(
        "12",
        op_id="recovered",
    )
    missing_rop, _ = _landed_section_insert_fixture("12", op_id="missing")
    assert recovered.write_receipt is not None
    recovered = dc_replace(
        recovered,
        write_receipt=dc_replace(
            recovered.write_receipt,
            recovery_rule_ids=(RecoveryKind.SECTION_INSERT_SAME_LABEL_REPLACE.value,),
        ),
    )
    live = recovered.path_states[0].after_node
    assert live is not None
    emitted: list[LegalOperation] = []
    pathologies = []

    emit_apply_group_snapshot_if_allowed(
        ApplyGroupSnapshotRequest(
            state=ReplayState(ir=_body(live)),
            group=ApplyGroupState(
                prev_group_key=recovered_rop.resolved_group_key_view,
                group_rops=[recovered_rop, missing_rop],
                group_path_hint=(("section", "12"),),
                member_evidence=[recovered],
            ),
            amendment_id="2099/1",
            source_title="Amendment",
            amendment_issue_date=None,
            amendment_effective_date=None,
            migration_ledger=None,
        ),
        ApplyGroupSnapshotSinks(
            lo_ops_out=emitted,
            source_pathologies_out=pathologies,
        ),
    )

    assert [op.op_id for op in emitted] == [
        "landed_recovery_timeline_recovered"
    ]
    assert {
        (item.detail["op_id"], item.detail["reason_code"])
        for item in pathologies
    } == {("missing", "timeline_export_member_unaccounted")}


def test_apply_group_withholds_item_insert_suffix_without_typed_substep_precedence() -> None:
    section_path = (("section", "6"),)
    target = (
        *section_path,
        ("subsection", "1"),
        ("paragraph", "2"),
    )
    resolved_target = (
        *section_path,
        ("subsection", "1"),
        ("item", "2"),
    )
    destination = (
        *section_path,
        ("subsection", "1"),
        ("paragraph", "3"),
    )
    first = _relabel_paragraph_ir(_item("1", "first"), "1")
    old_second = _relabel_paragraph_ir(
        _item("2", "old second"),
        "2",
    )
    source_item = _relabel_paragraph_ir(
        _item("2", "inserted second"),
        "2",
    )
    inserted = source_item
    moved = _relabel_paragraph_ir(old_second, "3")
    before_section = _section(
        "6",
        _subsection("1", first, old_second),
    )
    after_section = _section(
        "6",
        _subsection("1", first, inserted, moved),
    )
    source_subsection = _subsection(
        "1",
        source_item,
    )
    source = OperationSource(
        statute_id="2099/6",
        effective="2099-06-01",
        raw_text="lisätään 6 §:n 1 momenttiin uusi 2 kohta",
    )
    op = AmendmentOp(
        op_id="insert-item-2-with-suffix",
        op_type=OpType.INSERT,
        target_unit_kind="section",
        target_section="6",
        target_paragraph=1,
        target_item="2",
        source_statute=source.statute_id,
    )
    source_authorization = ExecutionAuthorization(
        assessment_verdict=AssessmentVerdict.SATISFIED,
        authorization_status="assessment_satisfied",
        authorization_rule_id="fi.test.item_insert_suffix.source",
        owner_phase="canonical_op_compilation",
        strict_disposition="record",
        safe_default="execute_lowered_operations",
    )
    op.lo = LegalOperation(
        op_id=op.op_id,
        sequence=7,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=resolved_target),
        source=source,
        parse_witness=ParseWitness(
            rule_id="fi.test.item_insert_suffix"
        ),
        witness_rule_id="fi.test.item_insert_suffix",
        execution_authorization=source_authorization,
    )
    slots = SubsectionSlotMap()
    slots.assign(op, source_subsection)
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=_section("6", source_subsection),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="6",
        target_chapter=None,
        target_address=LegalAddress(path=resolved_target),
        slot_assignment=SubsectionSlotAssignmentResult(
            subsec_map=slots,
            sparse_slot_bindings=(),
            used_subs=(0,),
            unassigned_payload_slots=(),
        ),
        op_source=source,
    )
    rule = RecoveryKind.ITEM_INSERT_SUFFIX_RENUMBER.value
    receipt = WriteReceipt(
        op_id=op.op_id,
        helper="test_item_insert_suffix",
        action="insert",
        bound_target_path=target,
        landed_primary_path=target,
        created_paths=(target,),
        renumbered_paths=((target, destination),),
        recovery_rule_ids=(rule,),
        migration_rule_ids=(rule,),
        pre_hashes={
            receipt_address_string(target):
                structural_subtree_hash(old_second),
            receipt_address_string(destination): "",
        },
        post_hashes={
            receipt_address_string(target):
                structural_subtree_hash(inserted),
            receipt_address_string(destination):
                structural_subtree_hash(moved),
        },
        divergence_kind=DivergenceKind.EXACT_MATCH,
    )
    audit = ObservedWriteAudit(
        op_id=op.op_id,
        observed_changed_paths=(target, destination),
        receipt_declared_paths=(target, destination),
        undeclared_paths=(),
        unobserved_declared_paths=(),
        matched_rule_ids=(rule,),
        audit_status="qualified",
    )
    evidence = AppliedGroupMemberEvidence(
        rop=rop,
        disposition="APPLIED",
        boundary_account=_CLEAR_BOUNDARY,
        write_receipt=receipt,
        write_audit=audit,
        path_states=(
            AppliedPathState(target, old_second, inserted),
            AppliedPathState(destination, None, moved),
        ),
        exact_target_state=AppliedPathState(
            target,
            old_second,
            inserted,
        ),
        apply_sequence=7,
    )
    emitted: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []

    emit_apply_group_snapshot_if_allowed(
        ApplyGroupSnapshotRequest(
            state=ReplayState(ir=_body(after_section)),
            group=ApplyGroupState(
                prev_group_key=rop.resolved_group_key_view,
                group_rops=[rop],
                group_path_hint=section_path,
                member_evidence=[evidence],
            ),
            amendment_id=source.statute_id,
            source_title="Item suffix insertion",
            amendment_issue_date=None,
            amendment_effective_date=dt.date(2099, 6, 1),
            migration_ledger=None,
        ),
        ApplyGroupSnapshotSinks(
            lo_ops_out=emitted,
            source_pathologies_out=pathologies,
        ),
    )

    assert emitted == []
    assert [item.detail["reason_code"] for item in pathologies] == [
        "exact_composite_substep_precedence_unowned"
    ]

    # Once the apply lane carries the typed, source-bound migration event,
    # production export owns the composite as an ordered renumber + insert
    # transition.  The migration row must precede the insert so core timeline
    # compilation snapshots the pre-wave occupant at the source address.
    suffix_event = MigrationEvent(
        event_id="test:item-insert-suffix:2-to-3",
        kind="renumber",
        from_address=LegalAddress(path=target),
        to_address=LegalAddress(path=destination),
        effective=source.effective,
        source_statute=source.statute_id,
        witness=rule,
    )
    proved_rows: list[LegalOperation] = []
    proved_pathologies: list[SourcePathology] = []
    emit_apply_group_snapshot_if_allowed(
        ApplyGroupSnapshotRequest(
            state=ReplayState(ir=_body(after_section)),
            group=ApplyGroupState(
                prev_group_key=rop.resolved_group_key_view,
                group_rops=[rop],
                group_path_hint=section_path,
                member_evidence=[
                    dc_replace(evidence, migration_events=(suffix_event,))
                ],
            ),
            amendment_id=source.statute_id,
            source_title="Item suffix insertion",
            amendment_issue_date=None,
            amendment_effective_date=dt.date(2099, 6, 1),
            migration_ledger=None,
        ),
        ApplyGroupSnapshotSinks(
            lo_ops_out=proved_rows,
            source_pathologies_out=proved_pathologies,
        ),
    )
    assert [row.action for row in proved_rows] == [
        StructuralAction.RENUMBER,
        StructuralAction.INSERT,
    ]
    migration_row, insert_row = proved_rows
    assert migration_row.target.path == target
    assert migration_row.destination is not None
    assert migration_row.destination.path == destination
    occurrence_derivation = migration_row.producer_occurrence_derivation
    assert occurrence_derivation is not None
    assert occurrence_derivation.rule_id == (
        FI_SUFFIX_MIGRATION_PARENT_EFFECT_DERIVATION_RULE_ID
    )
    assert occurrence_derivation.parent_action is StructuralAction.INSERT
    assert occurrence_derivation.parent_target.path == target
    assert occurrence_derivation.parent_effect_id == (
        project_operation_identity(insert_row).effect_id
    )
    assert occurrence_derivation.parent_effect_id == (
        project_operation_identity(
            dc_replace(
                insert_row,
                op_id="renamed-parent-compatibility-id",
                sequence=91,
            )
        ).effect_id
    )
    # IR stores Finnish item targets as paragraph nodes; export preserves that
    # canonical address rather than the legacy semantic ``item`` spelling.
    assert insert_row.target.path == target
    assert proved_pathologies == []

    # Producer evidence ordering must not accidentally manufacture composite
    # replay precedence.  The same complete proof in reverse path-state order
    # remains typed non-emission.
    reordered_rows: list[LegalOperation] = []
    reordered_pathologies: list[SourcePathology] = []
    emit_apply_group_snapshot_if_allowed(
        ApplyGroupSnapshotRequest(
            state=ReplayState(ir=_body(after_section)),
            group=ApplyGroupState(
                prev_group_key=rop.resolved_group_key_view,
                group_rops=[rop],
                group_path_hint=section_path,
                member_evidence=[
                    dc_replace(evidence, path_states=tuple(reversed(evidence.path_states)))
                ],
            ),
            amendment_id=source.statute_id,
            source_title="Item suffix insertion",
            amendment_issue_date=None,
            amendment_effective_date=dt.date(2099, 6, 1),
            migration_ledger=None,
        ),
        ApplyGroupSnapshotSinks(
            lo_ops_out=reordered_rows,
            source_pathologies_out=reordered_pathologies,
        ),
    )
    assert reordered_rows == []
    assert [item.detail["reason_code"] for item in reordered_pathologies] == [
        "exact_composite_substep_precedence_unowned"
    ]

    forged_insert = _item("2", "forged inserted value")
    target_key = receipt_address_string(target)
    forged_receipt = dc_replace(
        receipt,
        post_hashes={
            **dict(receipt.post_hashes),
            target_key: structural_subtree_hash(forged_insert),
        },
    )
    forged_target_state = AppliedPathState(
        target,
        old_second,
        forged_insert,
    )
    forged_evidence = dc_replace(
        evidence,
        write_receipt=forged_receipt,
        path_states=(
            forged_target_state,
            evidence.path_states[1],
        ),
        exact_target_state=forged_target_state,
    )
    forged_rows: list[LegalOperation] = []
    forged_pathologies: list[SourcePathology] = []

    emit_apply_group_snapshot_if_allowed(
        ApplyGroupSnapshotRequest(
            state=ReplayState(ir=_body(after_section)),
            group=ApplyGroupState(
                prev_group_key=rop.resolved_group_key_view,
                group_rops=[rop],
                group_path_hint=section_path,
                member_evidence=[forged_evidence],
            ),
            amendment_id=source.statute_id,
            source_title="Item suffix insertion",
            amendment_issue_date=None,
            amendment_effective_date=dt.date(2099, 6, 1),
            migration_ledger=None,
        ),
        ApplyGroupSnapshotSinks(
            lo_ops_out=forged_rows,
            source_pathologies_out=forged_pathologies,
        ),
    )

    assert forged_rows == []
    assert [item.detail["reason_code"] for item in forged_pathologies] == [
        "exact_composite_substep_precedence_unowned"
    ]


def test_apply_group_projects_numeric_replace_as_insert_without_mutating_intent() -> None:
    section_path = (("section", "6"),)
    target = (
        *section_path,
        ("subsection", "1"),
        ("paragraph", "2"),
    )
    resolved_target = (
        *section_path,
        ("subsection", "1"),
        ("item", "2"),
    )
    first = _relabel_paragraph_ir(_item("1", "first"), "1")
    inserted = _relabel_paragraph_ir(
        _item("2", "new second"),
        "2",
    )
    before_section = _section("6", _subsection("1", first))
    after_section = _section(
        "6",
        _subsection("1", first, inserted),
    )
    source_subsection = _subsection(
        "1",
        _item("2", "new second"),
    )
    source = OperationSource(
        statute_id="2099/7",
        effective="2099-07-01",
        raw_text="muutetaan 6 §:n 1 momentin 2 kohta",
    )
    op = AmendmentOp(
        op_id="replace-missing-item-2",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="6",
        target_paragraph=1,
        target_item="2",
        source_statute=source.statute_id,
    )
    op.lo = LegalOperation(
        op_id=op.op_id,
        sequence=5,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=resolved_target),
        source=source,
        parse_witness=ParseWitness(
            rule_id="fi.test.numeric_replace_as_insert"
        ),
        witness_rule_id="fi.test.numeric_replace_as_insert",
    )
    slots = SubsectionSlotMap()
    slots.assign(op, source_subsection)
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=_section("6", source_subsection),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="6",
        target_chapter=None,
        target_address=LegalAddress(path=resolved_target),
        slot_assignment=SubsectionSlotAssignmentResult(
            subsec_map=slots,
            sparse_slot_bindings=(),
            used_subs=(0,),
            unassigned_payload_slots=(),
        ),
        op_source=source,
    )
    rule = RecoveryKind.NUMERIC_ITEM_REPLACE_AS_INSERT.value
    receipt = WriteReceipt(
        op_id=op.op_id,
        helper="test_numeric_replace_as_insert",
        action="replace",
        bound_target_path=target,
        landed_primary_path=target,
        created_paths=(target,),
        recovery_rule_ids=(rule,),
        pre_hashes={receipt_address_string(target): ""},
        post_hashes={
            receipt_address_string(target):
                structural_subtree_hash(inserted)
        },
        divergence_kind=DivergenceKind.EXACT_MATCH,
    )
    audit = ObservedWriteAudit(
        op_id=op.op_id,
        observed_changed_paths=(target,),
        receipt_declared_paths=(target,),
        undeclared_paths=(),
        unobserved_declared_paths=(),
        matched_rule_ids=(rule,),
        audit_status="qualified",
    )
    evidence = AppliedGroupMemberEvidence(
        rop=rop,
        disposition="APPLIED",
        boundary_account=_CLEAR_BOUNDARY,
        write_receipt=receipt,
        write_audit=audit,
        path_states=(AppliedPathState(target, None, inserted),),
        exact_target_state=AppliedPathState(
            target,
            None,
            inserted,
        ),
        apply_sequence=5,
    )

    def _emit(
        member: AppliedGroupMemberEvidence,
    ) -> tuple[list[LegalOperation], list[SourcePathology]]:
        emitted: list[LegalOperation] = []
        pathologies: list[SourcePathology] = []
        emit_apply_group_snapshot_if_allowed(
            ApplyGroupSnapshotRequest(
                state=ReplayState(ir=_body(after_section)),
                group=ApplyGroupState(
                    prev_group_key=member.rop.resolved_group_key_view,
                    group_rops=[member.rop],
                    group_path_hint=section_path,
                    member_evidence=[member],
                ),
                amendment_id=source.statute_id,
                source_title="Numeric replace-as-insert",
                amendment_issue_date=None,
                amendment_effective_date=dt.date(2099, 7, 1),
                migration_ledger=None,
            ),
            ApplyGroupSnapshotSinks(
                lo_ops_out=emitted,
                source_pathologies_out=pathologies,
            ),
        )
        return emitted, pathologies

    emitted, pathologies = _emit(evidence)

    assert len(emitted) == 1
    assert rop.resolved_action_type == "REPLACE"
    assert receipt.action == "replace"
    assert emitted[0].action is StructuralAction.INSERT
    assert emitted[0].target.path == target
    assert emitted[0].payload == inserted
    assert emitted[0].witness_rule_id == rule
    assert emitted[0].execution_authorization is None
    assert pathologies == []

    blocked, blocked_pathologies = _emit(
        dc_replace(
            evidence,
            path_states=(
                AppliedPathState(target, _item("2", "occupied"), inserted),
            ),
            exact_target_state=AppliedPathState(
                target,
                _item("2", "occupied"),
                inserted,
            ),
        )
    )
    assert blocked == []
    assert [
        pathology.detail["reason_code"]
        for pathology in blocked_pathologies
    ] == ["exact_landed_write_pre_hash_mismatch"]


def test_real_numeric_replace_as_insert_witnesses_are_exported_or_typed_refused() -> None:
    operations: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []

    pinned_replay(
        "2010/1207",
        mode="legal_pit",
        stop_before="2018/404",
        quiet=True,
        lo_ops_out=operations,
        source_pathologies_out=pathologies,
    )

    rule = RecoveryKind.NUMERIC_ITEM_REPLACE_AS_INSERT.value
    recovered = [
        operation
        for operation in operations
        if operation.witness_rule_id == rule
    ]
    assert [
        (
            operation.source.statute_id if operation.source else "",
            operation.action,
            operation.target.path[-1],
        )
        for operation in recovered
    ] == [
        (
            "2015/485",
            StructuralAction.INSERT,
            ("paragraph", "15"),
        ),
    ]
    assert all(
        operation.execution_authorization is None
        for operation in recovered
    )
    refusal = [
        pathology
        for pathology in pathologies
        if (
            pathology.code == "FI_TIMELINE_EXPORT_AUTHORITY_UNRESOLVED"
            and pathology.source_statute == "2016/1413"
            and pathology.detail.get("op_id") == "op_0"
        )
    ]
    assert len(refusal) == 1
    assert refusal[0].detail.get("reason_code") == (
        "exact_landed_mutation_boundary_violation"
    )
    assert refusal[0].detail.get("target_path") == (
        ("section", "6"),
        ("subsection", "1"),
        ("paragraph", "19"),
    )
    assert "6 §:n 1 momentin 19 kohta" in str(
        refusal[0].detail.get("source_clause")
    )


def test_real_2020_904_finnish_wording_replaces_section_three() -> None:
    operations: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []

    result = pinned_replay(
        "1969/10",
        oracle_version="20200904",
        mode="legal_pit",
        as_of="2021-01-01",
        quiet=True,
        lo_ops_out=operations,
        source_pathologies_out=pathologies,
    )
    canonical_stages = tuple(entry.stage for entry in result.source_compilation.stages)

    canonical = [
        resolved
        for stage in canonical_stages
        for resolved in stage.value
        if resolved.resolved_source_statute == "2020/904"
    ]
    assert len(canonical) == 1
    assert canonical[0].op.target_version_statute_id == "2015/1688"
    amendment_stages = [
        stage
        for stage in canonical_stages
        if any(
            resolved.resolved_source_statute == "2020/904"
            for resolved in stage.value
        )
    ]
    assert len(amendment_stages) == 1
    admissions = [
        finding
        for finding in amendment_stages[0].findings
        if finding.kind
        == "ELAB.TARGET_VERSION_SELECTOR_LANGUAGE_ADMITTED"
    ]
    assert len(admissions) == 1
    assert (
        admissions[0].detail["rule_id"]
        == FI_TARGET_VERSION_LANGUAGE_ADMISSION_RULE_ID
    )
    assert admissions[0].detail["selected_statute_id"] == "2015/1688"
    assert {
        (
            candidate["cited_statute_id"],
            candidate["language"],
            candidate["source_span"],
        )
        for candidate in admissions[0].detail["candidate_bindings"]
    } == {
        ("2012/372", "sv", (9, 16)),
        ("2015/1688", "fi", (17, 21)),
    }
    assert len(amendment_stages[0].evidence.witnesses) == 1
    source_witness = amendment_stages[0].evidence.witnesses[0]
    assert type(source_witness) is SourceWitness
    assert source_witness.source_role == "fi_source_expression_language"
    assert source_witness.artifact_id == "2020/904"
    assert source_witness.metadata["language"] == "fi"
    assert source_witness.metadata["attribute_value"] == "fin"
    assert (
        source_witness.metadata["admission_rule_id"]
        == FI_TARGET_VERSION_LANGUAGE_ADMISSION_RULE_ID
    )
    canonical_product = result.products.canonical_op_stage
    assert canonical_product is not None
    product_admissions = [
        finding
        for finding in canonical_product.findings
        if finding.kind
        == "ELAB.TARGET_VERSION_SELECTOR_LANGUAGE_ADMITTED"
        and finding.source_statute == "2020/904"
    ]
    assert len(product_admissions) == 1
    product_witnesses = [
        witness
        for witness in canonical_product.evidence.witnesses
        if witness.source_role == "fi_source_expression_language"
        and witness.artifact_id == "2020/904"
    ]
    assert len(product_witnesses) == 1

    matching = [
        operation
        for operation in operations
        if operation.source is not None
        and operation.source.statute_id == "2020/904"
        and operation.target.path == (("section", "3"),)
        and operation.action is StructuralAction.REPLACE
    ]
    assert len(matching) == 1
    assert matching[0].payload is not None
    assert "oikeusministeriön ylläpitämässä verkkopalvelussa" in irnode_to_text(
        matching[0].payload
    )
    selector_findings = [
        row
        for row in result.projection_rows()
        if row.get("source") == "2020/904"
        and isinstance(row.get("detail"), dict)
        and "TARGET_VERSION_SELECTOR"
        in str(row["detail"].get("reason_code") or "")
    ]
    assert selector_findings == []

    section = result.materialized_state.find_section("3")
    assert section is not None
    assert [
        child.label
        for child in section.children
        if child.kind is IRNodeKind.SUBSECTION
    ] == ["1", "2", "3", "4", "5"]
    assert "oikeusministeriön ylläpitämässä verkkopalvelussa" in irnode_to_text(
        section
    )


def test_real_2025_374_item_prefix_write_reaches_pit_timeline() -> None:
    operations: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []

    result = pinned_replay(
        "1969/10",
        oracle_version="20250374",
        mode="legal_pit",
        as_of="2025-07-01",
        quiet=True,
        lo_ops_out=operations,
        source_pathologies_out=pathologies,
    )

    target = (
        ("section", "8"),
        ("subsection", "2"),
        ("paragraph", "6"),
    )
    rows = [
        operation
        for operation in operations
        if operation.source is not None
        and operation.source.statute_id == "2025/374"
        and operation.target.path == target
    ]
    assert len(rows) == 1
    assert rows[0].action is StructuralAction.REPLACE
    assert rows[0].payload is not None
    assert "hyvinvointialueen" in irnode_to_text(rows[0].payload)
    assert not any(
        pathology.code == "FI_TIMELINE_EXPORT_AUTHORITY_UNRESOLVED"
        and pathology.source_statute == "2025/374"
        and pathology.detail.get("op_id") == "op_2"
        for pathology in pathologies
    )

    section = result.materialized_state.find_section("8")
    assert section is not None
    assert "hyvinvointialueen" in irnode_to_text(section)

    expected_subsection_rows = {
        "op_9": (
            (("section", "9b"), ("subsection", "2")),
            StructuralAction.REPLACE,
            "2 000 euroa",
        ),
        "op_10": (
            (("section", "9b"), ("subsection", "3")),
            StructuralAction.REPLACE,
            "2 000 euroa",
        ),
        "op_18": (
            (("section", "9b"), ("subsection", "4")),
            StructuralAction.INSERT,
            "lainan myöntäjä",
        ),
    }
    for op_id, (expected_target, expected_action, expected_text) in (
        expected_subsection_rows.items()
    ):
        matching = [
            operation
            for operation in operations
            if operation.source is not None
            and operation.source.statute_id == "2025/374"
            and operation.target.path == expected_target
            and operation.action is expected_action
        ]
        assert len(matching) == 1, op_id
        assert matching[0].action is expected_action
        assert matching[0].payload is not None
        assert expected_text in irnode_to_text(matching[0].payload)
        assert not any(
            pathology.code == "FI_TIMELINE_EXPORT_AUTHORITY_UNRESOLVED"
            and pathology.source_statute == "2025/374"
            and pathology.detail.get("op_id") == op_id
            for pathology in pathologies
        )

    section_9b = result.materialized_state.find_section("9b")
    assert section_9b is not None
    subsection_text = {
        child.label: irnode_to_text(child)
        for child in section_9b.children
        if child.kind is IRNodeKind.SUBSECTION
    }
    assert list(subsection_text) == ["1", "2", "3", "4", "5", "6"]
    assert "2 000 euroa" in subsection_text["2"]
    assert "2 000 euroa" in subsection_text["3"]
    assert "lainan myöntäjä" in subsection_text["4"]
    assert "ennakkoilmoituksen" in subsection_text["5"]
    assert "tarkempia määräyksiä" in subsection_text["6"]


def test_real_2021_650_multi_facet_subsection_reaches_pit_timeline() -> None:
    operations: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []

    result = pinned_replay(
        "1969/10",
        oracle_version="20250374",
        mode="legal_pit",
        as_of="2025-07-01",
        quiet=True,
        lo_ops_out=operations,
        source_pathologies_out=pathologies,
    )

    target = (("section", "9b"), ("subsection", "1"))
    rows = [
        operation
        for operation in operations
        if operation.source is not None
        and operation.source.statute_id == "2021/650"
        and operation.target.path == target
    ]
    assert len(rows) == 1
    assert rows[0].action is StructuralAction.REPLACE
    assert rows[0].payload is not None
    expected = "Samanaikaisesti toimitettavien aluevaalien ja kuntavaalien"
    assert expected in irnode_to_text(rows[0].payload)
    assert not any(
        pathology.code == "FI_TIMELINE_EXPORT_AUTHORITY_UNRESOLVED"
        and pathology.source_statute == "2021/650"
        and pathology.detail.get("op_id") == "op_3"
        for pathology in pathologies
    )

    section = result.materialized_state.find_section("9b")
    assert section is not None
    subsection = next(
        child
        for child in section.children
        if child.kind is IRNodeKind.SUBSECTION and child.label == "1"
    )
    assert expected in irnode_to_text(subsection)


def test_real_2022_990_renumber_uses_newer_section_snapshot() -> None:
    operations: list[LegalOperation] = []
    result = pinned_replay(
        "2000/812",
        oracle_version="20220990",
        mode="legal_pit",
        as_of="2023-01-01",
        quiet=True,
        lo_ops_out=operations,
    )

    dependent_ops = [
        op
        for op in operations
        if op.source is not None
        and op.source.statute_id == "2022/990"
        and op.target.has_prefix(
            LegalAddress(path=(("chapter", "4"), ("section", "22")))
        )
    ]
    assert len(dependent_ops) == 2
    assert all(
        op.target_version_dependency is not None
        and op.target_version_dependency.source_statute_id == "2022/603"
        for op in dependent_ops
    )

    section = result.materialized_state.find_section("22", "4")
    assert section is not None
    subsection_text = {
        child.label: irnode_to_text(child)
        for child in section.children
        if child.kind is IRNodeKind.SUBSECTION
    }
    assert list(subsection_text) == ["1", "2", "3"]
    assert "poliisilain (872/2011)" in subsection_text["2"]
    assert "hyvinvointialueelle virka-aputehtävän" in subsection_text["3"]
    assert "sosiaalihuollon viranomaiselle virka-aputehtävän" not in (
        subsection_text["3"]
    )


def test_real_1990_811_repeals_and_vacated_chapter_insert_export_exactly() -> None:
    operations: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []

    pinned_replay(
        "1978/38",
        mode="legal_pit",
        stop_before="1994/16",
        quiet=True,
        lo_ops_out=operations,
        source_pathologies_out=pathologies,
    )

    amendment_rows = [
        operation
        for operation in operations
        if operation.source is not None
        and operation.source.statute_id == "1990/811"
    ]
    assert not any(
        row.op_id.startswith("pure_repeal_")
        for row in amendment_rows
    )
    assert not any(
        row.op_id.startswith("landed_recovery_timeline_")
        for row in amendment_rows
    )
    chapter_inserts = [
        row
        for row in amendment_rows
        if row.action is StructuralAction.INSERT
        and row.target.path == (("chapter", "8"),)
    ]
    assert len(chapter_inserts) == 1
    chapter_insert = chapter_inserts[0]
    assert chapter_insert.op_id == "landed_exact_timeline_op_4"
    assert chapter_insert.payload is not None
    assert chapter_insert.payload.kind is IRNodeKind.CHAPTER
    assert chapter_insert.payload.label == "8"
    assert chapter_insert.parse_witness is not None
    assert chapter_insert.parse_witness.rule_id == "fi.insertion_chapter"
    assert (
        "fi.elaboration.complete_payload_after_vacating_relabel.v1"
        in chapter_insert.provenance_tags
    )
    exact_repeal_targets = {
        (("chapter", "2"), ("section", "11")),
        (("chapter", "6"), ("section", "11")),
        (("chapter", "7"), ("section", "25")),
    }
    exact_repeals = [
        row
        for row in amendment_rows
        if row.target.path in exact_repeal_targets
    ]
    assert {row.target.path for row in exact_repeals} == (
        exact_repeal_targets
    )
    assert all(
        row.action is StructuralAction.REPEAL
        and row.payload is None
        and row.parse_witness is not None
        and row.source is not None
        and not row.source.expires
        for row in exact_repeals
    )
    unresolved_primary_ids = {
        pathology.detail.get("op_id")
        for pathology in pathologies
        if pathology.code == "FI_TIMELINE_EXPORT_AUTHORITY_UNRESOLVED"
        and pathology.source_statute == "1990/811"
    }
    assert {"op_1", "op_2", "op_3"}.isdisjoint(
        unresolved_primary_ids
    )
    assert not any(
        pathology.code == "FI_TIMELINE_EXPORT_AUTHORITY_UNRESOLVED"
        and pathology.source_statute == "1990/811"
        for pathology in pathologies
    )


def test_real_2021_1242_bootstrap_emits_exact_chapter_12_section_1() -> None:
    operations: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []

    pinned_replay(
        "1978/38",
        mode="legal_pit",
        quiet=True,
        lo_ops_out=operations,
        source_pathologies_out=pathologies,
    )

    rows = [
        operation
        for operation in operations
        if operation.source is not None
        and operation.source.statute_id == "2021/1242"
        and operation.target.path
        == (("chapter", "12"), ("section", "1"))
    ]
    assert len(rows) == 1
    assert rows[0].action is StructuralAction.INSERT
    assert rows[0].payload is not None
    assert rows[0].payload.kind is IRNodeKind.SECTION
    assert rows[0].payload.label == "1"
    assert rows[0].execution_authorization is None
    assert not any(
        pathology.code == "FI_TIMELINE_EXPORT_AUTHORITY_UNRESOLVED"
        and pathology.source_statute == "2021/1242"
        and pathology.detail.get("op_id") == "op_25"
        for pathology in pathologies
    )


def test_amendment_wide_duplicate_id_withholds_every_group() -> None:
    first_rop, first_evidence = _landed_section_insert_fixture(
        "31",
        op_id="duplicate-across-groups",
    )
    second_rop, second_evidence = _landed_section_insert_fixture(
        "32",
        op_id="duplicate-across-groups",
    )
    account = AmendmentOpIdPopulationAccount.from_resolved(
        [first_rop, second_rop]
    )
    assert not account.valid
    rows: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []

    for rop, evidence in (
        (first_rop, first_evidence),
        (second_rop, second_evidence),
    ):
        after_node = evidence.path_states[0].after_node
        target_address = rop.resolved_target_address
        assert after_node is not None
        assert target_address is not None
        emit_apply_group_snapshot_if_allowed(
            ApplyGroupSnapshotRequest(
                state=ReplayState(ir=_body(after_node)),
                group=ApplyGroupState(
                    prev_group_key=rop.resolved_group_key_view,
                    group_rops=[rop],
                    group_path_hint=tuple(target_address.path),
                    member_evidence=[evidence],
                    amendment_op_id_account=account,
                ),
                amendment_id="2099/1",
                source_title="Duplicate identity",
                amendment_issue_date=None,
                amendment_effective_date=dt.date(2099, 1, 1),
                migration_ledger=None,
            ),
            ApplyGroupSnapshotSinks(
                lo_ops_out=rows,
                source_pathologies_out=pathologies,
            ),
        )

    assert rows == []
    assert [
        pathology.detail["reason_code"] for pathology in pathologies
    ] == [
        "timeline_export_amendment_op_id_duplicate",
        "timeline_export_amendment_op_id_duplicate",
    ]


def test_amendment_wide_blank_id_withholds_group() -> None:
    rop, evidence = _landed_section_insert_fixture("33", op_id="")
    account = AmendmentOpIdPopulationAccount.from_resolved([rop])
    assert account.blank_positions == (0,)
    rows: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []
    after_node = evidence.path_states[0].after_node
    target_address = rop.resolved_target_address
    assert after_node is not None
    assert target_address is not None

    emit_apply_group_snapshot_if_allowed(
        ApplyGroupSnapshotRequest(
            state=ReplayState(ir=_body(after_node)),
            group=ApplyGroupState(
                prev_group_key=rop.resolved_group_key_view,
                group_rops=[rop],
                group_path_hint=tuple(target_address.path),
                member_evidence=[evidence],
                amendment_op_id_account=account,
            ),
            amendment_id="2099/1",
            source_title="Blank identity",
            amendment_issue_date=None,
            amendment_effective_date=dt.date(2099, 1, 1),
            migration_ledger=None,
        ),
        ApplyGroupSnapshotSinks(
            lo_ops_out=rows,
            source_pathologies_out=pathologies,
        ),
    )

    assert rows == []
    assert [pathology.detail["reason_code"] for pathology in pathologies] == [
        "timeline_export_amendment_op_id_blank"
    ]


def test_primary_repeal_ownership_blocks_raw_kumotaan_reach_back() -> None:
    target = LegalAddress(
        path=(("chapter", "2"), ("section", "11"))
    )
    state = ReplayState(
        ir=_body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="2",
                children=(_section("11", _content("live")),),
            )
        )
    )
    rows: list[LegalOperation] = []

    result = _inject_pure_kumotaan_repeal_ops(
        rows,
        amendment_id="2099/11",
        source_title="Raw fallback attempt",
        amendment_issue_date=None,
        kumotaan_labels=["11"],
        chap_map_sets={"2": {"11"}},
        amendment_effective_date=dt.date(2099, 1, 1),
        state=state,
        source_raw_text="kumotaan 2 luvun 11 §",
        primary_accounted_repeal_targets=(target,),
    )

    assert rows == []
    assert result.injected == ()


def test_primary_repeal_address_aliases_preserve_item_labels_and_wrappers() -> None:
    section = (("section", "5"), ("subsection", "1"))
    assert _primary_repeal_owns_candidate(
        LegalAddress(path=(*section, ("paragraph", "i"))),
        (LegalAddress(path=(*section, ("item", "i"))),),
    )
    assert not _primary_repeal_owns_candidate(
        LegalAddress(path=(*section, ("paragraph", "i"))),
        (LegalAddress(path=(*section, ("item", "1"))),),
    )
    assert _primary_repeal_owns_candidate(
        LegalAddress(
            path=(
                *section,
                ("paragraph", "a"),
                ("subparagraph", "i"),
            )
        ),
        (
            LegalAddress(
                path=(
                    *section,
                    ("item", "a"),
                    ("subitem", "i"),
                )
            ),
        ),
    )
    assert not _primary_repeal_owns_candidate(
        LegalAddress(
            path=(
                ("hcontainer", "schedule-a"),
                *section,
                ("paragraph", "i"),
            )
        ),
        (LegalAddress(path=(*section, ("item", "i"))),),
    )


def test_kumotaan_candidate_account_is_exact_scoped_and_uses_declared_date() -> None:
    state = ReplayState(
        ir=_body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="1",
                children=(_section("5", _content("one")),),
            ),
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="2",
                children=(_section("5", _content("two")),),
            ),
        )
    )
    ch1 = LegalAddress(
        path=(("chapter", "1"), ("section", "5"))
    )
    ch2 = LegalAddress(
        path=(("chapter", "2"), ("section", "5"))
    )
    account = _build_kumotaan_target_candidate_account(
        labels=["5"],
        chapter_section_map={"1": {"5"}, "2": {"5"}},
        state=state,
        amendment_id="2099/5",
        default_effective_date=dt.date(2099, 1, 1),
        primary_ownership=(),
    )
    expected = {
        (candidate.accepted_address, candidate.effective_date)
        for candidate in account.accepted
    }
    assert expected == {
        (ch1, dt.date(2099, 1, 1)),
        (ch2, dt.date(2099, 1, 1)),
    }
    ambiguous = _build_kumotaan_target_candidate_account(
        labels=["5"],
        chapter_section_map=None,
        state=state,
        amendment_id="2099/5",
        default_effective_date=dt.date(2099, 1, 1),
        primary_ownership=(
            PrimaryTimelineOwnership(
                op_id="owner-ch2",
                action=OpType.REPEAL,
                target=ch2,
            ),
        ),
    )
    assert len(ambiguous.candidates) == 1
    assert (
        ambiguous.candidates[0].target_status
        is KumotaanTargetStatus.AMBIGUOUS
    )
    assert ambiguous.candidates[0].candidate_addresses == (ch1, ch2)

    exact_scoped = _build_kumotaan_target_candidate_account(
        labels=["5"],
        chapter_section_map={"1": {"5"}},
        state=state,
        amendment_id="2099/5",
        default_effective_date=dt.date(2099, 1, 1),
        primary_ownership=(),
    )
    assert exact_scoped.candidates[0].target_status is (
        KumotaanTargetStatus.UNIQUE
    )
    assert exact_scoped.candidates[0].effective_date == (
        dt.date(2099, 1, 1)
    )


@pytest.mark.parametrize(
    ("owners", "identity_account", "expected_reasons"),
    (
        (
            (
                PrimaryTimelineOwnership(
                    op_id=None,
                    action=OpType.REPEAL,
                    target=LegalAddress(path=(("section", "5"),)),
                ),
            ),
            AmendmentOpIdPopulationAccount(
                op_ids=("",),
                blank_positions=(0,),
            ),
            {
                "amendment_op_id_population_contains_blank",
                "owner_op_id_blank",
            },
        ),
        (
            (
                PrimaryTimelineOwnership(
                    op_id="",
                    action=OpType.REPEAL,
                    target=LegalAddress(path=(("section", "5"),)),
                ),
            ),
            AmendmentOpIdPopulationAccount(
                op_ids=("",),
                blank_positions=(0,),
            ),
            {
                "amendment_op_id_population_contains_blank",
                "owner_op_id_blank",
            },
        ),
        (
            tuple(
                PrimaryTimelineOwnership(
                    op_id="duplicate-owner",
                    action=OpType.REPEAL,
                    target=LegalAddress(path=(("section", "5"),)),
                )
                for _ in range(2)
            ),
            AmendmentOpIdPopulationAccount(
                op_ids=("duplicate-owner", "duplicate-owner"),
                duplicate_ids=(("duplicate-owner", (0, 1)),),
            ),
            {
                "amendment_op_id_population_contains_duplicate",
                "owner_op_id_duplicate",
            },
        ),
        (
            (
                PrimaryTimelineOwnership(
                    op_id="valid-owner",
                    action=OpType.REPEAL,
                    target=LegalAddress(path=(("section", "5"),)),
                ),
            ),
            AmendmentOpIdPopulationAccount(
                op_ids=("valid-owner", "duplicate-elsewhere", "duplicate-elsewhere"),
                duplicate_ids=(("duplicate-elsewhere", (1, 2)),),
            ),
            {"amendment_op_id_population_contains_duplicate"},
        ),
    ),
)
def test_kumotaan_owned_candidate_requires_amendment_wide_identity_proof(
    owners: tuple[PrimaryTimelineOwnership, ...],
    identity_account: AmendmentOpIdPopulationAccount,
    expected_reasons: set[str],
) -> None:
    account = _build_kumotaan_target_candidate_account(
        labels=["5"],
        chapter_section_map=None,
        state=ReplayState(ir=_body(_section("5", _content("live")))),
        amendment_id="2099/5",
        default_effective_date=dt.date(2099, 1, 1),
        primary_ownership=owners,
        amendment_op_id_account=identity_account,
    )

    assert account.accepted == ()
    assert len(account.candidates) == 1
    candidate = account.candidates[0]
    assert candidate.target_status is (
        KumotaanTargetStatus.OWNERSHIP_IDENTITY_UNRESOLVED
    )
    assert set(candidate.identity_reason_codes) == expected_reasons
    assert candidate.accepted_address == LegalAddress(
        path=(("section", "5"),)
    )


def test_kumotaan_owned_candidate_accepts_unique_nonblank_identity() -> None:
    target = LegalAddress(path=(("section", "5"),))
    account = _build_kumotaan_target_candidate_account(
        labels=["5"],
        chapter_section_map=None,
        state=ReplayState(ir=_body(_section("5", _content("live")))),
        amendment_id="2099/5",
        default_effective_date=dt.date(2099, 1, 1),
        primary_ownership=(
            PrimaryTimelineOwnership(
                op_id="valid-owner",
                action=OpType.REPEAL,
                target=target,
            ),
        ),
        amendment_op_id_account=AmendmentOpIdPopulationAccount(
            op_ids=("valid-owner",),
        ),
    )

    assert account.accepted == ()
    assert (
        account.candidates[0].target_status
        is KumotaanTargetStatus.OWNED
    )
    assert account.candidates[0].owner_op_ids == ("valid-owner",)


def test_primary_timeline_ownership_uses_resolved_action_not_mutable_shell() -> None:
    op = AmendmentOp(
        op_id="canonical-repeal",
        op_type=OpType.REPEAL,
        target_unit_kind="section",
        target_section="5",
    )
    resolved = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="5",
        target_chapter=None,
        target_address=LegalAddress(path=(("section", "5"),)),
    )
    op.op_type = OpType.REPLACE

    ownership = PrimaryTimelineOwnership.from_resolved([resolved])

    assert ownership[0].action is OpType.REPEAL
    assert resolved.op.op_type is OpType.REPLACE


def test_real_sparse_omission_merge_refines_coarse_diff_to_exact_receipt(
    monkeypatch,
) -> None:
    captured: list[AppliedGroupMemberEvidence] = []
    original = apply_group_replay.emit_granular_subsection_timeline_ops

    def _capture(*args, **kwargs):
        if args[3] == "1998/1225":
            captured.extend(kwargs.get("apply_evidence", ()))
        return original(*args, **kwargs)

    monkeypatch.setattr(
        apply_group_replay,
        "emit_granular_subsection_timeline_ops",
        _capture,
    )
    pinned_replay(
        "1996/1200",
        mode="official_consolidation",
        quiet=True,
    )

    assert len(captured) == 1
    receipt = captured[0].write_receipt
    assert receipt is not None
    target = (("section", "9"), ("subsection", "1"))
    assert receipt.bound_target_path == target
    assert receipt.landed_primary_path == target
    assert receipt.replaced_paths == (target,)
    assert receipt.created_paths == ()
    assert receipt.consumed_paths == ()
    assert captured[0].exact_target_state is not None
    assert captured[0].exact_target_state.path == target


def test_real_2008_342_mixed_group_projects_intro_and_exact_peers() -> None:
    operations: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []

    pinned_replay(
        "1987/990",
        mode="official_consolidation",
        stop_before="2008/725",
        quiet=True,
        lo_ops_out=operations,
        source_pathologies_out=pathologies,
    )

    section_path = (("chapter", "5"), ("section", "21"))
    subsection_path = (*section_path, ("subsection", "1"))
    section_21_rows = {
        operation.op_id: operation
        for operation in operations
        if operation.source is not None
        and operation.source.statute_id == "2008/342"
        and (
            operation.target.path == section_path
            or operation.target.path[:3] == subsection_path
        )
    }
    assert set(section_21_rows) == {
        "exact_descendant_timeline_op_26",
        "exact_descendant_timeline_op_27",
        "exact_descendant_timeline_op_28",
    }
    assert section_21_rows[
        "exact_descendant_timeline_op_26"
    ].target.path[-1] == ("intro", "")
    assert section_21_rows[
        "exact_descendant_timeline_op_26"
    ].payload is not None
    assert section_21_rows[
        "exact_descendant_timeline_op_26"
    ].payload.kind is IRNodeKind.INTRO
    assert section_21_rows[
        "exact_descendant_timeline_op_27"
    ].target.path[-1] == ("paragraph", "1")
    assert section_21_rows[
        "exact_descendant_timeline_op_28"
    ].target.path[-1] == ("paragraph", "7")
    assert [
        (
            pathology.detail.get("op_id"),
            pathology.detail.get("reason_code"),
        )
        for pathology in pathologies
        if pathology.code == "FI_TIMELINE_EXPORT_AUTHORITY_UNRESOLVED"
        and pathology.source_statute == "2008/342"
        and pathology.detail.get("op_id") in {"op_26", "op_27", "op_28"}
    ] == []


def test_timeline_export_plan_prefers_exact_descendant_for_fragmentary_item_group() -> None:
    op = AmendmentOp(
        op_id="replace-section-2-subsection-1-item-13",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="2",
        target_paragraph=1,
        target_item="13",
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=_section("2", _subsection("1", _item("13", "new item 13"))),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="2",
        target_chapter=None,
        target_address=LegalAddress(
            path=(("section", "2"), ("subsection", "1"), ("item", "13"))
        ),
        payload_completeness=PayloadCompletenessWitness(
            kind="fragmentary",
            reasons=("unassigned_sparse_payload_slots",),
            tail_policy="preserve_unstated_tail",
        ),
    )

    plan = classify_timeline_export_plan([rop], target_unit_kind="section")

    assert plan.mode is TimelineExportMode.EXACT_DESCENDANT_OPS
    assert plan.exact_descendant_targets == ("section:2/subsection:1/item:13",)


def test_timeline_export_plan_preserves_typed_dotted_subitem_address() -> None:
    source = OperationSource(
        statute_id="2099/2",
        enacted="2099-01-01",
        effective="2099-01-02",
        raw_text="kumotaan 2 §:n 1.3.2. kohta",
    )
    subitem = IRNode(
        kind=IRNodeKind.SUBPARAGRAPH,
        label="2",
        children=(_content("dotted payload"),),
    )
    payload = _section(
        "2",
        _subsection(
            "1",
            IRNode(kind=IRNodeKind.PARAGRAPH, label="3", children=(subitem,)),
        ),
    )
    op = AmendmentOp(
        op_id="repeal-dotted-subitem",
        op_type=OpType.REPEAL,
        target_unit_kind="section",
        target_section="2",
        target_paragraph=1,
        target_item="32",
        target_subitem="2",
        source_statute=source.statute_id,
        lo=LegalOperation(
            op_id="repeal-dotted-subitem",
            sequence=1,
            action=StructuralAction.REPEAL,
            target=LegalAddress(
                path=(
                    ("section", "2"),
                    ("subsection", "1"),
                    ("item", "3"),
                    ("subitem", "2"),
                )
            ),
            source=source,
            witness_rule_id="fi.johtolause.dotted_subprovision_source_proof.v1",
        ),
        witness_rule_id="fi.johtolause.dotted_subprovision_source_proof.v1",
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=payload,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="2",
        target_chapter=None,
        target_address=LegalAddress(
            path=(
                ("section", "2"),
                ("subsection", "1"),
                ("item", "3"),
                ("subitem", "2"),
            )
        ),
        op_source=source,
        payload_completeness=PayloadCompletenessWitness(
            kind="fragmentary",
            reasons=("unassigned_sparse_payload_slots",),
            tail_policy="preserve_unstated_tail",
        ),
    )

    exact = resolve_exact_descendant_target(rop)
    assert exact is not None
    assert exact.kind == "subitem"
    assert exact.item_label == "3"
    assert exact.subitem_label == "2"
    plan = classify_timeline_export_plan([rop], target_unit_kind="section")
    assert plan.mode is TimelineExportMode.EXACT_DESCENDANT_OPS
    assert plan.exact_descendant_targets == (
        "section:2/subsection:1/item:3/subitem:2",
    )


def test_apply_source_does_not_invent_effective_date_from_issue_date() -> None:
    op = AmendmentOp(
        op_id="undated-item",
        op_type=OpType.REPEAL,
        target_unit_kind="section",
        target_section="2",
        target_paragraph=1,
        target_item="d",
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="2",
        target_chapter=None,
        target_address=LegalAddress(
            path=(("section", "2"), ("subsection", "1"), ("item", "d"))
        ),
        op_source=OperationSource(
            statute_id="2099/1",
            enacted="2099-01-01",
            effective="",
        ),
    )

    enriched = _with_amendment_temporal_source(
        rop,
        amendment_id="2099/1",
        source_title="Undated amendment",
        amendment_issue_date=dt.date(2099, 1, 1),
        amendment_effective_date=None,
    )

    assert enriched.resolved_op_source is not None
    assert enriched.resolved_op_source.enacted == "2099-01-01"
    assert enriched.resolved_op_source.effective == ""


def test_apply_source_fill_updates_matching_canonical_operation_source() -> None:
    source = OperationSource(statute_id="2099/2")
    op = AmendmentOp(
        op_id="fill-source",
        op_type=OpType.REPEAL,
        target_unit_kind="section",
        target_section="2",
        source_statute=source.statute_id,
    )
    op.lo = LegalOperation(
        op_id=op.op_id,
        sequence=0,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=(("section", "2"),)),
        source=source,
        parse_witness=ParseWitness(rule_id="fi.test.source_fill"),
        witness_rule_id="fi.test.source_fill",
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="2",
        target_chapter=None,
        target_address=op.lo.target,
        op_source=source,
    )

    enriched = _with_amendment_temporal_source(
        rop,
        amendment_id="2099/2",
        source_title="Filled title",
        amendment_issue_date=dt.date(2099, 2, 1),
        amendment_effective_date=dt.date(2099, 3, 1),
    )

    assert enriched.resolved_op_source is not None
    assert enriched.op.lo is not None
    assert enriched.op.lo.source == enriched.resolved_op_source
    assert enriched.resolved_op_source.title == "Filled title"
    assert enriched.resolved_op_source.enacted == "2099-02-01"
    assert enriched.resolved_op_source.effective == "2099-03-01"


def test_apply_source_fill_does_not_erase_preexisting_source_conflict() -> None:
    resolved_source = OperationSource(
        statute_id="2099/2",
        effective="2099-03-01",
        branch_id="resolved",
    )
    template_source = dc_replace(
        resolved_source,
        effective="2099-03-02",
        branch_id="template",
    )
    op = AmendmentOp(
        op_id="conflicting-source",
        op_type=OpType.REPEAL,
        target_unit_kind="section",
        target_section="2",
        source_statute=resolved_source.statute_id,
    )
    op.lo = LegalOperation(
        op_id=op.op_id,
        sequence=0,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=(("section", "2"),)),
        source=template_source,
        parse_witness=ParseWitness(rule_id="fi.test.source_conflict"),
        witness_rule_id="fi.test.source_conflict",
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="2",
        target_chapter=None,
        target_address=op.lo.target,
        op_source=resolved_source,
    )

    enriched = _with_amendment_temporal_source(
        rop,
        amendment_id="2099/2",
        source_title="Filled title",
        amendment_issue_date=None,
        amendment_effective_date=None,
    )

    assert enriched.resolved_op_source is not None
    assert enriched.op.lo is not None
    assert enriched.op.lo.source == template_source
    assert enriched.op.lo.source != enriched.resolved_op_source


def _lowering_whole_unit_op(
    unit_kind: TargetUnitKind,
    label: str,
    *,
    op_id: str = "whole-unit",
    paragraph: int | None = None,
) -> AmendmentOp:
    source = OperationSource(statute_id="2099/4")
    op = AmendmentOp(
        op_id=op_id,
        op_type=OpType.REPLACE,
        target_unit_kind=unit_kind,
        target_section=label,
        target_paragraph=paragraph,
        source_statute=source.statute_id,
    )
    path = ((unit_kind, label),)
    if paragraph is not None:
        path += (("subsection", str(paragraph)),)
    op.lo = LegalOperation(
        op_id=op_id,
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=path),
        source=source,
        parse_witness=ParseWitness(rule_id="fi.test.whole_unit_lowering"),
        witness_rule_id="fi.test.whole_unit_lowering",
    )
    return op


def _lower_whole_unit_fixture(
    op: AmendmentOp,
    payload: IRNode,
    completeness: PayloadCompletenessWitness,
    *,
    group_ops: tuple[AmendmentOp, ...] | None = None,
    live_node: IRNode | None = None,
):
    target_segment = op.target_selector.relative_path[0]
    unit_kind = cast(TargetUnitKind, target_segment.kind)
    target = target_segment.label
    return lower_group(
        LowerGroupRequest(
            target_ctx=TargetContext(
                target_unit_kind=unit_kind,
                target_norm=target,
                target_chapter=None,
                node_path=(
                    ((unit_kind, target),)
                    if live_node is not None
                    else None
                ),
                parent_path=None,
                live_node=live_node,
                parent_node=None,
                sibling_labels=(),
                subsection_slots=(),
            ),
            elaborated=ElaboratedGroup(
                muutos_ir=payload,
                cross_ir=None,
                group_ops=group_ops or (op,),
                remapped_target_norm=target,
                slot_assignment=None,
                source_pathologies=(),
                payload_completeness=completeness,
            ),
        )
    ).output


def test_lower_group_binds_only_singleton_complete_whole_unit_payloads() -> None:
    complete = PayloadCompletenessWitness(
        kind="complete",
        reasons=("no_sparse_or_fragmentary_signals",),
        tail_policy="replace_if_target_scope_requires",
    )
    kind_by_unit: dict[TargetUnitKind, IRNodeKind] = {
        "section": IRNodeKind.SECTION,
        "chapter": IRNodeKind.CHAPTER,
        "part": IRNodeKind.PART,
    }
    for unit_kind, node_kind in kind_by_unit.items():
        op = _lowering_whole_unit_op(unit_kind, "4")
        payload = IRNode(kind=node_kind, label="4")
        lowered = _lower_whole_unit_fixture(
            op,
            payload,
            complete,
            live_node=payload,
        )
        assert len(lowered) == 1
        assert lowered[0].op.lo is not None
        assert lowered[0].op.lo.payload == payload
        if unit_kind == "section":
            assert lowered[0].op.lo.snapshot_ownership == "complete_subtree"
            assert "lawvm_tail_policy" not in payload.attrs

    absent_section = _lowering_whole_unit_op("section", "4")
    absent_payload = IRNode(kind=IRNodeKind.SECTION, label="4")
    absent_lowered = _lower_whole_unit_fixture(
        absent_section,
        absent_payload,
        complete,
    )
    assert len(absent_lowered) == 1
    assert absent_lowered[0].op.lo is not None
    assert absent_lowered[0].op.lo.payload == absent_payload

    hostile_payload = dc_replace(
        absent_payload,
        attrs={"lawvm_tail_policy": "preserve_unstated_tail"},
    )
    hostile_lowered = _lower_whole_unit_fixture(
        _lowering_whole_unit_op("section", "4"),
        hostile_payload,
        complete,
        live_node=absent_payload,
    )
    assert len(hostile_lowered) == 1
    assert hostile_lowered[0].op.lo is not None
    assert hostile_lowered[0].op.lo.payload == hostile_payload

    base = _lowering_whole_unit_op("section", "4")
    section_payload = _section("4", _content("payload"))
    companion = _lowering_whole_unit_op(
        "section",
        "4",
        op_id="companion",
    )
    fragmentary = dc_replace(complete, kind="fragmentary")
    descendant = _lowering_whole_unit_op(
        "section",
        "4",
        paragraph=1,
    )
    prebound = _lowering_whole_unit_op(
        "section",
        "4",
        op_id="prebound-conflict",
    )
    assert prebound.lo is not None
    prebound.lo = dc_replace(
        prebound.lo,
        payload=_section("4", _content("different canonical payload")),
    )
    negative_rows = (
        _lower_whole_unit_fixture(
            base,
            section_payload,
            complete,
            group_ops=(base, companion),
        ),
        _lower_whole_unit_fixture(base, section_payload, fragmentary),
        _lower_whole_unit_fixture(descendant, section_payload, complete),
        _lower_whole_unit_fixture(
            base,
            IRNode(kind=IRNodeKind.CHAPTER, label="4"),
            complete,
        ),
        _lower_whole_unit_fixture(
            base,
            _section("5", _content("wrong label")),
            complete,
        ),
    )
    for rows in negative_rows:
        assert rows
        assert all(
            row.op.lo is not None and row.op.lo.payload is None
            for row in rows
        )
    prebound_rows = _lower_whole_unit_fixture(
        prebound,
        section_payload,
        complete,
    )
    assert prebound_rows
    assert all(
        row.op.lo is not None
        and row.op.lo.payload
        == _section("4", _content("different canonical payload"))
        for row in prebound_rows
    )


def test_timeline_export_plan_does_not_treat_payload_completeness_as_authority() -> None:
    op = AmendmentOp(
        op_id="replace-section-20",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="20",
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=_section("20", _subsection("1", _content("complete text"))),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="20",
        target_chapter=None,
        target_address=LegalAddress(path=(("section", "20"),)),
        payload_completeness=PayloadCompletenessWitness(
            kind="complete",
            reasons=("whole_section_payload",),
            tail_policy="replace_if_target_scope_requires",
        ),
    )

    plan = classify_timeline_export_plan([rop], target_unit_kind="section")

    assert plan.mode is TimelineExportMode.RECEIPT_DIRECTED_OPS
    assert plan.reasons == (
        "requires_landed_receipt_audit_and_path_state",
    )


def test_timeline_export_plan_does_not_parent_snapshot_complete_temporary_section() -> None:
    op = AmendmentOp(
        op_id="temporary-section-5",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="5",
        is_temporary=True,
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=_section("5", _subsection("1", _content("temporary text"))),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="5",
        target_chapter=None,
        target_address=LegalAddress(path=(("section", "5"),)),
        payload_completeness=PayloadCompletenessWitness(
            kind="complete",
            reasons=("temporary_whole_section_payload",),
            tail_policy="replace_if_target_scope_requires",
        ),
    )

    plan = classify_timeline_export_plan([rop], target_unit_kind="section")

    assert plan.mode is TimelineExportMode.RECEIPT_DIRECTED_OPS
    assert plan.reasons == (
        "requires_landed_receipt_audit_and_path_state",
    )


def test_timeline_export_plan_keeps_temporary_subsection_at_exact_target() -> None:
    op = AmendmentOp(
        op_id="temporary-section-5-subsection-2",
        op_type=OpType.INSERT,
        target_unit_kind="section",
        target_section="5",
        target_paragraph=2,
        is_temporary=True,
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=_section("5", _subsection("2", _content("temporary text"))),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="5",
        target_chapter=None,
        target_address=LegalAddress(
            path=(("section", "5"), ("subsection", "2"))
        ),
    )

    plan = classify_timeline_export_plan([rop], target_unit_kind="section")

    assert plan.mode is TimelineExportMode.EXACT_DESCENDANT_OPS
    assert plan.exact_descendant_targets == ("section:5/subsection:2",)


def test_apply_group_exports_temporary_subsection_without_parent_snapshot() -> None:
    base_ir = _body(_section("5", _subsection("1", _content("stable sibling"))))
    live_ir = _body(
        _section(
            "5",
            _subsection("1", _content("stable sibling")),
            _subsection("2", _content("temporary text")),
        )
    )
    source = OperationSource(
        statute_id="2010/1172",
        effective="2011-01-01",
        expires="2015-01-01",
        raw_text="lisätään 5 §:ään väliaikaisesti uusi 2 momentti",
    )
    op = AmendmentOp(
        op_id="temporary-section-5-subsection-2",
        op_type=OpType.INSERT,
        target_unit_kind="section",
        target_section="5",
        target_paragraph=2,
        source_statute="2010/1172",
        is_temporary=True,
    )
    parse_witness = ParseWitness(rule_id="fi.test.temporary_subsection")
    op.lo = LegalOperation(
        op_id=op.op_id,
        sequence=7,
        action=StructuralAction.INSERT,
        target=LegalAddress(
            path=(("section", "5"), ("subsection", "2"))
        ),
        source=source,
        witness_rule_id="fi.test.temporary_subsection",
        parse_witness=parse_witness,
        raw_text="lisätään 5 §:ään väliaikaisesti uusi 2 momentti",
    )
    assigned_subsection = _subsection("2", _content("temporary text"))
    slot_map = SubsectionSlotMap()
    slot_map.assign(op, assigned_subsection)
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=_section("5", assigned_subsection),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="5",
        target_chapter=None,
        target_address=LegalAddress(
            path=(("section", "5"), ("subsection", "2"))
        ),
        slot_assignment=SubsectionSlotAssignmentResult(
            subsec_map=slot_map,
            sparse_slot_bindings=(),
            used_subs=(0,),
            unassigned_payload_slots=(),
        ),
        op_source=source,
    )
    group = ApplyGroupState(
        prev_group_key=rop.resolved_group_key_view,
        group_rops=[rop],
        group_path_hint=(("section", "5"),),
        member_evidence=[
            _clean_exact_write_evidence(
                rop,
                (("section", "5"), ("subsection", "2")),
            )
        ],
    )
    emitted: list[LegalOperation] = []

    emit_apply_group_snapshot_if_allowed(
        ApplyGroupSnapshotRequest(
            state=ReplayState(ir=live_ir),
            group=group,
            amendment_id="2010/1172",
            source_title="Temporary subsection",
            amendment_issue_date=None,
            amendment_effective_date=None,
            migration_ledger=None,
        ),
        ApplyGroupSnapshotSinks(
            lo_ops_out=emitted,
            source_pathologies_out=[],
        ),
    )

    assert len(emitted) == 1
    assert emitted[0].op_id == (
        "exact_descendant_timeline_temporary-section-5-subsection-2"
    )
    assert emitted[0].target.path == (
        ("section", "5"),
        ("subsection", "2"),
    )
    assert emitted[0].source is not None
    assert emitted[0].source.expires == "2015-01-01"
    assert emitted[0].parse_witness is parse_witness
    assert emitted[0].witness_rule_id == "fi.test.temporary_subsection"
    assert emitted[0].raw_text == (
        "lisätään 5 §:ään väliaikaisesti uusi 2 momentti"
    )
    assert all(op.target.path != (("section", "5"),) for op in emitted)


def test_apply_group_stages_same_slot_rows_without_local_precedence() -> None:
    target_path = (("section", "5"), ("subsection", "1"))
    source = OperationSource(
        statute_id="2099/5",
        effective="2099-05-01",
        raw_text="two incompatible replacements name the same subsection",
    )

    def _replacement(
        op_id: str,
        text: str,
        *,
        expires: str = "",
        branch_id: str = "",
    ) -> tuple[ResolvedOp, AppliedGroupMemberEvidence]:
        payload = _subsection("1", _content(text))
        row_source = dc_replace(
            source,
            expires=expires,
            branch_id=branch_id,
        )
        op = AmendmentOp(
            op_id=op_id,
            op_type=OpType.REPLACE,
            target_unit_kind="section",
            target_section="5",
            target_paragraph=1,
            source_statute="2099/5",
        )
        op.lo = LegalOperation(
            op_id=op_id,
            sequence=0,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=target_path),
            payload=payload,
            source=row_source,
            parse_witness=ParseWitness(
                rule_id="fi.test.same_effective_conflict"
            ),
            witness_rule_id="fi.test.same_effective_conflict",
        )
        slots = SubsectionSlotMap()
        slots.assign(op, payload)
        rop = ResolvedOp.from_amendment_op(
            op,
            muutos_ir=_section("5", payload),
            cross_ir=None,
            target_unit_kind="section",
            target_norm="5",
            target_chapter=None,
            target_address=LegalAddress(path=target_path),
            slot_assignment=SubsectionSlotAssignmentResult(
                subsec_map=slots,
                sparse_slot_bindings=(),
                used_subs=(0,),
                unassigned_payload_slots=(),
            ),
            op_source=row_source,
        )
        return rop, _clean_exact_write_evidence(
            rop,
            target_path,
        )

    first = _replacement("same-slot-a", "first payload")
    second = _replacement("same-slot-b", "second payload")
    pathology_orders: list[tuple[str, ...]] = []
    for ordered in ((first, second), (second, first)):
        rows: list[LegalOperation] = []
        pathologies: list[SourcePathology] = []
        rops = [item[0] for item in ordered]
        evidence = [item[1] for item in ordered]
        emit_apply_group_snapshot_if_allowed(
            ApplyGroupSnapshotRequest(
                state=ReplayState(
                    ir=_body(
                        _section(
                            "5",
                            _subsection(
                                "1",
                                _content("second payload"),
                            ),
                        )
                    )
                ),
                group=ApplyGroupState(
                    prev_group_key=rops[0].resolved_group_key_view,
                    group_rops=rops,
                    group_path_hint=(("section", "5"),),
                    member_evidence=evidence,
                ),
                amendment_id="2099/5",
                source_title="Conflicting replacements",
                amendment_issue_date=None,
                amendment_effective_date=dt.date(2099, 5, 1),
                migration_ledger=None,
            ),
            ApplyGroupSnapshotSinks(
                lo_ops_out=rows,
                source_pathologies_out=pathologies,
            ),
        )

        assert {
            row.op_id for row in rows
        } == {
            "exact_descendant_timeline_same-slot-a",
            "exact_descendant_timeline_same-slot-b",
        }
        assert pathologies == []
        pathology_orders.append(
            tuple(
                str(item.detail["op_id"])
                for item in pathologies
            )
        )
    assert pathology_orders == [(), ()]

    with pytest.raises(
        RuntimeError,
        match="FI_TIMELINE_EXPORT_SINK_PAIR_REQUIRED",
    ):
        emit_apply_group_snapshot_if_allowed(
            ApplyGroupSnapshotRequest(
                state=ReplayState(ir=_body()),
                group=ApplyGroupState(
                    prev_group_key=first[0].resolved_group_key_view,
                    group_rops=[first[0], second[0]],
                    group_path_hint=(("section", "5"),),
                    member_evidence=[first[1], second[1]],
                ),
                amendment_id="2099/5",
                source_title="Conflicting replacements",
                amendment_issue_date=None,
                amendment_effective_date=dt.date(2099, 5, 1),
                migration_ledger=None,
            ),
            ApplyGroupSnapshotSinks(lo_ops_out=[]),
        )

    duplicate_a = _replacement("same-slot-duplicate-a", "same payload")
    duplicate_b = _replacement("same-slot-duplicate-b", "same payload")
    duplicate_rows: list[LegalOperation] = []
    durable_duplicate_accounts = []
    duplicate_partition = emit_apply_group_snapshot_if_allowed(
        ApplyGroupSnapshotRequest(
            state=ReplayState(
                ir=_body(
                    _section(
                        "5",
                        _subsection("1", _content("same payload")),
                    )
                )
            ),
            group=ApplyGroupState(
                prev_group_key=duplicate_a[0].resolved_group_key_view,
                group_rops=[duplicate_b[0], duplicate_a[0]],
                group_path_hint=(("section", "5"),),
                member_evidence=[duplicate_b[1], duplicate_a[1]],
            ),
            amendment_id="2099/5",
            source_title="Equivalent replacements",
            amendment_issue_date=None,
            amendment_effective_date=dt.date(2099, 5, 1),
            migration_ledger=None,
        ),
        ApplyGroupSnapshotSinks(
            lo_ops_out=duplicate_rows,
            source_pathologies_out=[],
            same_effective_target_partitions_out=(
                durable_duplicate_accounts
            ),
        ),
    )
    assert len(duplicate_rows) == 2
    assert duplicate_partition.benign_duplicates == ()
    assert duplicate_partition.conflicts == ()
    assert duplicate_partition.accepted == tuple(duplicate_rows)
    assert durable_duplicate_accounts == []

    permanent = _replacement("same-slot-permanent", "same payload")
    bounded = _replacement(
        "same-slot-bounded",
        "same payload",
        expires="2100-01-01",
    )
    temporal_rows: list[LegalOperation] = []
    temporal_accounts = []
    temporal_partition = emit_apply_group_snapshot_if_allowed(
        ApplyGroupSnapshotRequest(
            state=ReplayState(
                ir=_body(
                    _section(
                        "5",
                        _subsection("1", _content("same payload")),
                    )
                )
            ),
            group=ApplyGroupState(
                prev_group_key=permanent[0].resolved_group_key_view,
                group_rops=[permanent[0], bounded[0]],
                group_path_hint=(("section", "5"),),
                member_evidence=[permanent[1], bounded[1]],
            ),
            amendment_id="2099/5",
            source_title="Different temporal bounds",
            amendment_issue_date=None,
            amendment_effective_date=dt.date(2099, 5, 1),
            migration_ledger=None,
        ),
        ApplyGroupSnapshotSinks(
            lo_ops_out=temporal_rows,
            source_pathologies_out=[],
            same_effective_target_partitions_out=temporal_accounts,
        ),
    )
    assert len(temporal_rows) == 2
    assert temporal_partition.conflicts == ()
    assert temporal_partition.benign_duplicates == ()
    assert temporal_partition.accepted == tuple(temporal_rows)
    assert temporal_accounts == []

    enacted = _replacement("same-slot-enacted", "same payload")
    scenario = _replacement(
        "same-slot-scenario",
        "same payload",
        branch_id="scenario-a",
    )
    branch_rows: list[LegalOperation] = []
    branch_pathologies: list[SourcePathology] = []
    branch_partition = emit_apply_group_snapshot_if_allowed(
        ApplyGroupSnapshotRequest(
            state=ReplayState(
                ir=_body(
                    _section(
                        "5",
                        _subsection("1", _content("same payload")),
                    )
                )
            ),
            group=ApplyGroupState(
                prev_group_key=enacted[0].resolved_group_key_view,
                group_rops=[enacted[0], scenario[0]],
                group_path_hint=(("section", "5"),),
                member_evidence=[enacted[1], scenario[1]],
            ),
            amendment_id="2099/5",
            source_title="Different authority branches",
            amendment_issue_date=None,
            amendment_effective_date=dt.date(2099, 5, 1),
            migration_ledger=None,
        ),
        ApplyGroupSnapshotSinks(
            lo_ops_out=branch_rows,
            source_pathologies_out=branch_pathologies,
        ),
    )
    assert len(branch_rows) == 2
    assert branch_partition.conflicts == ()
    assert branch_partition.benign_duplicates == ()


def test_apply_group_exports_expired_slot_recovery_only_at_exact_subsection() -> None:
    parent_path = (("section", "43"),)
    target_path = (*parent_path, ("subsection", "5"))
    expired = _subsection("5", _content("expired temporary text"))
    replacement = _subsection("5", _content("new permanent text"))
    before_section = _section("43", expired)
    after_section = _section("43", replacement)
    source = OperationSource(
        statute_id="2023/662",
        effective="2023-10-01",
        expires="2030-01-01",
        raw_text="lisätään 43 §:ään uusi 5 momentti",
    )
    op = AmendmentOp(
        op_id="insert-expired-slot-5",
        op_type=OpType.INSERT,
        target_unit_kind="section",
        target_section="43",
        target_paragraph=5,
        source_statute="2023/662",
    )
    op.lo = LegalOperation(
        op_id=op.op_id,
        sequence=3,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=target_path),
        source=source,
        parse_witness=ParseWitness(rule_id="fi.test.expired_slot"),
        witness_rule_id="fi.test.expired_slot",
    )
    slots = SubsectionSlotMap()
    slots.assign(op, replacement)
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=_section("43", replacement),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="43",
        target_chapter="7",
        target_address=LegalAddress(path=target_path),
        slot_assignment=SubsectionSlotAssignmentResult(
            subsec_map=slots,
            sparse_slot_bindings=(),
            used_subs=(0,),
            unassigned_payload_slots=(),
        ),
        op_source=source,
    )
    rule = RecoveryKind.SUBSECTION_INSERT_EXPIRED_TEMPORARY_SLOT_REPLACE.value
    receipt = WriteReceipt(
        op_id=op.op_id,
        helper="test_expired_slot_recovery",
        action="insert",
        bound_target_path=target_path,
        landed_primary_path=parent_path,
        replaced_paths=(parent_path,),
        recovery_rule_ids=(rule,),
        pre_hashes={
            receipt_address_string(parent_path):
                structural_subtree_hash(before_section)
        },
        post_hashes={
            receipt_address_string(parent_path):
                structural_subtree_hash(after_section)
        },
        divergence_kind=DivergenceKind.EXPLAINED_BY_RULE,
    )
    audit = ObservedWriteAudit(
        op_id=op.op_id,
        observed_changed_paths=(parent_path,),
        receipt_declared_paths=(parent_path,),
        undeclared_paths=(),
        unobserved_declared_paths=(),
        audit_status="clean",
    )
    evidence = AppliedGroupMemberEvidence(
        rop=rop,
        disposition="APPLIED",
        boundary_account=_CLEAR_BOUNDARY,
        write_receipt=receipt,
        write_audit=audit,
        path_states=(
            AppliedPathState(parent_path, before_section, after_section),
        ),
        exact_target_state=AppliedPathState(target_path, expired, replacement),
        apply_sequence=3,
    )
    emitted: list[LegalOperation] = []
    pathologies = []

    emit_apply_group_snapshot_if_allowed(
        ApplyGroupSnapshotRequest(
            state=ReplayState(ir=_body(after_section)),
            group=ApplyGroupState(
                prev_group_key=rop.resolved_group_key_view,
                group_rops=[rop],
                group_path_hint=parent_path,
                member_evidence=[evidence],
            ),
            amendment_id="2023/662",
            source_title="Expired slot replacement",
            amendment_issue_date=None,
            amendment_effective_date=dt.date(2023, 10, 1),
            migration_ledger=None,
        ),
        ApplyGroupSnapshotSinks(
            lo_ops_out=emitted,
            source_pathologies_out=pathologies,
        ),
    )

    assert len(emitted) == 1
    assert emitted[0].op_id == "exact_descendant_timeline_insert-expired-slot-5"
    assert emitted[0].action is StructuralAction.INSERT
    assert emitted[0].target.path == target_path
    assert emitted[0].payload == replacement
    assert emitted[0].source == source
    assert emitted[0].witness_rule_id == rule
    assert emitted[0].execution_authorization is None
    assert all(row.target.path != parent_path for row in emitted)
    assert pathologies == []

    forged_replacement = dc_replace(
        replacement,
        attrs={"lawvm_repeal_placeholder": "1"},
    )
    assert (
        structural_subtree_hash(forged_replacement)
        == structural_subtree_hash(replacement)
    )
    forged_after_section = _section("43", forged_replacement)
    forged_evidence = dc_replace(
        evidence,
        path_states=(
            AppliedPathState(
                parent_path,
                before_section,
                forged_after_section,
            ),
        ),
        exact_target_state=AppliedPathState(
            target_path,
            expired,
            forged_replacement,
        ),
    )
    forged_rows: list[LegalOperation] = []
    forged_pathologies: list[SourcePathology] = []
    emit_apply_group_snapshot_if_allowed(
        ApplyGroupSnapshotRequest(
            state=ReplayState(ir=_body(forged_after_section)),
            group=ApplyGroupState(
                prev_group_key=rop.resolved_group_key_view,
                group_rops=[rop],
                group_path_hint=parent_path,
                member_evidence=[forged_evidence],
            ),
            amendment_id="2023/662",
            source_title="Expired slot replacement",
            amendment_issue_date=None,
            amendment_effective_date=dt.date(2023, 10, 1),
            migration_ledger=None,
        ),
        ApplyGroupSnapshotSinks(
            lo_ops_out=forged_rows,
            source_pathologies_out=forged_pathologies,
        ),
    )
    assert forged_rows == []
    assert [item.detail["reason_code"] for item in forged_pathologies] == [
        "exact_recovery_semantic_attrs_unproved"
    ]

    ancestor_rows: list[LegalOperation] = []
    ancestor_pathologies = []
    renumber_evidence = dc_replace(
        evidence,
        write_receipt=dc_replace(
            receipt,
            recovery_rule_ids=(RecoveryKind.SUBSECTION_INSERT_RENUMBER.value,),
        ),
    )
    emit_apply_group_snapshot_if_allowed(
        ApplyGroupSnapshotRequest(
            state=ReplayState(ir=_body(after_section)),
            group=ApplyGroupState(
                prev_group_key=rop.resolved_group_key_view,
                group_rops=[rop],
                group_path_hint=parent_path,
                member_evidence=[renumber_evidence],
            ),
            amendment_id="2023/662",
            source_title="Unaccounted renumber recovery",
            amendment_issue_date=None,
            amendment_effective_date=dt.date(2023, 10, 1),
            migration_ledger=None,
        ),
        ApplyGroupSnapshotSinks(
            lo_ops_out=ancestor_rows,
            source_pathologies_out=ancestor_pathologies,
        ),
    )

    assert len(ancestor_rows) == 1
    assert ancestor_rows[0].op_id == (
        "exact_recovery_ancestor_timeline_insert-expired-slot-5"
    )
    assert ancestor_rows[0].action is StructuralAction.REPLACE
    assert ancestor_rows[0].target.path == parent_path
    assert ancestor_rows[0].payload == after_section
    assert (
        ancestor_rows[0].witness_rule_id
        == RecoveryKind.SUBSECTION_INSERT_RENUMBER.value
    )
    assert ancestor_pathologies == []

    malformed_rows: list[LegalOperation] = []
    malformed_pathologies: list[SourcePathology] = []
    assert renumber_evidence.write_receipt is not None
    malformed_evidence = dc_replace(
        renumber_evidence,
        write_receipt=dc_replace(
            renumber_evidence.write_receipt,
            replaced_paths=(),
        ),
    )
    emit_apply_group_snapshot_if_allowed(
        ApplyGroupSnapshotRequest(
            state=ReplayState(ir=_body(after_section)),
            group=ApplyGroupState(
                prev_group_key=rop.resolved_group_key_view,
                group_rops=[rop],
                group_path_hint=parent_path,
                member_evidence=[malformed_evidence],
            ),
            amendment_id="2023/662",
            source_title="Malformed ancestor recovery",
            amendment_issue_date=None,
            amendment_effective_date=dt.date(2023, 10, 1),
            migration_ledger=None,
        ),
        ApplyGroupSnapshotSinks(
            lo_ops_out=malformed_rows,
            source_pathologies_out=malformed_pathologies,
        ),
    )
    assert malformed_rows == []
    assert [
        item.detail["reason_code"] for item in malformed_pathologies
    ] == ["exact_landed_path_state_account_incomplete"]


def test_apply_group_exports_standalone_tail_recovery_from_exact_landed_state() -> None:
    parent_path = (("section", "19"),)
    target_path = (*parent_path, ("subsection", "1"))
    before_subsection = _subsection(
        "1",
        _content("Old first sentence. Preserved standalone tail."),
    )
    source_subsection = _subsection("1", _content("New first sentence."))
    landed_subsection = dc_replace(
        _subsection(
            "1",
            _content("New first sentence. Preserved standalone tail."),
        ),
        attrs={
            "lawvm_payload_normalization_rule": (
                "ELAB.HEADING_TAGGED_SUBSECTION_PAYLOAD",
            ),
        },
    )
    before_section = _section("19", before_subsection)
    after_section = _section("19", landed_subsection)
    source = OperationSource(
        statute_id="1993/1307",
        effective="1994-01-01",
        raw_text="muutetaan 19 §:n 1 momentti",
    )
    op = AmendmentOp(
        op_id="replace-19-1-with-tail",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="19",
        target_paragraph=1,
        source_statute="1993/1307",
    )
    op.lo = LegalOperation(
        op_id=op.op_id,
        sequence=4,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=target_path),
        source=source,
        parse_witness=ParseWitness(rule_id="fi.test.standalone_tail"),
        witness_rule_id="fi.test.standalone_tail",
    )
    slots = SubsectionSlotMap()
    slots.assign(op, source_subsection)
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=_section("19", source_subsection),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="19",
        target_chapter=None,
        target_address=LegalAddress(path=target_path),
        slot_assignment=SubsectionSlotAssignmentResult(
            subsec_map=slots,
            sparse_slot_bindings=(),
            used_subs=(0,),
            unassigned_payload_slots=(),
        ),
        op_source=source,
    )
    rule = RecoveryKind.SUBSECTION_REPLACE_STANDALONE_TAIL_APPEND.value
    receipt = WriteReceipt(
        op_id=op.op_id,
        helper="test_standalone_tail_recovery",
        action="replace",
        bound_target_path=target_path,
        landed_primary_path=parent_path,
        replaced_paths=(parent_path,),
        recovery_rule_ids=(rule,),
        pre_hashes={
            receipt_address_string(parent_path):
                structural_subtree_hash(before_section)
        },
        post_hashes={
            receipt_address_string(parent_path):
                structural_subtree_hash(after_section)
        },
        divergence_kind=DivergenceKind.EXPLAINED_BY_RULE,
    )
    audit = ObservedWriteAudit(
        op_id=op.op_id,
        observed_changed_paths=(parent_path,),
        receipt_declared_paths=(parent_path,),
        undeclared_paths=(),
        unobserved_declared_paths=(),
        audit_status="clean",
    )
    evidence = AppliedGroupMemberEvidence(
        rop=rop,
        disposition="APPLIED",
        boundary_account=_CLEAR_BOUNDARY,
        write_receipt=receipt,
        write_audit=audit,
        path_states=(
            AppliedPathState(parent_path, before_section, after_section),
        ),
        exact_target_state=AppliedPathState(
            target_path,
            before_subsection,
            landed_subsection,
        ),
        apply_sequence=4,
    )

    def _emit(
        member: AppliedGroupMemberEvidence,
    ) -> tuple[list[LegalOperation], list[SourcePathology]]:
        emitted: list[LegalOperation] = []
        pathologies: list[SourcePathology] = []
        emit_apply_group_snapshot_if_allowed(
            ApplyGroupSnapshotRequest(
                state=ReplayState(ir=_body(after_section)),
                group=ApplyGroupState(
                    prev_group_key=member.rop.resolved_group_key_view,
                    group_rops=[member.rop],
                    group_path_hint=parent_path,
                    member_evidence=[member],
                ),
                amendment_id="1993/1307",
                source_title="Standalone tail recovery",
                amendment_issue_date=None,
                amendment_effective_date=dt.date(1994, 1, 1),
                migration_ledger=None,
            ),
            ApplyGroupSnapshotSinks(
                lo_ops_out=emitted,
                source_pathologies_out=pathologies,
            ),
        )
        return emitted, pathologies

    emitted, pathologies = _emit(evidence)

    assert emitted == []
    assert [item.detail["reason_code"] for item in pathologies] == [
        "exact_recovery_semantic_attrs_unproved"
    ]

    blocked_rows, blocked_pathologies = _emit(
        dc_replace(evidence, exact_target_state=None)
    )
    assert blocked_rows == []
    assert [
        item.detail["reason_code"] for item in blocked_pathologies
    ] == ["exact_recovery_target_state_missing"]

    complete_slots = SubsectionSlotMap()
    complete_slots.assign(op, landed_subsection)
    complete_rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=_section("19", landed_subsection),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="19",
        target_chapter=None,
        target_address=LegalAddress(path=target_path),
        slot_assignment=SubsectionSlotAssignmentResult(
            subsec_map=complete_slots,
            sparse_slot_bindings=(),
            used_subs=(0,),
            unassigned_payload_slots=(),
        ),
        op_source=source,
    )
    complete_rows, complete_pathologies = _emit(
        dc_replace(evidence, rop=complete_rop)
    )
    assert complete_pathologies == []
    assert len(complete_rows) == 1
    assert complete_rows[0].target.path == target_path
    assert complete_rows[0].action is StructuralAction.REPLACE
    assert complete_rows[0].payload == landed_subsection


def test_exact_descendant_group_withholds_valid_peer_when_one_payload_is_missing() -> None:
    base_ir = _body(_section("5", _subsection("1"), _subsection("2")))
    valid = AmendmentOp(
        op_id="replace-subsection-1",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="5",
        target_paragraph=1,
        source_statute="2020/1",
    )
    missing = AmendmentOp(
        op_id="replace-subsection-2",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="5",
        target_paragraph=2,
        source_statute="2020/1",
    )
    assigned = _subsection("1", _content("valid payload"))
    slots = SubsectionSlotMap()
    slots.assign(valid, assigned)
    assignment = SubsectionSlotAssignmentResult(
        subsec_map=slots,
        sparse_slot_bindings=(),
        used_subs=(0,),
        unassigned_payload_slots=("2",),
    )
    source = OperationSource(
        statute_id="2020/1",
        effective="2020-01-01",
        raw_text="muutetaan 5 §:n 1 ja 2 momentti",
    )
    rops = [
        ResolvedOp.from_amendment_op(
            op,
            muutos_ir=_section("5", assigned),
            cross_ir=None,
            target_unit_kind="section",
            target_norm="5",
            target_chapter=None,
            target_address=LegalAddress(
                path=(
                    ("section", "5"),
                    (
                        "subsection",
                        str(
                            next(
                                segment.label
                                for segment in op.target_selector.relative_path
                                if segment.kind == "subsection"
                            )
                        ),
                    ),
                )
            ),
            slot_assignment=assignment,
            op_source=source,
        )
        for op in (valid, missing)
    ]
    emitted: list[LegalOperation] = []
    pathologies = []
    emit_apply_group_snapshot_if_allowed(
        ApplyGroupSnapshotRequest(
            state=ReplayState(ir=base_ir),
            group=ApplyGroupState(
                prev_group_key=rops[0].resolved_group_key_view,
                group_rops=rops,
                group_path_hint=(("section", "5"),),
                member_evidence=[
                    _clean_exact_write_evidence(
                        rop,
                        (
                            ("section", "5"),
                            (
                                "subsection",
                                str(rop.resolved_target_subsection_label),
                            ),
                        ),
                    )
                    for rop in rops
                ],
            ),
            amendment_id="2020/1",
            source_title="Atomic exact group",
            amendment_issue_date=None,
            amendment_effective_date=None,
            migration_ledger=None,
        ),
        ApplyGroupSnapshotSinks(
            lo_ops_out=emitted,
            source_pathologies_out=pathologies,
        ),
    )

    assert [op.op_id for op in emitted] == [
        "exact_descendant_timeline_replace-subsection-1"
    ]
    assert {
        (pathology.detail["op_id"], pathology.detail["reason_code"])
        for pathology in pathologies
    } == {
        (
            "replace-subsection-2",
            "exact_landed_write_category_occupancy_mismatch",
        )
    }


def test_exact_item_export_does_not_take_payload_from_wrong_subsection() -> None:
    base_ir = _body(
        _section(
            "5",
            _subsection("1", _item("a", "live a")),
            _subsection("2", _item("x", "wrong subsection x")),
        )
    )
    op = AmendmentOp(
        op_id="replace-item-x-in-subsection-1",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="5",
        target_paragraph=1,
        target_item="x",
        source_statute="2020/2",
    )
    assigned = _subsection("1", _item("a", "assigned but not x"))
    slots = SubsectionSlotMap()
    slots.assign(op, assigned)
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=_section(
            "5",
            assigned,
            _subsection("2", _item("x", "must not be borrowed")),
        ),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="5",
        target_chapter=None,
        target_address=LegalAddress(
            path=(
                ("section", "5"),
                ("subsection", "1"),
                ("item", "x"),
            )
        ),
        slot_assignment=SubsectionSlotAssignmentResult(
            subsec_map=slots,
            sparse_slot_bindings=(),
            used_subs=(0,),
            unassigned_payload_slots=("2",),
        ),
        op_source=OperationSource(
            statute_id="2020/2",
            raw_text="muutetaan 5 §:n 1 momentin x kohta",
        ),
    )
    emitted: list[LegalOperation] = []
    pathologies = []
    emit_apply_group_snapshot_if_allowed(
        ApplyGroupSnapshotRequest(
            state=ReplayState(ir=base_ir),
            group=ApplyGroupState(
                prev_group_key=rop.resolved_group_key_view,
                group_rops=[rop],
                group_path_hint=(("section", "5"),),
                member_evidence=[
                    _clean_exact_write_evidence(
                        rop,
                        (
                            ("section", "5"),
                            ("subsection", "1"),
                            ("paragraph", "x"),
                        ),
                    )
                ],
            ),
            amendment_id="2020/2",
            source_title="Wrong subsection payload",
            amendment_issue_date=None,
            amendment_effective_date=None,
            migration_ledger=None,
        ),
        ApplyGroupSnapshotSinks(
            lo_ops_out=emitted,
            source_pathologies_out=pathologies,
        ),
    )

    assert emitted == []
    assert len(pathologies) == 1
    assert pathologies[0].detail["reason_code"] == "exact_item_payload_missing"


@dataclass(frozen=True, slots=True)
class _SparseMergeProjectionFixture:
    rop: ResolvedOp
    evidence: AppliedGroupMemberEvidence
    target_path: tuple[tuple[str, str], ...]


def _numbered_item(
    label: str,
    text: str,
    *,
    eid: str | None = None,
) -> IRNode:
    return IRNode(
        kind=IRNodeKind.PARAGRAPH,
        label=label,
        attrs={} if eid is None else {"eId": eid},
        children=(
            IRNode(kind=IRNodeKind.NUM, text=f"{label})"),
            _content(text),
        ),
    )


def _sparse_source_slot(
    slot_label: str,
    slot_ordinal: str,
    row_label: str,
    row_text: str,
) -> IRNode:
    return IRNode(
        kind=IRNodeKind.SUBSECTION,
        label=slot_label,
        attrs={"original_sparse_subsection_label": slot_ordinal},
        children=(_content(f"{row_label}) {row_text}"),),
    )


def _sparse_projection_source_ir(
    *,
    second_row_label: str = "4",
    extra_child: IRNode | None = None,
) -> IRNode:
    children = [
        IRNode(kind=IRNodeKind.NUM, text="5 §"),
        IRNode(kind=IRNodeKind.HEADING, text="Sparse list"),
        IRNode(kind=IRNodeKind.OMISSION, attrs={"name": "omission"}),
        _sparse_source_slot("2", "1", "2", "new two"),
        IRNode(kind=IRNodeKind.OMISSION, attrs={"name": "omission"}),
        _sparse_source_slot("4", "2", second_row_label, "new suffix"),
    ]
    if extra_child is not None:
        children.append(extra_child)
    children.append(
        IRNode(kind=IRNodeKind.OMISSION, attrs={"name": "omission"})
    )
    return _section("5", *children)


def _sparse_merge_projection_fixture() -> _SparseMergeProjectionFixture:
    target_path = (("section", "5"), ("subsection", "1"))
    intro = IRNode(
        kind=IRNodeKind.INTRO,
        text="preserved intro",
        attrs={"eId": "sec_5__subsec_1__intro"},
    )
    live_one = _numbered_item(
        "1",
        "live one",
        eid="sec_5__subsec_1__para_1",
    )
    live_two = _numbered_item(
        "2",
        "old two",
        eid="sec_5__subsec_1__para_2",
    )
    live_three = _numbered_item(
        "3",
        "preserved three",
        eid="sec_5__subsec_1__para_3",
    )
    before = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="1",
        attrs={"eId": "sec_5__subsec_1"},
        children=(intro, live_one, live_two, live_three),
    )
    source_ir = _sparse_projection_source_ir()
    source_two = _numbered_item("2", "new two")
    source_four = _numbered_item("4", "new suffix")
    after = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="1",
        attrs=before.attrs,
        children=(intro, live_one, source_two, live_three, source_four),
    )
    source = OperationSource(
        statute_id="2098/4",
        effective="2099-01-01",
        raw_text="muutetaan 5 §:n 1 momentti",
    )
    op = AmendmentOp(
        op_id="sparse-subsection-merge",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="5",
        target_paragraph=1,
        source_statute=source.statute_id,
    )
    op.lo = LegalOperation(
        op_id=op.op_id,
        sequence=7,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=target_path),
        source=source,
        parse_witness=ParseWitness(rule_id="fi.test.sparse_source_rows"),
        witness_rule_id="fi.test.sparse_source_rows",
    )
    slots = SubsectionSlotMap()
    assigned = source_ir.children[3]
    slots.assign(op, assigned)
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=source_ir,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="5",
        target_chapter=None,
        target_address=LegalAddress(path=target_path),
        slot_assignment=SubsectionSlotAssignmentResult(
            subsec_map=slots,
            sparse_slot_bindings=(),
            used_subs=(0,),
            unassigned_payload_slots=("2:4",),
        ),
        op_source=source,
    )
    rule = (
        RecoveryKind.SUBSECTION_REPLACE_SPARSE_OMISSION_ITEM_MERGE.value
    )
    target_key = receipt_address_string(target_path)
    receipt = WriteReceipt(
        op_id=op.op_id,
        helper="fi.test.sparse_subsection_merge",
        action="replace",
        bound_target_path=target_path,
        landed_primary_path=target_path,
        replaced_paths=(target_path,),
        recovery_rule_ids=(rule,),
        pre_hashes={target_key: structural_subtree_hash(before)},
        post_hashes={target_key: structural_subtree_hash(after)},
        divergence_kind=DivergenceKind.EXACT_MATCH,
    )
    audit = ObservedWriteAudit(
        op_id=op.op_id,
        observed_changed_paths=(target_path,),
        receipt_declared_paths=(target_path,),
        undeclared_paths=(),
        unobserved_declared_paths=(),
        audit_status="clean",
    )
    target_state = AppliedPathState(target_path, before, after)
    return _SparseMergeProjectionFixture(
        rop=rop,
        evidence=AppliedGroupMemberEvidence(
            rop=rop,
            disposition="APPLIED",
            boundary_account=_CLEAR_BOUNDARY,
            write_receipt=receipt,
            write_audit=audit,
            path_states=(target_state,),
            exact_target_state=target_state,
            apply_sequence=7,
        ),
        target_path=target_path,
    )


def _sparse_fixture_with_source(
    fixture: _SparseMergeProjectionFixture,
    source_ir: IRNode,
) -> _SparseMergeProjectionFixture:
    rop = dc_replace(fixture.rop, muutos_ir=source_ir)
    return dc_replace(
        fixture,
        rop=rop,
        evidence=dc_replace(fixture.evidence, rop=rop),
    )


def _sparse_fixture_with_address(
    fixture: _SparseMergeProjectionFixture,
    address: LegalAddress,
) -> _SparseMergeProjectionFixture:
    rop = dc_replace(
        fixture.rop,
        _target_address_override=address,
    )
    return dc_replace(
        fixture,
        rop=rop,
        evidence=dc_replace(fixture.evidence, rop=rop),
    )


def _emit_sparse_projection_fixture(
    fixture: _SparseMergeProjectionFixture,
    *,
    current_subsection: IRNode | None = None,
    evidence_rows: tuple[AppliedGroupMemberEvidence, ...] | None = None,
    group_rops: tuple[ResolvedOp, ...] | None = None,
) -> tuple[list[LegalOperation], list[SourcePathology]]:
    target_state = fixture.evidence.exact_target_state
    assert target_state is not None
    assert target_state.before_node is not None
    assert target_state.after_node is not None
    before_ir = _body(_section("5", target_state.before_node))
    after_ir = _body(
        _section(
            "5",
            (
                target_state.after_node
                if current_subsection is None
                else current_subsection
            ),
        )
    )
    emitted: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []
    emit_apply_group_snapshot_if_allowed(
        ApplyGroupSnapshotRequest(
            state=ReplayState(ir=after_ir),
            group=ApplyGroupState(
                prev_group_key=fixture.rop.resolved_group_key_view,
                group_rops=list(
                    (fixture.rop,)
                    if group_rops is None
                    else group_rops
                ),
                group_path_hint=(("section", "5"),),
                member_evidence=list(
                    (fixture.evidence,)
                    if evidence_rows is None
                    else evidence_rows
                ),
            ),
            amendment_id="2098/4",
            source_title="Sparse source rows",
            amendment_issue_date=None,
            amendment_effective_date=dt.date(2099, 1, 1),
            migration_ledger=None,
        ),
        ApplyGroupSnapshotSinks(
            lo_ops_out=emitted,
            source_pathologies_out=pathologies,
        ),
    )
    return emitted, pathologies


def _assert_sparse_projection_blocked(
    fixture: _SparseMergeProjectionFixture,
    reason_code: str,
) -> None:
    emitted, pathologies = _emit_sparse_projection_fixture(fixture)
    assert emitted == []
    assert [row.detail["reason_code"] for row in pathologies] == [reason_code]


def test_sparse_omission_merge_projects_only_the_proved_landed_subsection() -> None:
    fixture = _sparse_merge_projection_fixture()
    target_state = fixture.evidence.exact_target_state
    assert target_state is not None

    emitted, pathologies = _emit_sparse_projection_fixture(fixture)

    assert pathologies == []
    assert len(emitted) == 1
    assert emitted[0].op_id == (
        "exact_descendant_timeline_sparse-subsection-merge"
    )
    assert emitted[0].action is StructuralAction.REPLACE
    assert emitted[0].target.path == fixture.target_path
    assert emitted[0].payload == target_state.after_node
    assert emitted[0].witness_rule_id == (
        RecoveryKind.SUBSECTION_REPLACE_SPARSE_OMISSION_ITEM_MERGE.value
    )
    assert emitted[0].execution_authorization is None


def test_sparse_omission_merge_accepts_existing_positional_witness_only() -> None:
    """An unchanged ingest witness must not block an exact sparse projection."""

    fixture = _sparse_merge_projection_fixture()
    target_state = fixture.evidence.exact_target_state
    assert target_state is not None
    assert target_state.before_node is not None
    assert target_state.after_node is not None
    before = dc_replace(
        target_state.before_node,
        attrs={
            **target_state.before_node.attrs,
            "lawvm_source_positional_label": "1",
        },
    )
    after = dc_replace(
        target_state.after_node,
        attrs={
            **target_state.after_node.attrs,
            "lawvm_source_positional_label": "1",
        },
    )
    state = AppliedPathState(fixture.target_path, before, after)
    receipt = fixture.evidence.write_receipt
    assert receipt is not None
    target_key = receipt_address_string(fixture.target_path)
    witness_fixture = dc_replace(
        fixture,
        evidence=dc_replace(
            fixture.evidence,
            write_receipt=dc_replace(
                receipt,
                pre_hashes={target_key: structural_subtree_hash(before)},
                post_hashes={target_key: structural_subtree_hash(after)},
            ),
            path_states=(state,),
            exact_target_state=state,
        ),
    )

    emitted, pathologies = _emit_sparse_projection_fixture(witness_fixture)

    assert pathologies == []
    assert len(emitted) == 1
    assert emitted[0].payload == after

    hostile_after = dc_replace(
        after,
        attrs={**after.attrs, "lawvm_repeal_placeholder": "1"},
    )
    hostile_state = AppliedPathState(fixture.target_path, before, hostile_after)
    hostile_receipt = witness_fixture.evidence.write_receipt
    assert hostile_receipt is not None
    hostile_fixture = dc_replace(
        witness_fixture,
        evidence=dc_replace(
            witness_fixture.evidence,
            write_receipt=dc_replace(
                hostile_receipt,
                post_hashes={
                    target_key: structural_subtree_hash(hostile_after)
                },
            ),
            path_states=(hostile_state,),
            exact_target_state=hostile_state,
        ),
    )

    hostile_rows, hostile_pathologies = _emit_sparse_projection_fixture(
        hostile_fixture
    )

    assert hostile_rows == []
    assert [
        pathology.detail["reason_code"] for pathology in hostile_pathologies
    ] == ["exact_sparse_omission_item_merge_semantic_attrs_unproved"]


def _omission_merge_recovery_fixture() -> tuple[
    ResolvedOp,
    AppliedGroupMemberEvidence,
    AppliedPathState,
    str,
]:
    fixture = _sparse_merge_projection_fixture()
    target_state = fixture.evidence.exact_target_state
    assert target_state is not None
    assert target_state.before_node is not None
    assert target_state.after_node is not None
    omission = IRNode(
        kind=IRNodeKind.OMISSION,
        attrs={"name": "omission"},
    )
    source_payload = dc_replace(
        target_state.after_node,
        children=(*target_state.after_node.children, omission),
    )
    rop = dc_replace(
        fixture.rop,
        muutos_ir=source_payload,
        amend_sub_ir=source_payload,
    )
    recovery_rule = (
        RecoveryKind.SUBSECTION_REPLACE_OMISSION_MERGE_FALLBACK.value
    )
    assert fixture.evidence.write_receipt is not None
    receipt = dc_replace(
        fixture.evidence.write_receipt,
        recovery_rule_ids=(recovery_rule,),
    )
    evidence = dc_replace(
        fixture.evidence,
        rop=rop,
        write_receipt=receipt,
        path_states=(
            AppliedPathState(
                fixture.target_path,
                target_state.before_node,
                target_state.after_node,
            ),
        ),
        exact_target_state=AppliedPathState(
            fixture.target_path,
            target_state.before_node,
            target_state.after_node,
        ),
        full_tree_before=_body(_section("5", target_state.before_node)),
        full_tree_after=_body(_section("5", target_state.after_node)),
    )
    return rop, evidence, target_state, recovery_rule


def test_omission_merge_recovery_projects_landed_payload_after_typed_marker_removal() -> None:
    """Generic recovery export must consume its omission-merge proof."""
    rop, evidence, target_state, recovery_rule = (
        _omission_merge_recovery_fixture()
    )
    rows: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []

    owned = emit_landed_recovery_timeline_ops(
        [rop],
        (evidence,),
        rows,
        "2098/4",
        "Sparse source rows",
        None,
        dt.date(2099, 1, 1),
        pathologies,
        path_hint=(("section", "5"),),
    )

    assert owned == {rop.op_id}
    assert pathologies == []
    assert len(rows) == 1
    assert rows[0].target.path == target_state.path
    assert rows[0].payload == target_state.after_node
    assert rows[0].witness_rule_id == recovery_rule


def test_omission_merge_recovery_blocks_unaccounted_landed_child_delta() -> None:
    """The same production lane must reject a non-omission child deletion."""
    rop, evidence, target_state, _recovery_rule = (
        _omission_merge_recovery_fixture()
    )
    assert target_state.after_node is not None
    hostile_after = dc_replace(
        target_state.after_node,
        children=target_state.after_node.children[:-1],
    )
    assert evidence.write_receipt is not None
    target_key = receipt_address_string(target_state.path)
    hostile_receipt = dc_replace(
        evidence.write_receipt,
        post_hashes={target_key: structural_subtree_hash(hostile_after)},
    )
    hostile_state = AppliedPathState(
        target_state.path,
        target_state.before_node,
        hostile_after,
    )
    hostile_evidence = dc_replace(
        evidence,
        write_receipt=hostile_receipt,
        path_states=(hostile_state,),
        exact_target_state=hostile_state,
        full_tree_after=_body(_section("5", hostile_after)),
    )
    rows: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []

    owned = emit_landed_recovery_timeline_ops(
        [rop],
        (hostile_evidence,),
        rows,
        "2098/4",
        "Sparse source rows",
        None,
        dt.date(2099, 1, 1),
        pathologies,
        path_hint=(("section", "5"),),
    )

    assert owned == {rop.op_id}
    assert rows == []
    assert [pathology.detail["reason_code"] for pathology in pathologies] == [
        "landed_recovery_exact_omission_merge_attrs_complete_proof_missing"
    ]


def test_sparse_slot_context_attr_is_benign_metadata_only() -> None:
    fixture = _sparse_merge_projection_fixture()
    source = fixture.rop.muutos_ir
    assert source is not None
    changed_children = tuple(
        (
            dc_replace(
                child,
                attrs={"original_sparse_subsection_label": "not-an-ordinal"},
            )
            if child.kind is IRNodeKind.SUBSECTION
            else child
        )
        for child in source.children
    )
    changed_source = dc_replace(source, children=changed_children)

    original_rows, original_pathologies = _emit_sparse_projection_fixture(
        fixture
    )
    changed_rows, changed_pathologies = _emit_sparse_projection_fixture(
        _sparse_fixture_with_source(fixture, changed_source)
    )

    assert original_pathologies == []
    assert changed_pathologies == []
    assert len(original_rows) == len(changed_rows) == 1
    assert changed_rows[0].payload == original_rows[0].payload
    assert changed_rows[0].action is original_rows[0].action


def test_exact_descendant_rejects_address_identity_it_cannot_project() -> None:
    fixture = _sparse_merge_projection_fixture()
    hostile_addresses = (
        (
            "table_facet",
            LegalAddress(
                path=fixture.target_path,
                special=FacetKind.TABLE,
            ),
        ),
        (
            "typed_heading_facet",
            LegalAddress(
                path=fixture.target_path,
                special=FacetKind.HEADING,
            ),
        ),
        (
            "ordinal",
            LegalAddress(
                path=fixture.target_path,
                ordinals=((1, 1),),
            ),
        ),
        (
            "root",
            LegalAddress(
                path=fixture.target_path,
                root="supplements",
            ),
        ),
    )

    for case, address in hostile_addresses:
        emitted, pathologies = _emit_sparse_projection_fixture(
            _sparse_fixture_with_address(fixture, address)
        )

        assert emitted == []
        assert [
            row.detail["reason_code"] for row in pathologies
        ] == ["timeline_export_address_identity_unsupported"]
        detail = pathologies[0].detail["target_address"]
        assert detail is not None
        assert detail["path"] == fixture.target_path
        if case == "table_facet":
            assert detail["special"] == FacetKind.TABLE.value
        elif case == "typed_heading_facet":
            assert detail["special"] == FacetKind.HEADING.value
        elif case == "ordinal":
            assert detail["ordinals"] == ((1, 1),)
        else:
            assert detail["root"] == "supplements"


def test_mixed_address_identity_refusal_does_not_erase_supported_peer() -> None:
    fixture = _sparse_merge_projection_fixture()
    unsupported = dc_replace(
        fixture.rop,
        op_id="unsupported-intro-peer",
        _target_address_override=LegalAddress(
            path=fixture.target_path,
            special=FacetKind.INTRO,
        ),
    )
    unsupported_evidence = dc_replace(
        fixture.evidence,
        rop=unsupported,
    )

    partition = partition_timeline_export_members(
        (unsupported, fixture.rop)
    )
    assert partition.supported == (unsupported, fixture.rop)
    assert partition.unsupported_address_identity == ()

    emitted, pathologies = _emit_sparse_projection_fixture(
        fixture,
        group_rops=(unsupported, fixture.rop),
        evidence_rows=(unsupported_evidence, fixture.evidence),
    )

    assert [row.op_id for row in emitted] == [
        "exact_descendant_timeline_sparse-subsection-merge"
    ]
    assert [
        (
            row.detail["op_id"],
            row.detail["reason_code"],
        )
        for row in pathologies
    ] == [
        (
            "sparse-subsection-merge",
            "exact_intro_write_identity_mismatch",
        )
    ]


def _exact_intro_projection_fixture() -> tuple[
    ResolvedOp,
    AppliedGroupMemberEvidence,
    ReplayState,
]:
    host_path = (("section", "17"), ("subsection", "2"))
    intro_path = (*host_path, ("intro", ""))
    before_intro = IRNode(kind=IRNodeKind.INTRO, text="old intro:")
    after_intro = IRNode(kind=IRNodeKind.INTRO, text="new intro:")
    sibling = _numbered_item("1", "preserved item")
    before_host = _subsection("2", before_intro, sibling)
    after_host = _subsection("2", after_intro, sibling)
    source = OperationSource(
        statute_id="2099/17",
        effective="2099-01-01",
        raw_text="muutetaan 17 §:n 2 momentin johdantokappale",
    )
    op = AmendmentOp(
        op_id="replace-subsection-intro",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="17",
        target_paragraph=2,
        target_special="johd",
        source_statute=source.statute_id,
    )
    op.lo = LegalOperation(
        op_id=op.op_id,
        sequence=3,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=host_path,
            special=FacetKind.INTRO,
        ),
        source=source,
        parse_witness=ParseWitness(rule_id="fi.test.exact_intro_source"),
        witness_rule_id="fi.test.exact_intro_source",
    )
    source_subsection = _subsection("2", after_intro)
    slots = SubsectionSlotMap()
    slots.assign(op, source_subsection)
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=_section("17", source_subsection),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="17",
        target_chapter=None,
        target_address=LegalAddress(
            path=host_path,
            special=FacetKind.INTRO,
        ),
        slot_assignment=SubsectionSlotAssignmentResult(
            subsec_map=slots,
            sparse_slot_bindings=(),
            used_subs=(0,),
            unassigned_payload_slots=(),
        ),
        op_source=source,
    )
    receipt = WriteReceipt(
        op_id=op.op_id,
        helper="fi.test.exact_intro",
        action="replace",
        bound_target_path=host_path,
        landed_primary_path=intro_path,
        replaced_paths=(intro_path,),
        pre_hashes={
            receipt_address_string(intro_path):
                structural_subtree_hash(before_intro)
        },
        post_hashes={
            receipt_address_string(intro_path):
                structural_subtree_hash(after_intro)
        },
        divergence_kind=DivergenceKind.PREFIX_OF_LANDED,
    )
    audit = ObservedWriteAudit(
        op_id=op.op_id,
        observed_changed_paths=(intro_path,),
        receipt_declared_paths=(intro_path,),
        undeclared_paths=(),
        unobserved_declared_paths=(),
        audit_status="clean",
    )
    evidence = AppliedGroupMemberEvidence(
        rop=rop,
        disposition="APPLIED",
        boundary_account=_CLEAR_BOUNDARY,
        write_receipt=receipt,
        write_audit=audit,
        path_states=(
            AppliedPathState(
                intro_path,
                before_intro,
                after_intro,
            ),
        ),
        exact_target_state=AppliedPathState(
            host_path,
            before_host,
            after_host,
        ),
        apply_sequence=3,
    )
    return (
        rop,
        evidence,
        ReplayState(ir=_body(_section("17", after_host))),
    )


def _emit_exact_intro_projection(
    rop: ResolvedOp,
    evidence: AppliedGroupMemberEvidence,
    state: ReplayState,
) -> tuple[list[LegalOperation], list[SourcePathology]]:
    emitted: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []
    emit_apply_group_snapshot_if_allowed(
        ApplyGroupSnapshotRequest(
            state=state,
            group=ApplyGroupState(
                prev_group_key=rop.resolved_group_key_view,
                group_rops=[rop],
                group_path_hint=(("section", "17"),),
                member_evidence=[evidence],
            ),
            amendment_id="2099/17",
            source_title="Exact intro",
            amendment_issue_date=None,
            amendment_effective_date=dt.date(2099, 1, 1),
            migration_ledger=None,
        ),
        ApplyGroupSnapshotSinks(
            lo_ops_out=emitted,
            source_pathologies_out=pathologies,
        ),
    )
    return emitted, pathologies


def _section_intro_carrier_projection_fixture(
    *,
    semantic_attr: bool = False,
    direct_intro_landing: bool = False,
) -> tuple[
    ResolvedOp,
    AppliedGroupMemberEvidence,
    ReplayState,
]:
    host_path = (("section", "17"),)
    carrier_path = (*host_path, ("subsection", "1"))
    table = IRNode(kind=IRNodeKind.TABLE, text="preserved table")
    intro_attrs = (
        {"lawvm_repeal_placeholder": "1"}
        if semantic_attr
        else {}
    )
    before_carrier = _subsection(
        "1",
        IRNode(
            kind=IRNodeKind.CONTENT,
            text="old intro:",
            children=(table,),
        ),
    )
    after_carrier = _subsection(
        "1",
        IRNode(
            kind=IRNodeKind.INTRO,
            text="new intro:",
            attrs=intro_attrs,
            children=(table,),
        ),
    )
    sibling = _subsection("2", _content("untouched sibling"))
    before_host = _section("17", before_carrier, sibling)
    after_host = _section("17", after_carrier, sibling)
    source = OperationSource(
        statute_id="2099/17",
        effective="2099-01-01",
        raw_text="muutetaan 17 §:n johdantokappale",
    )
    op = AmendmentOp(
        op_id="replace-section-intro",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="17",
        target_special="johd",
        source_statute=source.statute_id,
    )
    op.lo = LegalOperation(
        op_id=op.op_id,
        sequence=3,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=host_path,
            special=FacetKind.INTRO,
        ),
        source=source,
        parse_witness=ParseWitness(
            rule_id="fi.test.exact_section_intro_source"
        ),
        witness_rule_id="fi.test.exact_section_intro_source",
    )
    source_carrier = _subsection(
        "1",
        IRNode(
            kind=IRNodeKind.CONTENT,
            text="new intro:",
            attrs=intro_attrs,
        ),
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=_section("17", source_carrier),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="17",
        target_chapter=None,
        target_address=LegalAddress(
            path=host_path,
            special=FacetKind.INTRO,
        ),
        slot_assignment=SubsectionSlotAssignmentResult(
            subsec_map=SubsectionSlotMap(),
            sparse_slot_bindings=(),
            used_subs=(),
            unassigned_payload_slots=(),
        ),
        op_source=source,
    )
    landed_path = (
        (*carrier_path, ("intro", ""))
        if direct_intro_landing
        else carrier_path
    )
    receipt = WriteReceipt(
        op_id=op.op_id,
        helper="fi.test.exact_section_intro",
        action="replace",
        bound_target_path=host_path,
        landed_primary_path=landed_path,
        replaced_paths=(landed_path,),
        pre_hashes={
            receipt_address_string(landed_path): structural_subtree_hash(
                before_carrier.children[0] if direct_intro_landing else before_carrier
            )
        },
        post_hashes={
            receipt_address_string(landed_path): structural_subtree_hash(
                after_carrier.children[0] if direct_intro_landing else after_carrier
            )
        },
        divergence_kind=DivergenceKind.PREFIX_OF_LANDED,
    )
    audit = ObservedWriteAudit(
        op_id=op.op_id,
        observed_changed_paths=(landed_path,),
        receipt_declared_paths=(landed_path,),
        undeclared_paths=(),
        unobserved_declared_paths=(),
        audit_status="clean",
    )
    evidence = AppliedGroupMemberEvidence(
        rop=rop,
        disposition="APPLIED",
        boundary_account=_CLEAR_BOUNDARY,
        write_receipt=receipt,
        write_audit=audit,
        path_states=(
            AppliedPathState(
                landed_path,
                (
                    before_carrier.children[0]
                    if direct_intro_landing
                    else before_carrier
                ),
                (
                    after_carrier.children[0]
                    if direct_intro_landing
                    else after_carrier
                ),
            ),
        ),
        exact_target_state=AppliedPathState(
            host_path,
            before_host,
            after_host,
        ),
        apply_sequence=3,
        full_tree_before=_body(before_host),
        full_tree_after=_body(after_host),
    )
    return rop, evidence, ReplayState(ir=_body(after_host))


def _emit_section_intro_carrier_projection(
    rop: ResolvedOp,
    evidence: AppliedGroupMemberEvidence,
    state: ReplayState,
) -> tuple[list[LegalOperation], list[SourcePathology]]:
    emitted: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []
    emit_apply_group_snapshot_if_allowed(
        ApplyGroupSnapshotRequest(
            state=state,
            group=ApplyGroupState(
                prev_group_key=rop.resolved_group_key_view,
                group_rops=[rop],
                group_path_hint=(("section", "17"),),
                member_evidence=[evidence],
            ),
            amendment_id="2099/17",
            source_title="Exact section intro",
            amendment_issue_date=None,
            amendment_effective_date=dt.date(2099, 1, 1),
            migration_ledger=None,
        ),
        ApplyGroupSnapshotSinks(
            lo_ops_out=emitted,
            source_pathologies_out=pathologies,
        ),
    )
    return emitted, pathologies


def test_section_intro_projects_exact_physical_carrier_with_structural_tail() -> None:
    rop, evidence, state = _section_intro_carrier_projection_fixture()

    emitted, pathologies = _emit_section_intro_carrier_projection(
        rop,
        evidence,
        state,
    )

    assert pathologies == []
    assert len(emitted) == 1
    row = emitted[0]
    assert row.target.path == (
        ("section", "17"),
        ("subsection", "1"),
    )
    assert row.payload == evidence.path_states[0].after_node
    assert (
        row.witness_rule_id
        == EXACT_SECTION_INTRO_CARRIER_PROJECTION_RULE_ID
    )


def test_section_intro_refuses_non_subsection_landing() -> None:
    rop, evidence, state = _section_intro_carrier_projection_fixture()
    assert evidence.write_receipt is not None
    hostile_evidence = dc_replace(
        evidence,
        write_receipt=dc_replace(
            evidence.write_receipt,
            landed_primary_path=(
                ("section", "17"),
                ("paragraph", "1"),
            ),
        ),
    )

    emitted, pathologies = _emit_section_intro_carrier_projection(
        rop,
        hostile_evidence,
        state,
    )

    assert emitted == []
    assert [row.detail["reason_code"] for row in pathologies] == [
        "exact_section_intro_carrier_landing_account_mismatch"
    ]


def test_section_intro_refuses_unproved_semantic_carrier_attrs() -> None:
    rop, evidence, state = _section_intro_carrier_projection_fixture(
        semantic_attr=True,
    )

    emitted, pathologies = _emit_section_intro_carrier_projection(
        rop,
        evidence,
        state,
    )

    assert emitted == []
    assert [row.detail["reason_code"] for row in pathologies] == [
        "exact_section_intro_carrier_semantic_projection_attrs_unproved"
    ]


def test_section_intro_projects_exact_direct_intro_landing() -> None:
    rop, evidence, state = _section_intro_carrier_projection_fixture(
        direct_intro_landing=True,
    )

    emitted, pathologies = _emit_section_intro_carrier_projection(
        rop,
        evidence,
        state,
    )

    assert pathologies == []
    assert len(emitted) == 1
    assert emitted[0].target.path == (
        ("section", "17"),
        ("subsection", "1"),
        ("intro", ""),
    )
    assert emitted[0].payload == evidence.path_states[0].after_node


def test_exact_intro_projects_intrinsic_child_without_parent_snapshot() -> None:
    rop, evidence, state = _exact_intro_projection_fixture()

    partition = partition_timeline_export_members((rop,))
    assert partition.supported == (rop,)
    assert partition.unsupported_address_identity == ()
    plan = classify_timeline_export_plan(
        (rop,),
        target_unit_kind="section",
    )
    assert plan.mode is TimelineExportMode.EXACT_DESCENDANT_OPS

    emitted, pathologies = _emit_exact_intro_projection(
        rop,
        evidence,
        state,
    )

    assert pathologies == []
    assert len(emitted) == 1
    row = emitted[0]
    assert row.target == LegalAddress(
        path=(
            ("section", "17"),
            ("subsection", "2"),
            ("intro", ""),
        )
    )
    assert row.payload == IRNode(kind=IRNodeKind.INTRO, text="new intro:")
    assert row.witness_rule_id == EXACT_INTRO_NODE_PROJECTION_RULE_ID
    assert not any(
        operation.target.path
        == (("section", "17"), ("subsection", "2"))
        for operation in emitted
    )


def test_exact_intro_normalizes_exact_content_payload_to_intrinsic_intro() -> None:
    rop, evidence, state = _exact_intro_projection_fixture()
    payload = rop.resolved_amend_sub_ir()
    assert payload is not None
    content_payload = dc_replace(
        payload,
        children=(
            IRNode(kind=IRNodeKind.CONTENT, text="new intro:"),
        ),
    )

    content_rop = dc_replace(rop, amend_sub_ir=content_payload)
    emitted, pathologies = _emit_exact_intro_projection(
        content_rop,
        dc_replace(evidence, rop=content_rop),
        state,
    )

    assert pathologies == []
    assert [row.payload for row in emitted] == [
        IRNode(kind=IRNodeKind.INTRO, text="new intro:")
    ]


def test_exact_intro_refuses_unaccounted_sibling_change() -> None:
    rop, evidence, state = _exact_intro_projection_fixture()
    exact = evidence.exact_target_state
    assert exact is not None
    assert exact.after_node is not None
    hostile_after = dc_replace(
        exact.after_node,
        children=(
            exact.after_node.children[0],
            _numbered_item("1", "silently changed sibling"),
        ),
    )
    hostile_evidence = dc_replace(
        evidence,
        exact_target_state=dc_replace(
            exact,
            after_node=hostile_after,
        ),
    )

    emitted, pathologies = _emit_exact_intro_projection(
        rop,
        hostile_evidence,
        state,
    )

    assert emitted == []
    assert [row.detail["reason_code"] for row in pathologies] == [
        "exact_intro_landed_write_exact_target_state_mismatch"
    ]


def test_sparse_projection_uses_qualified_exact_state_not_current_fold() -> None:
    fixture = _sparse_merge_projection_fixture()
    target_state = fixture.evidence.exact_target_state
    assert target_state is not None
    contradictory_current = _subsection(
        "1",
        _content("contradictory current fold state"),
    )

    emitted, pathologies = _emit_sparse_projection_fixture(
        fixture,
        current_subsection=contradictory_current,
    )

    assert pathologies == []
    assert len(emitted) == 1
    assert emitted[0].payload == target_state.after_node
    assert emitted[0].payload != contradictory_current


def test_sparse_projection_missing_or_ambiguous_qualification_never_falls_back() -> None:
    fixture = _sparse_merge_projection_fixture()

    for evidence_rows in (
        (),
        (fixture.evidence, fixture.evidence),
    ):
        emitted, pathologies = _emit_sparse_projection_fixture(
            fixture,
            evidence_rows=evidence_rows,
        )

        assert emitted == []
        assert [
            row.detail["reason_code"] for row in pathologies
        ] == ["exact_landed_write_evidence_missing_or_ambiguous"]


def test_timeline_group_duplicate_member_ids_block_the_whole_group() -> None:
    fixture = _sparse_merge_projection_fixture()

    emitted, pathologies = _emit_sparse_projection_fixture(
        fixture,
        evidence_rows=(fixture.evidence, fixture.evidence),
        group_rops=(fixture.rop, fixture.rop),
    )

    assert emitted == []
    assert len(pathologies) == 2
    assert [
        row.detail["reason_code"] for row in pathologies
    ] == [
        "timeline_export_member_op_id_duplicate",
        "timeline_export_member_op_id_duplicate",
    ]


def test_timeline_group_blank_member_id_blocks_the_whole_group() -> None:
    fixture = _sparse_merge_projection_fixture()
    blank_rop = dc_replace(fixture.rop, op_id="")
    blank_fixture = dc_replace(
        fixture,
        rop=blank_rop,
        evidence=dc_replace(fixture.evidence, rop=blank_rop),
    )

    emitted, pathologies = _emit_sparse_projection_fixture(blank_fixture)

    assert emitted == []
    assert [
        row.detail["reason_code"] for row in pathologies
    ] == ["timeline_export_member_op_id_blank"]


def test_sparse_omission_merge_projection_rejects_unaccounted_source_child() -> None:
    fixture = _sparse_fixture_with_source(
        _sparse_merge_projection_fixture(),
        _sparse_projection_source_ir(extra_child=_content("unaccounted")),
    )

    _assert_sparse_projection_blocked(
        fixture,
        "exact_sparse_omission_item_merge_source_child_unaccounted",
    )


def test_sparse_omission_merge_projection_rejects_unaccounted_source_descendants() -> None:
    fixture = _sparse_merge_projection_fixture()
    source_ir = fixture.rop.muutos_ir
    assert source_ir is not None
    heading = source_ir.children[1]
    hostile_heading = dc_replace(
        heading,
        children=(_content("hidden heading child"),),
    )
    _assert_sparse_projection_blocked(
        _sparse_fixture_with_source(
            fixture,
            dc_replace(
                source_ir,
                children=(
                    source_ir.children[0],
                    hostile_heading,
                    *source_ir.children[2:],
                ),
            ),
        ),
        "exact_sparse_omission_item_merge_context_descendant_unaccounted",
    )

    source_slot = source_ir.children[3]
    hostile_content = dc_replace(
        source_slot.children[0],
        children=(_content("hidden row child"),),
    )
    _assert_sparse_projection_blocked(
        _sparse_fixture_with_source(
            fixture,
            dc_replace(
                source_ir,
                children=(
                    *source_ir.children[:3],
                    dc_replace(source_slot, children=(hostile_content,)),
                    *source_ir.children[4:],
                ),
            ),
        ),
        "exact_sparse_omission_item_merge_source_row_descendant_unaccounted",
    )


def test_sparse_omission_merge_projection_rejects_duplicate_source_row() -> None:
    fixture = _sparse_fixture_with_source(
        _sparse_merge_projection_fixture(),
        _sparse_projection_source_ir(second_row_label="2"),
    )

    _assert_sparse_projection_blocked(
        fixture,
        "exact_sparse_omission_item_merge_source_row_order_invalid",
    )


def test_sparse_omission_merge_projection_rejects_out_of_order_source_row() -> None:
    fixture = _sparse_fixture_with_source(
        _sparse_merge_projection_fixture(),
        _sparse_projection_source_ir(second_row_label="1"),
    )

    _assert_sparse_projection_blocked(
        fixture,
        "exact_sparse_omission_item_merge_source_row_order_invalid",
    )


def test_sparse_omission_merge_projection_rejects_noncontiguous_append() -> None:
    fixture = _sparse_fixture_with_source(
        _sparse_merge_projection_fixture(),
        _sparse_projection_source_ir(second_row_label="5"),
    )

    _assert_sparse_projection_blocked(
        fixture,
        "exact_sparse_omission_item_merge_append_not_contiguous_suffix",
    )


def test_sparse_omission_merge_projection_rejects_changed_unmentioned_state() -> None:
    fixture = _sparse_merge_projection_fixture()
    target_state = fixture.evidence.exact_target_state
    assert target_state is not None
    assert target_state.before_node is not None
    assert target_state.after_node is not None
    hostile_after = dc_replace(
        target_state.after_node,
        children=(
            dc_replace(
                target_state.after_node.children[0],
                text="changed unmentioned intro",
            ),
            *target_state.after_node.children[1:],
        ),
    )
    hostile_state = AppliedPathState(
        fixture.target_path,
        target_state.before_node,
        hostile_after,
    )
    receipt = fixture.evidence.write_receipt
    assert receipt is not None
    target_key = receipt_address_string(fixture.target_path)
    hostile_evidence = dc_replace(
        fixture.evidence,
        write_receipt=dc_replace(
            receipt,
            post_hashes={target_key: structural_subtree_hash(hostile_after)},
        ),
        path_states=(hostile_state,),
        exact_target_state=hostile_state,
    )

    _assert_sparse_projection_blocked(
        dc_replace(fixture, evidence=hostile_evidence),
        "exact_sparse_omission_item_merge_landed_ir_mismatch",
    )


def test_sparse_omission_merge_projection_rejects_post_hash_mismatch() -> None:
    fixture = _sparse_merge_projection_fixture()
    receipt = fixture.evidence.write_receipt
    assert receipt is not None
    target_key = receipt_address_string(fixture.target_path)

    _assert_sparse_projection_blocked(
        dc_replace(
            fixture,
            evidence=dc_replace(
                fixture.evidence,
                write_receipt=dc_replace(
                    receipt,
                    post_hashes={target_key: "0" * 64},
                ),
            ),
        ),
        "exact_landed_write_post_hash_mismatch",
    )


def test_sparse_omission_merge_projection_rejects_other_write_footprint() -> None:
    fixture = _sparse_merge_projection_fixture()
    receipt = fixture.evidence.write_receipt
    assert receipt is not None

    _assert_sparse_projection_blocked(
        dc_replace(
            fixture,
            evidence=dc_replace(
                fixture.evidence,
                write_receipt=dc_replace(
                    receipt,
                    created_paths=(fixture.target_path,),
                ),
            ),
        ),
        "exact_landed_write_category_account_invalid",
    )


def test_sparse_omission_merge_projection_rejects_nonexact_audit() -> None:
    fixture = _sparse_merge_projection_fixture()
    audit = fixture.evidence.write_audit
    assert audit is not None

    _assert_sparse_projection_blocked(
        dc_replace(
            fixture,
            evidence=dc_replace(
                fixture.evidence,
                write_audit=dc_replace(
                    audit,
                    audit_status="qualified",
                    matched_rule_ids=(
                        RecoveryKind
                        .SUBSECTION_REPLACE_SPARSE_OMISSION_ITEM_MERGE.value,
                    ),
                ),
            ),
        ),
        "exact_sparse_omission_item_merge_audit_not_exact",
    )


def _exact_subsection_noop_fixture() -> tuple[
    ResolvedOp,
    AppliedGroupMemberEvidence,
    ReplayState,
    IRNode,
]:
    target = (("chapter", "5"), ("section", "32a"), ("subsection", "2"))
    payload = _subsection("2", _content("already present"))
    tree = _body(
        IRNode(
            kind=IRNodeKind.CHAPTER,
            label="5",
            children=(_section("32a", payload),),
        )
    )
    source = OperationSource(
        statute_id="2099/849",
        effective="2099-06-14",
        raw_text="muutetaan 32 a §:n 2 momentti",
    )
    op = AmendmentOp(
        op_id="exact-subsection-noop",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="32a",
        target_chapter="5",
        target_paragraph=2,
        source_statute=source.statute_id,
    )
    op.lo = LegalOperation(
        op_id=op.op_id,
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=target),
        payload=_section("32a", payload),
        source=source,
        parse_witness=ParseWitness(rule_id="fi.test.subsection_ref"),
        witness_rule_id="fi.test.subsection_ref",
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=_section("32a", payload),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="32a",
        target_chapter="5",
        target_address=LegalAddress(path=target),
        op_source=source,
    )
    rop = dc_replace(rop, amend_sub_ir=payload)
    evidence = AppliedGroupMemberEvidence(
        rop=rop,
        disposition="NO_APPLY_PASS",
        write_receipt=None,
        write_audit=None,
        boundary_account=_CLEAR_BOUNDARY,
        full_tree_before=tree,
        full_tree_after=tree,
    )
    return rop, evidence, ReplayState(ir=tree), payload


def test_exact_subsection_idempotent_noop_is_accounted_without_duplicate_row() -> None:
    rop, evidence, state, _payload = _exact_subsection_noop_fixture()
    assert FI_EXACT_IDEMPOTENT_SUBSECTION_NOOP_RULE_ID == (
        "fi.timeline.exact_idempotent_subsection_noop.v1"
    )
    assert _exact_idempotent_subsection_noop_is_proved(
        rop,
        evidence,
        (("chapter", "5"), ("section", "32a"), ("subsection", "2")),
    )

    rows: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []
    owned = emit_granular_subsection_timeline_ops(
        state,
        [rop],
        rows,
        "2099/849",
        "Test amendment",
        None,
        dt.date(2099, 6, 14),
        (evidence,),
        source_pathologies_out=pathologies,
    )
    assert owned is True
    assert rows == []
    assert pathologies == []


def test_exact_subsection_noop_rejects_payload_drift() -> None:
    rop, evidence, state, _payload = _exact_subsection_noop_fixture()
    drifted = _subsection("2", _content("not the live payload"))
    drifted_rop = dc_replace(rop, amend_sub_ir=drifted)
    drifted_evidence = dc_replace(evidence, rop=drifted_rop)
    target = (("chapter", "5"), ("section", "32a"), ("subsection", "2"))
    assert not _exact_idempotent_subsection_noop_is_proved(
        drifted_rop,
        drifted_evidence,
        target,
    )
    rows: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []
    assert emit_granular_subsection_timeline_ops(
        state,
        [drifted_rop],
        rows,
        "2099/849",
        "Test amendment",
        None,
        dt.date(2099, 6, 14),
        (drifted_evidence,),
        source_pathologies_out=pathologies,
    ) is True
    assert rows == []
    assert [item.detail["reason_code"] for item in pathologies] == [
        "exact_apply_disposition_no_apply_pass"
    ]


def _exact_heading_noop_fixture() -> tuple[
    ResolvedOp,
    AppliedGroupMemberEvidence,
    ReplayState,
    tuple[tuple[str, str], ...],
]:
    section_path = (("chapter", "5"), ("section", "18"))
    heading = IRNode(
        kind=IRNodeKind.HEADING,
        text="Begäran om omprövning och besvär",
    )
    payload = _section(
        "18",
        IRNode(kind=IRNodeKind.NUM, text="18 §"),
        heading,
        _subsection("1", _content("already present")),
    )
    tree = _body(
        IRNode(
            kind=IRNodeKind.CHAPTER,
            label="5",
            children=(payload,),
        )
    )
    source = OperationSource(
        statute_id="2099/850",
        effective="2099-06-14",
        raw_text="18 §:n otsikko muutetaan",
    )
    op = AmendmentOp(
        op_id="exact-heading-noop",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="18",
        target_chapter="5",
        target_special="otsikko",
        preserve_explicit_heading_facet=True,
        source_statute=source.statute_id,
    )
    op.lo = LegalOperation(
        op_id=op.op_id,
        sequence=1,
        action=StructuralAction.HEADING_REPLACE,
        target=LegalAddress(path=section_path, special=FacetKind.HEADING),
        payload=payload,
        source=source,
        parse_witness=ParseWitness(rule_id="fi.test.heading_ref"),
        witness_rule_id="fi.test.heading_ref",
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=payload,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="18",
        target_chapter="5",
        target_address=LegalAddress(path=section_path, special=FacetKind.HEADING),
        op_source=source,
    )
    evidence = AppliedGroupMemberEvidence(
        rop=rop,
        disposition="NO_APPLY_PASS",
        write_receipt=None,
        write_audit=None,
        boundary_account=_CLEAR_BOUNDARY,
        full_tree_before=tree,
        full_tree_after=tree,
    )
    return rop, evidence, ReplayState(ir=tree), (*section_path, ("heading", ""))


def test_exact_heading_idempotent_noop_is_accounted_without_duplicate_row() -> None:
    rop, evidence, state, target = _exact_heading_noop_fixture()
    assert FI_EXACT_IDEMPOTENT_FACET_NOOP_RULE_ID == (
        "fi.timeline.exact_idempotent_facet_noop.v1"
    )
    assert FI_EXACT_IDEMPOTENT_HEADING_NOOP_RULE_ID == (
        "fi.timeline.exact_idempotent_heading_noop.v1"
    )
    assert _exact_idempotent_facet_noop_is_proved(
        rop,
        evidence,
        target,
        node_kind=IRNodeKind.HEADING,
    )
    assert _exact_idempotent_heading_noop_is_proved(rop, evidence, target)

    rows: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []
    owned = emit_granular_subsection_timeline_ops(
        state,
        [rop],
        rows,
        "2099/850",
        "Test amendment",
        None,
        dt.date(2099, 6, 14),
        (evidence,),
        source_pathologies_out=pathologies,
    )
    assert owned is True
    assert rows == []
    assert pathologies == []


def test_exact_heading_noop_rejects_payload_drift() -> None:
    rop, evidence, state, target = _exact_heading_noop_fixture()
    drifted = IRNode(kind=IRNodeKind.HEADING, text="wrong heading")
    payload = rop.muutos_ir
    assert payload is not None
    drifted_payload = dc_replace(payload, children=(
        payload.children[0],
        drifted,
        *payload.children[2:],
    ))
    drifted_rop = dc_replace(rop, muutos_ir=drifted_payload)
    drifted_evidence = dc_replace(evidence, rop=drifted_rop)
    assert not _exact_idempotent_heading_noop_is_proved(
        drifted_rop,
        drifted_evidence,
        target,
    )

    rows: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []
    assert emit_granular_subsection_timeline_ops(
        state,
        [drifted_rop],
        rows,
        "2099/850",
        "Test amendment",
        None,
        dt.date(2099, 6, 14),
        (drifted_evidence,),
        source_pathologies_out=pathologies,
    ) is True
    assert rows == []
    assert [item.detail["reason_code"] for item in pathologies] == [
        "exact_heading_apply_disposition_no_apply_pass"
    ]


def _sparse_alakohta_parent_projection_fixture() -> tuple[
    ResolvedOp,
    AppliedGroupMemberEvidence,
    tuple[tuple[str, str], ...],
    OperationSource,
]:
    target = (
        ("chapter", "1"),
        ("section", "2"),
        ("subsection", "1"),
        ("item", "5"),
    )
    bound = (*target[:-1], ("paragraph", "5"))

    def subparagraph(label: str, text: str) -> IRNode:
        return IRNode(
            kind=IRNodeKind.SUBPARAGRAPH,
            label=label,
            children=(
                IRNode(kind=IRNodeKind.NUM, text=f"{label})"),
                _content(text),
            ),
        )

    before_parent = IRNode(
        kind=IRNodeKind.PARAGRAPH,
        label="5",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="5)"),
            IRNode(kind=IRNodeKind.INTRO, text="international conventions"),
            subparagraph("a", "old a"),
            subparagraph("b", "old b"),
        ),
    )
    source_parent = IRNode(
        kind=IRNodeKind.PARAGRAPH,
        label="5",
        children=(
            subparagraph("c", "new c"),
        ),
    )
    after_parent = dc_replace(
        before_parent,
        children=(*before_parent.children, source_parent.children[0]),
    )
    before_tree = _body(
        IRNode(
            kind=IRNodeKind.CHAPTER,
            label="1",
            children=(
                _section("2", _subsection("1", before_parent)),
            ),
        )
    )
    after_tree = _body(
        IRNode(
            kind=IRNodeKind.CHAPTER,
            label="1",
            children=(
                _section("2", _subsection("1", after_parent)),
            ),
        )
    )
    source = OperationSource(
        statute_id="2099/901",
        effective="2099-06-14",
        raw_text="2 § 1 mom. 5 kohta",
    )
    op = AmendmentOp(
        op_id="sparse-alakohta-parent",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="2",
        target_chapter="1",
        target_paragraph=1,
        target_item="5",
        source_statute=source.statute_id,
    )
    op.lo = LegalOperation(
        op_id=op.op_id,
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=target),
        source=source,
        parse_witness=ParseWitness(rule_id="fi.test.sparse_alakohta"),
        witness_rule_id="fi.test.sparse_alakohta",
    )
    amend_sub = _subsection("1", source_parent)
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=amend_sub,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="2",
        target_chapter="1",
        target_address=LegalAddress(path=target),
        op_source=source,
    )
    rop = dc_replace(rop, amend_sub_ir=amend_sub)
    target_key = receipt_address_string(bound)
    receipt = WriteReceipt(
        op_id=op.op_id,
        helper="fi.test.sparse_alakohta_parent",
        action="replace",
        bound_target_path=bound,
        landed_primary_path=bound,
        replaced_paths=(bound,),
        recovery_rule_ids=(RecoveryKind.SPARSE_ALAKOHTA_REPLACE_MERGE.value,),
        pre_hashes={target_key: structural_subtree_hash(before_parent)},
        post_hashes={target_key: structural_subtree_hash(after_parent)},
        divergence_kind=DivergenceKind.EXACT_MATCH,
    )
    evidence = AppliedGroupMemberEvidence(
        rop=rop,
        disposition="APPLIED",
        boundary_account=_CLEAR_BOUNDARY,
        write_receipt=receipt,
        write_audit=ObservedWriteAudit(
            op_id=op.op_id,
            observed_changed_paths=(bound,),
            receipt_declared_paths=(bound,),
            undeclared_paths=(),
            unobserved_declared_paths=(),
            audit_status="clean",
        ),
        full_tree_before=before_tree,
        full_tree_after=after_tree,
        apply_sequence=1,
    )
    return rop, evidence, bound, source


def test_sparse_alakohta_parent_receipt_projects_only_changed_suffix_child() -> None:
    rop, evidence, target, source = _sparse_alakohta_parent_projection_fixture()
    projections, reason = _exact_sparse_parent_child_recovery_projections(
        rop,
        evidence,
        source=source,
        amendment_id=source.statute_id,
        path_hint=None,
    )
    assert reason is None
    assert len(projections) == 1
    assert projections[0].target_path == (*target, ("subparagraph", "c"))
    assert projections[0].action is StructuralAction.INSERT
    assert projections[0].payload.children[-1].text == "new c"


def test_sparse_alakohta_parent_rejects_unclaimed_sibling_delta() -> None:
    rop, evidence, target, source = _sparse_alakohta_parent_projection_fixture()
    after_tree = evidence.full_tree_after
    assert after_tree is not None
    parent = _resolve_canonical_receipt_path(after_tree, target)
    assert parent is not None
    hostile_parent = dc_replace(
        parent,
        children=(
            *parent.children[:2],
            dc_replace(parent.children[2], children=(_content("unclaimed"),)),
            *parent.children[3:],
        ),
    )
    hostile_tree = _body(
        IRNode(
            kind=IRNodeKind.CHAPTER,
            label="1",
            children=(_section("2", _subsection("1", hostile_parent)),),
        )
    )
    hostile_evidence = dc_replace(evidence, full_tree_after=hostile_tree)
    projections, reason = _exact_sparse_parent_child_recovery_projections(
        rop,
        hostile_evidence,
        source=source,
        amendment_id=source.statute_id,
        path_hint=None,
    )
    assert projections == ()
    assert reason == "exact_sparse_parent_recovery_source_child_missing"


def test_true_removal_audit_authorization_is_exact_profile_only() -> None:
    from lawvm.core.ir import IRNode, LegalAddress
    from lawvm.core.observed_write_audit import (
        CONSUMED_CHILD_PARENT_HOST_RULE_ID,
        ObservedWriteAudit,
    )
    from lawvm.core.semantic_types import IRNodeKind
    from lawvm.core.write_receipt import WriteReceipt
    from lawvm.finland.apply_loop_state import AppliedPathState
    from lawvm.finland.replay_history_emission import (
        _exact_true_removal_audit_authorizes,
    )

    section_path = (("section", "5"),)
    paragraph_path = (
        ("section", "6"),
        ("subsection", "2"),
        ("paragraph", "4"),
    )
    removed = IRNode(kind=IRNodeKind.SECTION, label="5", text="removed")

    def audit(
        *,
        status: Literal["clean", "qualified", "violation"] = "qualified",
        rules: tuple[str, ...] = (CONSUMED_CHILD_PARENT_HOST_RULE_ID,),
        observed_paths: tuple[tuple[tuple[str, str], ...], ...] = (
            section_path,
        ),
    ) -> ObservedWriteAudit:
        return ObservedWriteAudit(
            op_id="op",
            observed_changed_paths=observed_paths,
            receipt_declared_paths=observed_paths,
            undeclared_paths=(),
            unobserved_declared_paths=(),
            audit_status=status,
            matched_rule_ids=rules if status == "qualified" else (),
        )

    def receipt(
        *,
        bound_target_path: tuple[tuple[str, str], ...] = section_path,
        landed_primary_path: tuple[tuple[str, str], ...] = section_path,
        consumed_paths: tuple[tuple[tuple[str, str], ...], ...] = (
            section_path,
        ),
        placeholder_created_paths: tuple[tuple[tuple[str, str], ...], ...] = (),
        placeholder_consumed_paths: tuple[tuple[tuple[str, str], ...], ...] = (),
    ) -> WriteReceipt:
        return WriteReceipt(
            op_id="op",
            helper="test",
            action="repeal",
            bound_target_path=bound_target_path,
            landed_primary_path=landed_primary_path,
            consumed_paths=consumed_paths,
            placeholder_created_paths=placeholder_created_paths,
            placeholder_consumed_paths=placeholder_consumed_paths,
        )

    def state(
        path,
        *,
        before=removed,
        after=None,
    ) -> AppliedPathState:
        return AppliedPathState(path=path, before_node=before, after_node=after)

    assert _exact_true_removal_audit_authorizes(
        resolved_action_type="REPEAL",
        target=LegalAddress(path=section_path),
        receipt=receipt(),
        audit=audit(),
        target_state=state(section_path),
        target_path=section_path,
    )
    assert _exact_true_removal_audit_authorizes(
        resolved_action_type="REPEAL",
        target=LegalAddress(path=(("section", "6"), ("subsection", "2"), ("item", "4"))),
        receipt=receipt(
            bound_target_path=paragraph_path,
            landed_primary_path=paragraph_path,
            consumed_paths=(paragraph_path,),
        ),
        audit=audit(observed_paths=(paragraph_path,)),
        target_state=state(paragraph_path),
        target_path=paragraph_path,
    )

    subsection_path = (("section", "5"), ("subsection", "1"))
    assert not _exact_true_removal_audit_authorizes(
        resolved_action_type="REPEAL",
        target=LegalAddress(path=subsection_path),
        receipt=receipt(
            bound_target_path=subsection_path,
            landed_primary_path=subsection_path,
            consumed_paths=(subsection_path,),
        ),
        audit=audit(),
        target_state=state(subsection_path),
        target_path=subsection_path,
    )
    assert not _exact_true_removal_audit_authorizes(
        resolved_action_type="REPEAL",
        target=LegalAddress(path=section_path),
        receipt=receipt(placeholder_consumed_paths=(section_path,)),
        audit=audit(),
        target_state=state(section_path),
        target_path=section_path,
    )
    assert not _exact_true_removal_audit_authorizes(
        resolved_action_type="REPEAL",
        target=LegalAddress(path=section_path),
        receipt=receipt(placeholder_created_paths=(section_path,)),
        audit=audit(),
        target_state=state(section_path),
        target_path=section_path,
    )
    assert not _exact_true_removal_audit_authorizes(
        resolved_action_type="REPEAL",
        target=LegalAddress(path=section_path),
        receipt=receipt(),
        audit=audit(),
        target_state=state(section_path, after=removed),
        target_path=section_path,
    )
    assert not _exact_true_removal_audit_authorizes(
        resolved_action_type="REPEAL",
        target=LegalAddress(path=section_path),
        receipt=receipt(),
        audit=audit(status="clean"),
        target_state=state(section_path),
        target_path=section_path,
    )
